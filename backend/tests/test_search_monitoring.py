"""
Реальный тест мониторинга поисковых шаблонов (п.8/10 ТЗ) против настоящего
Postgres — не мок. Сценарий:

1. Шаблон запускается первый раз (last_run_at is None) при уже существующей
   в базе подходящей закупке -> совпадение учитывается в last_found_count,
   но уведомление НЕ создаётся (иначе пользователь получил бы спам про
   закупки, которые для него не новые).
2. Появляется вторая подходящая закупка (created_at позже первого прогона).
   Второй прогон того же шаблона -> уведомление создаётся ровно для новой
   закупки и ровно для каждого участника аккаунта, старая не триггерит
   повторно.
3. Закупка, не проходящая фильтр (другой регион), не влияет ни на счётчик,
   ни на уведомления.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import (
    Account,
    AccountMember,
    ChangeKind,
    AccountRole,
    Notification,
    SearchTemplate,
    Tender,
    TenderChange,
    TenderLaw,
    User,
)
from app.security import hash_password
from app.services.search_monitoring import run_template_monitoring

REGION = "Саратовская область"


async def _make_account_with_member(session) -> tuple[Account, User]:
    account = Account(name="ООО Ромашка")
    session.add(account)
    await session.flush()

    user = User(email=f"member-{account.id}@example.com", hashed_password=hash_password("x"))
    session.add(user)
    await session.flush()

    session.add(AccountMember(account_id=account.id, user_id=user.id, role=AccountRole.OWNER))
    await session.flush()
    return account, user


async def _make_tender(session, *, registry_number: str, region: str, created_at: datetime) -> Tender:
    tender = Tender(
        registry_number=registry_number,
        title="Поставка оборудования",
        subject="Поставка компьютерного оборудования",
        law=TenderLaw.FZ_44,
        region=region,
    )
    session.add(tender)
    await session.flush()
    # created_at выставлен default'ом при flush — переопределяем явно через UPDATE,
    # чтобы детерминированно смоделировать "старую" и "новую" закупку.
    tender.created_at = created_at
    await session.flush()
    return tender


@pytest.mark.asyncio
async def test_first_run_counts_but_does_not_notify(db_session):
    account, _user = await _make_account_with_member(db_session)
    await _make_tender(
        db_session,
        registry_number="TEST-MON-0000000001",
        region=REGION,
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )

    template = SearchTemplate(account_id=account.id, name="Саратов", filters={"region": REGION})
    db_session.add(template)
    await db_session.flush()

    result = await run_template_monitoring(db_session, template)

    assert result.total_matches == 1
    assert result.new_matches == 0
    assert result.notifications_created == 0
    assert template.last_run_at is not None
    assert template.last_found_count == 1

    notifications = (
        await db_session.execute(select(Notification).where(Notification.account_id == account.id))
    ).scalars().all()
    assert notifications == []


@pytest.mark.asyncio
async def test_second_run_notifies_only_about_new_match(db_session):
    account, user = await _make_account_with_member(db_session)
    await _make_tender(
        db_session,
        registry_number="TEST-MON-0000000002",
        region=REGION,
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    # закупка другого региона — не должна учитываться вовсе
    await _make_tender(
        db_session,
        registry_number="TEST-MON-0000000003",
        region="Москва",
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )

    template = SearchTemplate(account_id=account.id, name="Саратов", filters={"region": REGION})
    db_session.add(template)
    await db_session.flush()

    first = await run_template_monitoring(db_session, template)
    assert first.total_matches == 1
    assert first.notifications_created == 0

    new_tender = await _make_tender(
        db_session,
        registry_number="TEST-MON-0000000004",
        region=REGION,
        created_at=datetime.now(timezone.utc) + timedelta(seconds=5),
    )

    second = await run_template_monitoring(db_session, template)

    assert second.total_matches == 2
    assert second.new_matches == 1
    assert second.notifications_created == 1
    assert template.last_found_count == 2

    notifications = (
        await db_session.execute(select(Notification).where(Notification.account_id == account.id))
    ).scalars().all()
    assert len(notifications) == 1
    assert notifications[0].user_id == user.id
    assert notifications[0].related_tender_id == new_tender.id
    assert notifications[0].channel.value == "internal"



@pytest.mark.asyncio
async def test_second_run_notifies_when_existing_matching_tender_changes(db_session):
    account, user = await _make_account_with_member(db_session)
    tender = await _make_tender(
        db_session,
        registry_number="TEST-MON-CHANGED-0001",
        region=REGION,
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    template = SearchTemplate(account_id=account.id, name="Саратов", filters={"region": REGION})
    db_session.add(template)
    await db_session.flush()

    first = await run_template_monitoring(db_session, template)
    assert first.new_matches == 0
    assert first.changed_matches == 0
    assert first.notifications_created == 0

    db_session.add(TenderChange(
        tender_id=tender.id,
        kind=ChangeKind.FIELD_UPDATED,
        field_name="nmck",
        old_value="100000",
        new_value="120000",
        detected_at=template.last_run_at + timedelta(seconds=1),
    ))
    await db_session.flush()

    second = await run_template_monitoring(db_session, template)
    assert second.new_matches == 0
    assert second.changed_matches == 1
    assert second.notifications_created == 1

    notifications = (
        await db_session.execute(select(Notification).where(Notification.account_id == account.id))
    ).scalars().all()
    assert len(notifications) == 1
    assert notifications[0].user_id == user.id
    assert "Изменена закупка" in notifications[0].title
    assert "НМЦК" in notifications[0].body
