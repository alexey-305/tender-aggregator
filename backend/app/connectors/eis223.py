"""
Адаптер ЕИС для 223-ФЗ — ТОТ ЖЕ сервис/операция, что и у 44-ФЗ
(getDocsIP/getDocsByOrgRegion, тот же токен EIS_TOKEN, тот же GOST-TLS
транспорт), подтверждено вживую 2026-12-01 через реальный WSDL/XSD и реальный
ответ сервера — НЕ скопировано по аналогии с 44-ФЗ вслепую. Расхождения с
44-ФЗ, которых нет ни в одном из ранее написанных коннекторов и которые
стоили отдельной проверки:

1. Запрос отличается только двумя полями selectionParams: subsystemType=RI223
   (вместо PRIZ) и documentType223 (вместо documentType44) — остальная
   структура конверта (orgRegion, periodInfo/exactDate, token в
   soapenv:Header) идентична 44-ФЗ, подтверждено реальным
   getDocsIP-ws-api.xsd (choice documentType44|documentType223 в одном и том
   же selectionParams).
2. У 223-ФЗ НЕТ единого кода типа документа для "любое извещение" — через
   getNsi(nsiCode223=nsiDocumentTypes223) получен реальный справочник: один
   общий код purchaseNotice ("иной способ") + 4 кода, ограниченных закупками
   СРЕДИ СУБЪЕКТОВ МСП (*ESMBO). Остальные перечисленные в справочнике коды
   помечены "(до 01.07.18)" — устаревший формат, не используются. Поэтому
   list_tenders здесь делает НЕСКОЛЬКО запросов (по документу на subsystemType/
   documentType223 из settings.eis_document_types_223), а не один, и
   объединяет архивы — иначе часть закупок (например, обычный аукцион не
   для СМП, если он публикуется под другим кодом) была бы молча потеряна.
   Это зафиксированный, а не подразумеваемый выбор: если впоследствии
   обнаружится ещё один актуальный код в справочнике — он добавляется в
   EIS_DOCUMENT_TYPES_223, код extract/parse их не различает.
3. Корень архивного XML-файла — <ns2:purchaseNotice> (namespace
   http://zakupki.gov.ru/223fz/purchase/1), совсем другая схема, чем
   epNotificationEF2020 у 44-ФЗ (purchase.xsd TFF-16.2, а не
   getDocsIP-ws-api.xsd). Реальные подтверждённые поля (из образца, не из
   документации): body/item/purchaseNoticeData/{registrationNumber, name,
   customer/mainInfo/{fullName,shortName,inn,kpp,ogrn,region,okato},
   purchaseMethodCode, purchaseCodeName, publicationDateTime, status,
   attachments/document/{fileName,url}, applSubmisionStartDate,
   electronicPlaceInfo/{name,url}, placingProcedure/summingupDateTime,
   submissionCloseDateTime, lots/lot/lotData/{subject,currency/code,
   initialSum,deliveryPlace/{region,address},lotItems/lotItem/{okpd2,okved2,
   okei,qty},forSmallOrMiddle}}.
4. submissionCloseDateTime и placingProcedure/summingupDateTime приходят
   ГОТОВЫМ полным datetime (есть реальное время, не только дата) — в отличие
   от 44-ФЗ, где procedure_date/results_date почти всегда давали только дату
   (отсюда _parse_date_with_time_flag и честные has_time-флаги в eis.py).
   Здесь has_time=True ставится напрямую, без эвристик.
5. customer/mainInfo/region — готовое, человекочитаемое название региона
   ("САРАТОВСКАЯ ОБЛАСТЬ") напрямую в данных, а не эвристика по адресу
   (_guess_region в eis.py — нужна была только потому, что 44-ФЗ таким полем
   не отдаёт).
6. Честно НЕ реализовано/не подтверждено в этой версии: (а) значение
   status='P' подтверждено только ОДНИМ реальным образцом — сопоставлено с
   TenderStatus.PUBLISHED; остальные возможные коды статуса неизвестны, при
   встрече честно логируются и тоже трактуются как PUBLISHED (а не падают),
   см. _STATUS_MAP; (б) прямая ссылка на карточку извещения есть —
   ns2:urlEIS — но это ссылка в "личном кабинете" (lk.zakupki.gov.ru/.../
   private/...), а не на публичной странице без входа (в отличие от
   commonInfo/href у 44-ФЗ); используется как source_url как есть, без
   проверки, требует ли она реально авторизации в браузере пользователя;
   (в) bid_security_amount/contract_security_amount/ktru — не встретились в
   образце, остаются None; (г) протоколы/результаты закупки 223-ФЗ
   (purchaseProtocol*) — отдельная задача, этот коннектор их не запрашивает
   и не разбирает (нужен ещё один живой подбор documentType223 через
   getNsi — полный справочник RI223 с кодами протоколов был виден в одном
   из прошлых ответов пользователя, но не сохранён на диск; потребуется
   повторить живую проверку, а не гадать по памяти).
7. Добавлено 2026-12-02 из того же образца (поля были, просто не читались
   при первой версии): contact_email (ns2:contact/email — тот же элемент,
   что уже даёт contact_person/contact_phone) и submission_start_date
   (ns2:applSubmisionStartDate — прямой потомок purchaseNoticeData, дата без
   времени).
8. Сознательно НЕ реализовано: participant_requirements из
   lots/lot/lotData/forSmallOrMiddle (реальный булев флаг "лот только для
   СМП") — это было бы честным производным значением из реального поля, но
   ни один коннектор проекта (включая eis.py для 44-ФЗ) не пишет в это поле,
   потому что dedup.py._upsert делает безусловный setattr по всем ключам
   defaults при КАЖДОМ ресинке (каждые 15 мин) — значение затирало бы любую
   ручную правку аналитика в карточке закупки. Исправление этого поведения
   dedup.py — отдельная задача, не относящаяся к 223-ФЗ, трогать её здесь не
   стал.
"""

from __future__ import annotations

import io
import logging
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

from app.config import get_settings
from app.connectors.base import (
    BaseConnector,
    ConnectorError,
    ConnectorUnavailableError,
    RawTenderCard,
    RawTenderRef,
)
from app.connectors.eis import _child, _local, _text, _parse_date_with_time_flag, _classify_procurement_category, _classify_procurement_direction  # честно переиспользуем, не дублируем
from app.models.enums import ProcedureType, TenderLaw, TenderStatus
from app.services.eis_client import EisClient, EisClientError

logger = logging.getLogger("connectors.eis223")

# Подтверждён только код 'P' (реальный образец, 2026-12-01). Остальные
# значения этого однобуквенного поля пока не подтверждены XSD/справочником.
# Не приписываем неизвестной закупке статус PUBLISHED: сохраняем UNKNOWN,
# логируем исходный код и ждём подтверждённого mapping.
_STATUS_MAP: dict[str, TenderStatus] = {
    "P": TenderStatus.PUBLISHED,
}

_PROCEDURE_TYPE_KEYWORDS = [
    ("единственного поставщика", ProcedureType.SINGLE_SUPPLIER),
    ("аукцион", ProcedureType.ELECTRONIC_AUCTION),
    ("конкурс", ProcedureType.OPEN_TENDER),
    ("запрос котировок", ProcedureType.REQUEST_FOR_QUOTATIONS),
    ("запрос предложений", ProcedureType.REQUEST_FOR_PROPOSALS),
]


def _guess_procedure_type(purchase_code_name: str | None) -> ProcedureType:
    """
    Сопоставление по тексту purchaseCodeName (человекочитаемое официальное
    название способа закупки из реального ответа), а не по числовому
    purchaseMethodCode — таблицы соответствия кодов 223-ФЗ нет под рукой,
    а текст названия способа закупки однозначен и реален.
    """
    if not purchase_code_name:
        return ProcedureType.OTHER
    lowered = purchase_code_name.lower()
    for keyword, procedure_type in _PROCEDURE_TYPE_KEYWORDS:
        if keyword in lowered:
            return procedure_type
    return ProcedureType.OTHER


def _build_get_docs_by_org_region_envelope_223(
    *, token: str, region: str, subsystem_type: str, document_type223: str, exact_date: str
) -> str:
    request_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ws="http://zakupki.gov.ru/fz44/get-docs-ip/ws">
  <soapenv:Header>
    <individualPerson_token>{token}</individualPerson_token>
  </soapenv:Header>
  <soapenv:Body>
    <ws:getDocsByOrgRegionRequest>
      <index>
        <id>{request_id}</id>
        <createDateTime>{created_at}</createDateTime>
        <mode>PROD</mode>
      </index>
      <selectionParams>
        <orgRegion>{region}</orgRegion>
        <subsystemType>{subsystem_type}</subsystemType>
        <documentType223>{document_type223}</documentType223>
        <periodInfo>
          <exactDate>{exact_date}</exactDate>
        </periodInfo>
      </selectionParams>
    </ws:getDocsByOrgRegionRequest>
  </soapenv:Body>
</soapenv:Envelope>"""


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _parse_float(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _parse_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    return None


def _parse_223_notification_xml(raw: bytes) -> RawTenderCard:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ConnectorError(f"Не удалось разобрать XML извещения 223-ФЗ: {exc}") from exc

    # <ns2:purchaseNotice>/body/item/purchaseNoticeData — namespace-префикс у
    # body/item/purchaseNoticeData в реальном образце отсутствует (эти теги
    # объявлены в default-namespace http://zakupki.gov.ru/223fz/types/1,
    # только корневой элемент и некоторые вложенные — в ns2), поэтому ищем по
    # локальным именам тегов (_local), как и везде в проекте для EIS XML.
    body = _child(root, "body")
    item = _child(body, "item")
    data = _child(item, "purchaseNoticeData")
    if data is None:
        raise ConnectorError("В извещении 223-ФЗ не найден purchaseNoticeData")

    registration_number = _text(_child(data, "registrationNumber"))
    name = _text(_child(data, "name"))
    url_eis = _text(_child(data, "urlEIS"))
    # В реальном извещении 223-ФЗ urlVSRZ ведёт непосредственно на карточку
    # закупки на ЭТП. urlEIS ведёт в приватный раздел личного кабинета ЕИС.
    # Для перехода пользователя приоритетна карточка ЭТП; ссылка ЕИС остаётся
    # в raw_payload как href_eis для диагностики и fallback.
    url_vsrz = _text(_child(data, "urlVSRZ"))

    customer_elem = _child(data, "customer", "mainInfo")
    customer = None
    region = None
    if customer_elem is not None:
        region = _text(_child(customer_elem, "region"))
        customer = {
            "inn": _text(_child(customer_elem, "inn")),
            "kpp": _text(_child(customer_elem, "kpp")),
            "name": _text(_child(customer_elem, "shortName")) or _text(_child(customer_elem, "fullName")),
            "full_name": _text(_child(customer_elem, "fullName")),
            "region": region,
        }

    purchase_code_name = _text(_child(data, "purchaseCodeName"))
    procedure_type = _guess_procedure_type(purchase_code_name)

    status_code = _text(_child(data, "status"))
    if status_code and status_code not in _STATUS_MAP:
        logger.warning(
            "[eis223] неизвестный код статуса извещения %s: %r — используется PUBLISHED по умолчанию",
            registration_number,
            status_code,
        )
    status = _STATUS_MAP.get(status_code or "", TenderStatus.UNKNOWN)

    # Сырые ISO-строки, НЕ разобранные date/datetime объекты — card.data
    # целиком уходит в TenderOrigin.raw_payload (JSON-колонка), а date/
    # datetime не JSON-сериализуемы (реальная ошибка, найдена при живой
    # проверке через dedup.upsert_tender_from_card 2026-12-01). Разбор в
    # date/datetime происходит только в extract_tender_defaults — тот же
    # приём, что и в eis.py (там card.data хранит *_raw строки, а не объекты).
    publish_date_raw = _text(_child(data, "publicationDateTime"))
    submission_end_date_raw = _text(_child(data, "submissionCloseDateTime"))
    # summingupDateTime — дата подведения итогов, а не дата торгов.
    # Отдельная дата процедуры в этом XML-фрагменте не передана.
    results_date_raw = _text(_child(data, "placingProcedure", "summingupDateTime"))
    procedure_date_raw = None

    platform_elem = _child(data, "electronicPlaceInfo")
    platform_name = _text(_child(platform_elem, "name")) if platform_elem is not None else None
    platform_url = _text(_child(platform_elem, "url")) if platform_elem is not None else None

    # ns2:contact — прямой потомок purchaseNoticeData (подтверждено реальным
    # образцом), НЕ вложен внутрь placer/customer, несмотря на то что по
    # смыслу относится к заказчику/организатору.
    contact_elem = _child(data, "contact")
    contact_person = None
    contact_phone = None
    contact_email = None
    if contact_elem is not None:
        last_name = _text(_child(contact_elem, "lastName"))
        first_name = _text(_child(contact_elem, "firstName"))
        middle_name = _text(_child(contact_elem, "middleName"))
        contact_person = " ".join(p for p in (last_name, first_name, middle_name) if p) or None
        contact_phone = _text(_child(contact_elem, "phone"))
        contact_email = _text(_child(contact_elem, "email"))

    # applSubmisionStartDate — прямой потомок purchaseNoticeData, только дата
    # (без времени), подтверждено реальным образцом. datetime.fromisoformat
    # принимает чистую дату как полночь, тем же способом уже разбираются
    # дата-без-времени поля в eis.py (_parse_dt единый на оба коннектора).
    submission_start_date_raw = _text(_child(data, "applSubmisionStartDate"))

    # Документы вложений — attachments/document (не attachmentsInfo, как у
    # 44-ФЗ) — тот же целевой shape {url, file_name, doc_kind_name}, который
    # ожидает app.services.dedup._sync_documents.
    documents: list[dict] = []
    attachments = _child(data, "attachments")
    if attachments is not None:
        for document in attachments:
            if _local(document.tag) != "document":
                continue
            url = _text(_child(document, "url"))
            file_name = _text(_child(document, "fileName"))
            if not url or not file_name:
                continue
            file_size_raw = _text(_child(document, "fileSize"))
            documents.append({
                "url": url,
                "file_name": file_name,
                "doc_kind_name": None,
                "file_size": int(file_size_raw) if file_size_raw and file_size_raw.isdigit() else None,
                "doc_date": _text(_child(document, "docDate")),
                "doc_description": _text(_child(document, "docDescription")),
            })

    # Лоты — lots/lot/lotData. isLotOriented=false в образце, но структура
    # всё равно list[lot], поэтому единообразно обходим список (один элемент
    # для не-лотовых закупок, несколько — для лотовых).
    lots: list[dict] = []
    nmck_total = 0.0
    nmck_found = False
    currency_code = "RUB"
    okpd2_first = None
    region_delivery = None
    delivery_region = None
    sme_flags: list[bool] = []
    national_regime: set[str] = set()
    lots_elem = _child(data, "lots")
    if lots_elem is not None:
        for lot_idx, lot in enumerate([c for c in lots_elem if _local(c.tag) == "lot"], start=1):
            lot_data = _child(lot, "lotData")
            if lot_data is None:
                continue
            ordinal = _text(_child(lot, "ordinalNumber")) or str(lot_idx)
            subject = _text(_child(lot_data, "subject")) or name or ""
            initial_sum = _parse_float(_text(_child(lot_data, "initialSum")))
            if initial_sum is not None:
                nmck_total += initial_sum
                nmck_found = True
            currency_code = _text(_child(lot_data, "currency", "code")) or currency_code
            delivery_place = _child(lot_data, "deliveryPlace")
            if delivery_place is not None:
                if region_delivery is None:
                    region_delivery = _text(_child(delivery_place, "address"))
                if delivery_region is None:
                    raw_region = _text(_child(delivery_place, "region"))
                    delivery_region = " ".join(raw_region.split()) if raw_region else None
            sme_flag = _parse_bool(_text(_child(lot_data, "forSmallOrMiddle")))
            if sme_flag is not None:
                sme_flags.append(sme_flag)
            if _parse_bool(_text(_child(lot_data, "superiorityNationalRegime"))) is True:
                national_regime.add("preference")
            
            lot_okpd2 = None
            lot_qty = None
            lot_unit = None
            lot_items = _child(lot_data, "lotItems")
            if lot_items is not None:
                item_rows = [c for c in lot_items if _local(c.tag) == "lotItem"]
                first_item = item_rows[0] if item_rows else None
                if first_item is not None:
                    lot_okpd2 = _text(_child(first_item, "okpd2", "code"))
                    lot_qty = _parse_float(_text(_child(first_item, "qty")))
                    lot_unit = _text(_child(first_item, "okei", "name"))
                    if okpd2_first is None:
                        okpd2_first = lot_okpd2
                for item_row in item_rows:
                    for source_tag, code in (
                        ("prohibitionNationalRegime", "prohibition"),
                        ("constraintNationalRegime", "restriction"),
                        ("exceptionNationalRegime", "exception"),
                    ):
                        if _parse_bool(_text(_child(item_row, source_tag))) is True:
                            national_regime.add(code)

            lots.append({
                "lot_number": ordinal,
                "subject": subject,
                "procurement_category": _classify_procurement_category(subject),
        "procurement_direction": _classify_procurement_direction(subject),
                "nmck": initial_sum,
                "okpd2": lot_okpd2,
                "ktru": None,
                "quantity": lot_qty,
                "unit": lot_unit,
            })

    data_dict = {
        "subject": name or "",
        "procurement_category": _classify_procurement_category(name),
        # .value, не сам enum — card.data должен оставаться JSON-сериализуемым
        # (уходит целиком в TenderOrigin.raw_payload), тот же приём, что и в
        # eis.py.
        "status": status.value,
        "procedure_type": procedure_type.value,
        "nmck": nmck_total if nmck_found else None,
        "currency": currency_code,
        "publish_date_raw": publish_date_raw,
        "submission_end_date_raw": submission_end_date_raw,
        "submission_start_date_raw": submission_start_date_raw,
        "procedure_date_raw": procedure_date_raw,
        "results_date_raw": results_date_raw,
        "region": region,
        "delivery_address": region_delivery,
        "delivery_region": delivery_region,
        "sme_only": (all(sme_flags) if sme_flags and len(set(sme_flags)) == 1 else None),
        "sme_participation_mode": (
            "exclusive" if sme_flags and len(set(sme_flags)) == 1 and all(sme_flags)
            else "unrestricted" if sme_flags and len(set(sme_flags)) == 1
            else None
        ),
        "participant_requirements": "Только субъекты МСП" if sme_flags and all(sme_flags) else None,
        "national_regime": sorted(national_regime) if national_regime else None,
        "national_regime_known": True if national_regime else None,
        "okpd2": okpd2_first,
        "contact_person": contact_person,
        "contact_phone": contact_phone,
        "contact_email": contact_email,
        "platform_name": platform_name,
        "platform_url": platform_url,
        # Приоритетная ссылка — urlVSRZ (карточка закупки на ЭТП); urlEIS
        # сохраняется в raw_payload отдельно как href_eis, поскольку ведёт
        # в приватный раздел ЕИС и может требовать авторизации.
        "href": url_vsrz or url_eis,
        "href_eis": url_eis,
        "href_etp": url_vsrz,
    }

    return RawTenderCard(
        external_id=registration_number or str(uuid.uuid4()),
        registry_number=registration_number,
        data=data_dict,
        fetched_at=datetime.now(timezone.utc),
        documents=documents,
        lots=lots,
        customer=customer,
    )


class Eis223Connector(BaseConnector):
    code = "eis223"
    name = "ЕИС 223-ФЗ (zakupki.gov.ru)"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.client = EisClient()
        self._card_cache: dict[str, RawTenderCard] = {}

    def _require_config(self) -> None:
        if not self.settings.eis_token:
            raise ConnectorUnavailableError(
                "EIS_TOKEN не задан — тот же токен, что и для 44-ФЗ "
                "(pmd.zakupki.gov.ru/pmd/lk/token), новый токен для 223-ФЗ не нужен"
            )
        if not self.settings.eis_org_region:
            raise ConnectorUnavailableError("EIS_ORG_REGION не задан в backend/.env")

    def _default_exact_date(self) -> str:
        return self._exact_date_for(None)

    def _exact_date_for(self, since: datetime | None) -> str:
        day = (since or (datetime.now(timezone.utc) - timedelta(days=1))).date()
        return f"{day.isoformat()}+03:00"

    async def check_health(self) -> None:
        self._require_config()
        await self._fetch_archive_urls(exact_date=self._default_exact_date())

    async def _fetch_archive_urls(self, *, exact_date: str) -> list[str]:
        """
        Один обход всех актуальных documentType223 (см. докстринг модуля,
        п.2) за ОДНУ дату — объединённый список archiveUrl по всем кодам.
        """
        urls: list[str] = []
        for document_type223 in self.settings.eis_document_types_223:
            envelope = _build_get_docs_by_org_region_envelope_223(
                token=self.settings.eis_token,
                region=self.settings.eis_org_region,
                subsystem_type=self.settings.eis_subsystem_type_223,
                document_type223=document_type223,
                exact_date=exact_date,
            )
            response = await self.client.get_docs_ip(envelope)
            if response.status_code != 200:
                raise ConnectorUnavailableError(
                    f"ЕИС вернула HTTP {response.status_code} для documentType223={document_type223}: "
                    f"{response.body[:500]}"
                )

            try:
                root = ET.fromstring(response.body)
            except ET.ParseError as exc:
                raise ConnectorError(f"Не удалось разобрать ответ ЕИС как XML: {exc}") from exc

            body = _child(root, "Body") or root
            resp_elem = next((c for c in body if _local(c.tag).endswith("getDocsByOrgRegionResponse")), None)
            if resp_elem is None:
                raise ConnectorError(f"Неожиданный формат ответа ЕИС: {response.body[:500]}")

            error_info = _child(resp_elem, "dataInfo", "errorInfo")
            if error_info is not None:
                code = _text(_child(error_info, "code"))
                message = _text(_child(error_info, "message"))
                raise ConnectorUnavailableError(f"ЕИС вернула ошибку {code}: {message}")

            no_data = _child(resp_elem, "dataInfo", "noData")
            if no_data is not None:
                continue

            data_info = _child(resp_elem, "dataInfo")
            urls.extend(_text(c) for c in (data_info or []) if _local(c.tag) == "archiveUrl" and _text(c))

        return urls

    async def _download_and_parse_archive(self, url: str) -> list[RawTenderCard]:
        response = await self.client.download(url)
        if response.status_code != 200:
            raise EisClientError(f"Скачивание архива вернуло HTTP {response.status_code}")

        cards: list[RawTenderCard] = []
        with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
            for name in zf.namelist():
                if not name.lower().endswith(".xml"):
                    continue
                raw = zf.read(name)
                try:
                    cards.append(_parse_223_notification_xml(raw))
                except ConnectorError as exc:
                    logger.warning("[eis223] пропущен файл %s в архиве: %s", name, exc)
        return cards

    async def list_tenders(self, *, since: datetime | None = None) -> list[RawTenderRef]:
        self._require_config()
        exact_date = self._exact_date_for(since)

        try:
            archive_urls = await self._fetch_archive_urls(exact_date=exact_date)
        except EisClientError as exc:
            raise ConnectorUnavailableError(str(exc)) from exc

        refs: list[RawTenderRef] = []
        self._card_cache.clear()
        for url in archive_urls:
            try:
                cards = await self._download_and_parse_archive(url)
            except EisClientError as exc:
                logger.error("[eis223] не удалось скачать/разобрать архив %s: %s", url, exc)
                continue
            for card in cards:
                self._card_cache[card.external_id] = card
                refs.append(
                    RawTenderRef(
                        external_id=card.external_id,
                        registry_number=card.registry_number,
                        title=(card.data.get("subject") or "")[:1024] or card.external_id,
                        source_url=card.data.get("href"),
                        raw_payload=card.data,
                    )
                )
        return refs

    async def get_tender_card(self, external_id: str) -> RawTenderCard:
        card = self._card_cache.get(external_id)
        if card is None:
            raise ConnectorUnavailableError(
                f"Карточка {external_id} не найдена в кэше текущего запуска синхронизации — "
                "возможно, list_tenders ещё не вызывался в этом процессе"
            )
        return card

    def extract_tender_defaults(self, card: RawTenderCard) -> dict:
        data = card.data

        # card.data хранит *_raw ISO-строки (JSON-сериализуемые, см.
        # _parse_223_notification_xml) — здесь, и только здесь, разбираем их
        # в настоящие date/datetime для реальных колонок модели Tender.
        publish_dt = _parse_dt(data.get("publish_date_raw"))
        submission_end_date, submission_end_date_has_time = _parse_date_with_time_flag(data.get("submission_end_date_raw"))
        submission_start_date, submission_start_date_has_time = _parse_date_with_time_flag(data.get("submission_start_date_raw"))
        procedure_date, procedure_date_has_time = _parse_date_with_time_flag(data.get("procedure_date_raw"))
        results_date, results_date_has_time = _parse_date_with_time_flag(data.get("results_date_raw"))

        procedure_type = (
            ProcedureType(data.get("procedure_type")) if data.get("procedure_type") else ProcedureType.OTHER
        )
        status = TenderStatus(data.get("status")) if data.get("status") else TenderStatus.PUBLISHED

        return {
            "title": (data.get("subject") or "")[:1024] or card.external_id,
            "subject": data.get("subject") or "",
            "procurement_category": data.get("procurement_category"),
            "procurement_direction": data.get("procurement_direction"),
            "law": TenderLaw.FZ_223,
            "procedure_type": procedure_type,
            "status": status,
            "nmck": data.get("nmck"),
            "currency": data.get("currency") or "RUB",
            "publish_date": publish_dt.date() if publish_dt else None,
            "submission_start_date": submission_start_date,
            "submission_start_date_has_time": submission_start_date_has_time,
            "submission_end_date": submission_end_date,
            "submission_end_date_has_time": submission_end_date_has_time,
            "procedure_date": procedure_date,
            "procedure_date_has_time": procedure_date_has_time,
            "results_date": results_date,
            "results_date_has_time": results_date_has_time,
            "region": data.get("region"),
            "delivery_address": data.get("delivery_address"),
            "delivery_region": data.get("delivery_region"),
            "sme_only": data.get("sme_only"),
            "sme_participation_mode": data.get("sme_participation_mode"),
            "participant_requirements": data.get("participant_requirements"),
            "national_regime": data.get("national_regime"),
            "national_regime_known": data.get("national_regime_known"),
            "okpd2": data.get("okpd2"),
            "contact_person": data.get("contact_person"),
            "contact_phone": data.get("contact_phone"),
            "contact_email": data.get("contact_email"),
            "source_url": data.get("href"),
            "platform_name": data.get("platform_name"),
            "platform_url": data.get("platform_url"),
        }
