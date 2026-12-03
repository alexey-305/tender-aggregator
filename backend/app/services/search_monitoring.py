"""
Мониторинг сохранённых поисковых шаблонов (раздел 10 ТЗ).

Правило уведомлений: на ПЕРВОМ прогоне шаблона (last_run_at is None)
уведомления не создаются — иначе при создании шаблона по уже существующей
истории закупок пользователь получил бы шквал уведомлений про тендеры,
которые для него вовсе не новые. Уведомляем только о закупках, появившихся
(created_at) строго после last_run_at — то есть о реально новых с момента
предыдущего прогона.

Канал уведомления — только NotificationChannel.INTERNAL: email/Telegram
нигде в проекте не настроены (нет SMTP/бот-токена), честно создавать
Notification с channel=EMAIL, которое никуда не отправится, не нужно —
это в точности то фиктивное поведение, которое прямо запрещено ТЗ.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AccountMember,
    Notification,
    NotificationChannel,
    Organization,
    ProcedureType,
    SearchTemplate,
    Tender,
    TenderLaw,
    TenderStatus,
)

# Максимум уведомлений за один прогон одного шаблона — предохранитель от
# шквала личных уведомлений, если за период накопилось очень много совпадений
# (например, после долгого простоя мониторинга). Сам SearchTemplate.last_found_count
# при этом отражает честное полное количество совпадений, а не урезанное.
MAX_NOTIFICATIONS_PER_RUN = 50

# Та же "закрытая" семантика, что и в app/routers/tenders.py (active_only) —
# продублировано здесь намеренно, а не импортировано из роутера, чтобы не
# тянуть зависимость сервиса на HTTP-слой.
_CLOSED_STATUSES = (TenderStatus.COMPLETED, TenderStatus.CANCELLED, TenderStatus.FAILED)


@dataclass
class MonitoringRunResult:
    template_id: object
    total_matches: int
    new_matches: int
    notifications_created: int


def apply_search_template_filters(stmt: Select, filters: dict) -> Select:
    """
    Применяет filters (тот же набор ключей, что принимает GET /api/tenders:
    q, law, status, region, min_nmck, max_nmck, okpd2, procedure_type,
    customer, active_only, is_favorite) к запросу Tender.

    Специально работает напрямую по Postgres (ILIKE для q/okpd2), а не через
    OpenSearch — мониторинг фоновый, периодический, и не обязан зависеть
    от доступности поискового кластера; совпадение с основным API по
    смыслу фильтров важнее, чем совпадение по технологии поиска текста.

    Реальный найденный баг (2026-12-03): форма "Сохранённые ключи"
    (frontend/src/pages/SearchTemplatesPage.jsx) все это время сохраняла
    ключевую фразу под filters["phrase"], а не filters["q"] — эта функция
    читала только "q". Из-за этого ключевая фраза НИ РАЗУ фактически не
    применялась как фильтр ни в фоновом мониторинге, ни в "прогнать ключ"
    (GET /api/search-templates/{id}/tenders) — обе ветки молча откатывались
    на фильтрацию только по закону/региону (или вообще без фильтра). Форма
    теперь сохраняет под "q" (приведено к единому именованию с GET
    /api/tenders), но здесь на всякий случай читаем оба ключа — чтобы уже
    существующие в базе пользователя шаблоны (сохранённые через старую
    версию формы) заработали сразу же, без необходимости пересоздавать
    каждый ключ руками.
    """
    q = filters.get("q") or filters.get("phrase")
    if q:
        stmt = stmt.where(Tender.subject.ilike(f"%{q}%"))

    law = filters.get("law")
    if law:
        stmt = stmt.where(Tender.law == TenderLaw(law))

    status = filters.get("status")
    if status:
        stmt = stmt.where(Tender.status == TenderStatus(status))

    region = filters.get("region")
    if region:
        stmt = stmt.where(Tender.region == region)

    min_nmck = filters.get("min_nmck")
    if min_nmck is not None:
        stmt = stmt.where(Tender.nmck >= min_nmck)

    max_nmck = filters.get("max_nmck")
    if max_nmck is not None:
        stmt = stmt.where(Tender.nmck <= max_nmck)

    is_favorite = filters.get("is_favorite")
    if is_favorite is not None:
        stmt = stmt.where(Tender.is_favorite == bool(is_favorite))

    # ОКПД2 — классический критерий "ключа" на рынке (аналогично Тендерплан/
    # Сельдон): код задаётся префиксом группы (например "26" или "26.20"), а
    # не точным совпадением, поэтому ILIKE "26%", а не точное равенство.
    okpd2 = filters.get("okpd2")
    if okpd2:
        stmt = stmt.where(Tender.okpd2.ilike(f"{okpd2}%"))

    procedure_type = filters.get("procedure_type")
    if procedure_type:
        stmt = stmt.where(Tender.procedure_type == ProcedureType(procedure_type))

    customer = filters.get("customer")
    if customer:
        stripped = str(customer).strip()
        if stripped.isdigit() and len(stripped) in (10, 12):
            customer_match = select(Organization.id).where(Organization.inn == stripped)
        else:
            customer_match = select(Organization.id).where(Organization.name.ilike(f"%{customer}%"))
        stmt = stmt.where(Tender.customer_id.in_(customer_match))

    if filters.get("active_only"):
        now = datetime.now(timezone.utc)
        stmt = stmt.where(
            Tender.status.not_in(_CLOSED_STATUSES)
            & (Tender.submission_end_date.is_(None) | (Tender.submission_end_date >= now))
        )

    return stmt


async def run_template_monitoring(session: AsyncSession, template: SearchTemplate) -> MonitoringRunResult:
    run_at = datetime.now(timezone.utc)

    base_stmt = select(Tender)
    base_stmt = apply_search_template_filters(base_stmt, template.filters or {})

    total_matches = len((await session.execute(base_stmt)).scalars().all())

    new_matches: list[Tender] = []
    notifications_created = 0
    if template.last_run_at is not None:
        new_stmt = base_stmt.where(Tender.created_at > template.last_run_at)
        new_matches = (await session.execute(new_stmt)).scalars().all()

        if new_matches:
            members = (
                (
                    await session.execute(
                        select(AccountMember).where(AccountMember.account_id == template.account_id)
                    )
                )
                .scalars()
                .all()
            )
            for tender in new_matches[:MAX_NOTIFICATIONS_PER_RUN]:
                for member in members:
                    session.add(
                        Notification(
                            account_id=template.account_id,
                            user_id=member.user_id,
                            channel=NotificationChannel.INTERNAL,
                            title=f'Новая закупка по шаблону «{template.name}»',
                            body=tender.title,
                            related_tender_id=tender.id,
                        )
                    )
                    notifications_created += 1

    template.last_run_at = run_at
    template.last_found_count = total_matches

    return MonitoringRunResult(
        template_id=template.id,
        total_matches=total_matches,
        new_matches=len(new_matches),
        notifications_created=notifications_created,
    )


async def run_all_active_templates(session: AsyncSession) -> list[MonitoringRunResult]:
    templates = (
        (await session.execute(select(SearchTemplate).where(SearchTemplate.is_monitoring_active.is_(True))))
        .scalars()
        .all()
    )
    results = [await run_template_monitoring(session, t) for t in templates]
    await session.commit()
    return results
