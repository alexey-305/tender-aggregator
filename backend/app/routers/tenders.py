import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.deps import get_optional_current_account_id
from app.models import Organization, ProcedureType, Tender, TenderDocument, TenderFavorite, TenderLaw, TenderProtocol, TenderStatus
from app.schemas import TenderDocumentOut, TenderListResponse, TenderOut, TenderProtocolOut, TenderUpdate
from app.services.search_index import IndexUnavailableError, search_tenders
from app.services.document_matches import build_document_matches

DOCUMENT_PREVIEW_LEN = 500

# Статусы, которые честно считаем "закрытыми" (закупка уже не принимает
# заявок) — для фильтра "Только активные"/сортировки по умолчанию. NB: это
# статус САМОЙ закупки (TenderStatus — жизненный цикл по данным источника),
# а не WorkboardStatus (личный конвейер аккаунта в сохранённых закупках) —
# их нельзя путать, см. комментарии в app/models/workspace.py.
_CLOSED_STATUSES = (TenderStatus.COMPLETED, TenderStatus.CANCELLED, TenderStatus.FAILED)

logger = logging.getLogger("routers.tenders")

router = APIRouter(prefix="/api/tenders", tags=["tenders"])


@router.get("", response_model=TenderListResponse)
async def list_tenders(
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID | None = Depends(get_optional_current_account_id),
    q: str | None = Query(default=None, description="Поиск по названию/предмету/заказчику"),
    law: TenderLaw | None = None,
    status: TenderStatus | None = None,
    region: str | None = None,
    min_nmck: float | None = None,
    max_nmck: float | None = None,
    is_favorite: bool | None = Query(default=None, description="Только избранные закупки"),
    okpd2: str | None = Query(
        default=None,
        description="Фильтр по коду ОКПД2 — префикс группы (например '26' или '26.20'), не точное совпадение",
    ),
    procedure_type: ProcedureType | None = Query(default=None, description="Способ определения поставщика"),
    customer: str | None = Query(
        default=None,
        description=(
            "Фильтр по заказчику — ИНН (точное совпадение, 10 или 12 цифр) или часть названия "
            "(поиск без учёта регистра)"
        ),
    ),
    active_only: bool | None = Query(
        default=None,
        description=(
            "Только активные закупки — подача заявок ещё не закрыта и срок не истёк "
            "(исключает completed/cancelled/failed и submission_end_date в прошлом)"
        ),
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
):
    search_engine = "postgres"
    opensearch_ids: list[str] | None = None
    document_snippets: dict[str, str] = {}

    if q:
        # Полнотекстовый поиск — через OpenSearch (морфология, релевантность).
        # Если кластер недоступен, честно откатываемся на ILIKE по Postgres —
        # и говорим об этом в ответе (search_engine), а не маскируем откат.
        try:
            search_result = await search_tenders(
                q=q, law=law.value if law else None, region=region, page=page, page_size=page_size
            )
            opensearch_ids = search_result["ids"]
            document_snippets = search_result.get("document_snippets", {})
            search_engine = "opensearch"
        except IndexUnavailableError as exc:
            logger.warning("OpenSearch недоступен, откат на ILIKE по Postgres: %s", exc)

    stmt = select(Tender).options(
        selectinload(Tender.customer),
        selectinload(Tender.platform),
        selectinload(Tender.lots),
        selectinload(Tender.winner_organization),
    )
    count_stmt = select(func.count()).select_from(Tender)

    if opensearch_ids is not None:
        ids = [uuid.UUID(i) for i in opensearch_ids] or [uuid.uuid4()]  # пустой список -> заведомо пустая выборка
        stmt = stmt.where(Tender.id.in_(ids))
        count_stmt = count_stmt.where(Tender.id.in_(ids))
    elif q:
        # ILIKE-откат без OpenSearch и раньше искал только по subject, честно
        # игнорируя текст вложений (поле появилось только сейчас). Это ОТКАТ,
        # а не полноценный полнотекстовый поиск (ILIKE не умеет в морфологию,
        # ранжирование и подсветку — см. search_engine в ответе), но сам факт
        # "слово есть в приложенном файле" теперь находится и здесь, не только
        # через OpenSearch, через EXISTS по TenderDocument.extracted_text —
        # не JOIN, чтобы не плодить дубликаты строк тендера при нескольких
        # подходящих документах.
        document_match = select(TenderDocument.tender_id).where(
            TenderDocument.extracted_text.ilike(f"%{q}%")
        )
        condition = or_(Tender.subject.ilike(f"%{q}%"), Tender.id.in_(document_match))
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    if law:
        stmt = stmt.where(Tender.law == law)
        count_stmt = count_stmt.where(Tender.law == law)
    if status:
        stmt = stmt.where(Tender.status == status)
        count_stmt = count_stmt.where(Tender.status == status)
    if region:
        stmt = stmt.where(Tender.region == region)
        count_stmt = count_stmt.where(Tender.region == region)
    if min_nmck is not None:
        stmt = stmt.where(Tender.nmck >= min_nmck)
        count_stmt = count_stmt.where(Tender.nmck >= min_nmck)
    if max_nmck is not None:
        stmt = stmt.where(Tender.nmck <= max_nmck)
        count_stmt = count_stmt.where(Tender.nmck <= max_nmck)
    if is_favorite is not None:
        if account_id is None:
            favorite_condition = False if is_favorite else True
            stmt = stmt.where(favorite_condition)
            count_stmt = count_stmt.where(favorite_condition)
        else:
            favorite_ids = select(TenderFavorite.tender_id).where(TenderFavorite.account_id == account_id)
            favorite_condition = Tender.id.in_(favorite_ids)
            if not is_favorite:
                favorite_condition = ~favorite_condition
            stmt = stmt.where(favorite_condition)
            count_stmt = count_stmt.where(favorite_condition)
    if okpd2:
        # Префиксное совпадение, как у реальных сервисов мониторинга закупок
        # (Тендерплан/Сельдон) — "26" должен находить и "26.20.11", а не
        # только точное "26".
        okpd2_condition = Tender.okpd2.ilike(f"{okpd2}%")
        stmt = stmt.where(okpd2_condition)
        count_stmt = count_stmt.where(okpd2_condition)
    if procedure_type:
        stmt = stmt.where(Tender.procedure_type == procedure_type)
        count_stmt = count_stmt.where(Tender.procedure_type == procedure_type)
    if customer:
        # ИНН вводится как точное число (10 цифр — юрлицо, 12 — ИП); иначе —
        # поиск по части названия без учёта регистра. EXISTS через IN по id,
        # а не JOIN — чтобы не плодить дубликаты строк тендера, тот же приём,
        # что уже используется для document_match выше.
        stripped = customer.strip()
        if stripped.isdigit() and len(stripped) in (10, 12):
            customer_match = select(Organization.id).where(Organization.inn == stripped)
        else:
            customer_match = select(Organization.id).where(Organization.name.ilike(f"%{customer}%"))
        customer_condition = Tender.customer_id.in_(customer_match)
        stmt = stmt.where(customer_condition)
        count_stmt = count_stmt.where(customer_condition)

    now = datetime.now(timezone.utc)
    # Реальный найденный баг (2026-12-02): раньше список по умолчанию
    # сортировался строго по submission_end_date ASC без учёта того, что эта
    # дата уже прошла — а значит давно просроченные/отменённые закупки
    # (возможно, годовой давности) оказывались НА ПЕРВОЙ СТРАНИЦЕ, выше
    # реально активных и только что загруженных (включая новые 223-ФЗ).
    # Внешне это выглядело как "все закупки старые", хотя новые данные в базе
    # были — просто не попадали на первую страницу при сортировке по
    # умолчанию. Теперь: действительно активные (дедлайн не прошёл и статус
    # не закрыт) сортируются перед просроченными/закрытыми, а не вперемешку.
    is_closed_or_expired = case(
        (Tender.status.in_(_CLOSED_STATUSES), 1),
        (Tender.submission_end_date.is_not(None) & (Tender.submission_end_date < now), 1),
        else_=0,
    )
    if active_only:
        active_condition = Tender.status.not_in(_CLOSED_STATUSES) & (
            Tender.submission_end_date.is_(None) | (Tender.submission_end_date >= now)
        )
        stmt = stmt.where(active_condition)
        count_stmt = count_stmt.where(active_condition)

    if opensearch_ids is not None:
        # OpenSearch уже вернул нужную страницу с учётом релевантности и total
        # по всей выборке — Postgres здесь используется только чтобы догрузить
        # полные записи по уже отобранным id, без повторных offset/limit.
        total = search_result["total"]
        result = await db.execute(stmt)
        by_id = {str(t.id): t for t in result.scalars().all()}
        items = [by_id[i] for i in opensearch_ids if i in by_id]
    else:
        total = (await db.execute(count_stmt)).scalar_one()
        stmt = stmt.order_by(is_closed_or_expired.asc(), Tender.submission_end_date.asc().nulls_last())
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(stmt)
        items = result.scalars().all()

    document_matches = await build_document_matches(db, [item.id for item in items], [q] if q else [])
    favorite_ids_set: set[uuid.UUID] = set()
    if account_id and items:
        favorite_result = await db.execute(
            select(TenderFavorite.tender_id).where(
                TenderFavorite.account_id == account_id,
                TenderFavorite.tender_id.in_([item.id for item in items]),
            )
        )
        favorite_ids_set = set(favorite_result.scalars().all())
    response_items = [
        TenderOut.model_validate(item).model_copy(update={"is_favorite": item.id in favorite_ids_set})
        for item in items
    ]

    return TenderListResponse(
        items=response_items,
        total=total,
        page=page,
        page_size=page_size,
        search_engine=search_engine,
        document_snippets=document_snippets,
        document_matches=document_matches,
    )


@router.get("/{tender_id}", response_model=TenderOut)
async def get_tender(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID | None = Depends(get_optional_current_account_id),
):
    stmt = select(Tender).where(Tender.id == tender_id).options(
        selectinload(Tender.customer),
        selectinload(Tender.platform),
        selectinload(Tender.lots),
        selectinload(Tender.winner_organization),
    )
    result = await db.execute(stmt)
    tender = result.scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")
    is_favorite = False
    if account_id:
        favorite = await db.execute(
            select(TenderFavorite.id).where(
                TenderFavorite.account_id == account_id, TenderFavorite.tender_id == tender_id
            )
        )
        is_favorite = favorite.scalar_one_or_none() is not None
    return TenderOut.model_validate(tender).model_copy(update={"is_favorite": is_favorite})


@router.patch("/{tender_id}", response_model=TenderOut)
async def update_tender(
    tender_id: uuid.UUID,
    payload: TenderUpdate,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID | None = Depends(get_optional_current_account_id),
):
    stmt = select(Tender).where(Tender.id == tender_id).options(
        selectinload(Tender.customer),
        selectinload(Tender.platform),
        selectinload(Tender.lots),
        selectinload(Tender.winner_organization),
    )
    result = await db.execute(stmt)
    tender = result.scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")

    if payload.status is not None:
        tender.status = payload.status
    if payload.is_favorite is not None:
        if account_id is None:
            raise HTTPException(status_code=401, detail="Для управления избранным требуется авторизация")
        favorite_result = await db.execute(
            select(TenderFavorite).where(
                TenderFavorite.account_id == account_id, TenderFavorite.tender_id == tender_id
            )
        )
        favorite = favorite_result.scalar_one_or_none()
        if payload.is_favorite and favorite is None:
            db.add(TenderFavorite(account_id=account_id, tender_id=tender_id))
        elif not payload.is_favorite and favorite is not None:
            await db.delete(favorite)

    await db.commit()
    await db.refresh(tender)
    is_favorite = False
    if account_id:
        favorite_result = await db.execute(
            select(TenderFavorite.id).where(
                TenderFavorite.account_id == account_id, TenderFavorite.tender_id == tender_id
            )
        )
        is_favorite = favorite_result.scalar_one_or_none() is not None
    return TenderOut.model_validate(tender).model_copy(update={"is_favorite": is_favorite})


@router.get("/{tender_id}/documents", response_model=list[TenderDocumentOut])
async def list_tender_documents(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """
    Вложения закупки (п.7 ТЗ). file_url/document_type реально заполняются
    коннектором ЕИС из attachmentsInfo извещения (app/connectors/eis.py);
    extracted_text/is_indexed — Celery-задачей process_pending_documents_task
    (app/services/document_processing.py), которая скачивает файл и
    прогоняет через pdfplumber/Tesseract/python-docx/openpyxl/xlrd
    (app/services/document_text.py). is_indexed=False честно значит
    "ещё не обработан", а не "текста нет".
    """
    tender = await db.get(Tender, tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")

    documents = (
        (await db.execute(select(TenderDocument).where(TenderDocument.tender_id == tender_id)))
        .scalars()
        .all()
    )
    return [
        TenderDocumentOut(
            id=doc.id,
            file_name=doc.file_name,
            file_url=doc.file_url,
            document_type=doc.document_type,
            is_indexed=doc.is_indexed,
            extracted_text_preview=(
                (doc.extracted_text[:DOCUMENT_PREVIEW_LEN] + "…")
                if doc.extracted_text and len(doc.extracted_text) > DOCUMENT_PREVIEW_LEN
                else doc.extracted_text
            ),
            uploaded_at=doc.uploaded_at,
        )
        for doc in documents
    ]


@router.get("/{tender_id}/protocols", response_model=list[TenderProtocolOut])
async def list_tender_protocols(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """
    Протоколы закупки (комиссия + построчные заявки) — см.
    app.connectors.eis.fetch_protocols/_parse_protocol_xml и
    app.services.dedup.apply_protocol. Заполняются отдельным проходом
    (`python -m app.sync eis --protocols --since ...`), не основным sync —
    пока только 44-ФЗ/электронный аукцион, документ epProtocolEF2020Final.
    """
    tender = await db.get(Tender, tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")

    protocols = (
        (await db.execute(select(TenderProtocol).where(TenderProtocol.tender_id == tender_id)))
        .scalars()
        .all()
    )
    return protocols
