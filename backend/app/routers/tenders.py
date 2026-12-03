import logging
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from openpyxl import Workbook
from openpyxl.styles import Font

from app.database import get_db
from app.deps import get_optional_current_account_id
from app.models import ChangeKind, Organization, ProcedureType, Tender, TenderChange, TenderDocument, TenderFavorite, TenderLaw, TenderProtocol, TenderStatus
from app.schemas import TenderChangeOut, TenderExportRequest, TenderListResponse, TenderOut, TenderProtocolOut, TenderUpdate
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



EXPORT_COLUMNS = {
    "registry_number": ("Номер закупки", lambda t: t.registry_number),
    "law": ("Закон", lambda t: t.law.value if t.law else None),
    "subject": ("Предмет закупки", lambda t: t.subject or t.title),
    "description": ("Описание закупки", lambda t: t.description),
    "procurement_category": ("Категория предмета", lambda t: {"goods": "Товар", "work": "Работа", "service": "Услуга"}.get(t.procurement_category, "Не определено")),
    "customer_name": ("Заказчик", lambda t: t.customer.name if t.customer else None),
    "customer_inn": ("ИНН заказчика", lambda t: t.customer.inn if t.customer else None),
    "region": ("Регион заказчика", lambda t: t.region),
    "delivery_region": ("Регион поставки", lambda t: t.delivery_region),
    "delivery_address": ("Место поставки", lambda t: t.delivery_address),
    "nmck": ("НМЦК", lambda t: float(t.nmck) if t.nmck is not None else None),
    "currency": ("Валюта", lambda t: t.currency),
    "procedure_type": ("Способ закупки", lambda t: t.procedure_type.value if t.procedure_type else None),
    "status": ("Статус закупки", lambda t: t.status.value if t.status else None),
    "submission_end_date": ("Окончание подачи заявок", lambda t: _excel_datetime(t.submission_end_date, t.submission_end_date_has_time)),
    "procedure_date": ("Дата процедуры", lambda t: _excel_datetime(t.procedure_date, t.procedure_date_has_time)),
    "results_date": ("Дата подведения итогов", lambda t: _excel_datetime(t.results_date, t.results_date_has_time)),
    "platform": ("Электронная площадка", lambda t: t.platform.name if t.platform else None),
    "source_url": ("Ссылка на закупку", lambda t: t.source_url),
    "bid_security_amount": ("Обеспечение заявки", lambda t: float(t.bid_security_amount) if t.bid_security_amount is not None else None),
    "contract_security_amount": ("Обеспечение контракта", lambda t: float(t.contract_security_amount) if t.contract_security_amount is not None else None),
    "bid_security_percent": ("Обеспечение заявки, %", lambda t: float(t.bid_security_percent) if t.bid_security_percent is not None else None),
    "contract_security_percent": ("Обеспечение контракта, %", lambda t: float(t.contract_security_percent) if t.contract_security_percent is not None else None),
    "independent_guarantee_required": ("Независимая гарантия", lambda t: "Да" if t.independent_guarantee_required is True else "Нет" if t.independent_guarantee_required is False else "Неизвестно"),
    "bid_security_form": ("Форма обеспечения заявки", lambda t: t.bid_security_form),
    "contract_security_form": ("Форма обеспечения контракта", lambda t: t.contract_security_form),
    "advance_percent": ("Аванс, %", lambda t: float(t.advance_percent) if t.advance_percent is not None else None),
    "sme_only": ("Только для СМП", lambda t: "Да" if t.sme_only is True else "Нет" if t.sme_only is False else "Неизвестно"),
    "national_regime": ("Национальный режим", lambda t: ", ".join(t.national_regime or [])),
    "okpd2": ("ОКПД2", lambda t: t.okpd2),
    "participant_requirements": ("Требования к участникам", lambda t: t.participant_requirements),
    "advantages": ("Преимущества", lambda t: t.advantages),
    "payment_terms": ("Условия оплаты", lambda t: t.payment_terms),
    "payment_after_delivery_days": ("Срок оплаты после поставки, дней", lambda t: t.payment_after_delivery_days),
    "winner": ("Победитель", lambda t: t.winner_organization.name if t.winner_organization else None),
    "final_price": ("Цена контракта", lambda t: float(t.final_price) if t.final_price is not None else None),
    "participants_count": ("Количество участников", lambda t: t.participants_count),
    "lots_count": ("Количество лотов", lambda t: len(t.lots or [])),
}


def _excel_datetime(value, has_time: bool = True):
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone(timedelta(hours=3))).replace(tzinfo=None)
    return value if has_time else value.date()


async def _build_tenders_xlsx(ids: list[uuid.UUID], columns: list[str], db: AsyncSession):
    if not ids:
        raise HTTPException(status_code=400, detail="Передайте хотя бы один id закупки")
    if len(ids) > 10000:
        raise HTTPException(status_code=413, detail="За один экспорт можно выгрузить не более 10 000 закупок")
    selected_columns = columns or list(EXPORT_COLUMNS)
    unknown = sorted(set(selected_columns) - set(EXPORT_COLUMNS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"Неизвестные столбцы: {', '.join(unknown)}")

    stmt = (
        select(Tender)
        .where(Tender.id.in_(ids))
        .options(
            selectinload(Tender.customer),
            selectinload(Tender.platform),
            selectinload(Tender.winner_organization),
            selectinload(Tender.lots),
        )
    )
    rows = (await db.execute(stmt)).scalars().all()
    by_id = {row.id: row for row in rows}
    ordered = [by_id[tender_id] for tender_id in ids if tender_id in by_id]

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Закупки"
    sheet.append([EXPORT_COLUMNS[key][0] for key in selected_columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for tender in ordered:
        sheet.append([EXPORT_COLUMNS[key][1](tender) for key in selected_columns])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column_cells in sheet.columns:
        letter = column_cells[0].column_letter
        width = min(max(max(len(str(cell.value or "")) for cell in column_cells) + 2, 12), 60)
        sheet.column_dimensions[letter].width = width

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="tenderos-export.xlsx"'},
    )


@router.get("/export.xlsx")
async def export_tenders_xlsx(
    ids: list[uuid.UUID] = Query(default=[], max_length=500),
    columns: list[str] = Query(default=[]),
    db: AsyncSession = Depends(get_db),
):
    """Совместимость со старым GET API экспорта (не более 500 id)."""
    return await _build_tenders_xlsx(ids, columns, db)


@router.post("/export.xlsx")
async def export_tenders_xlsx_post(
    payload: TenderExportRequest,
    db: AsyncSession = Depends(get_db),
):
    """Экспорт выбранных или всех найденных закупок в XLSX без длинного URL."""
    return await _build_tenders_xlsx(payload.ids, payload.columns, db)



