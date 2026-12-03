"""
Реальный найденный баг (2026-12-03, правки пользователя "ключи" — "больше
полей для фильтра в шаблоне"): frontend/src/pages/SearchTemplatesPage.jsx
сохранял ключевую фразу под filters["phrase"], а
app/services/search_monitoring.py::apply_search_template_filters читал
только filters["q"] — ключевая фраза НИ РАЗУ фактически не применялась как
фильтр, ни в фоновом мониторинге, ни в "прогнать ключ" (GET
/api/search-templates/{id}/tenders). Этот файл проверяет:
1. Фикс этого бага — и что уже существующие в базе шаблоны со старым ключом
   "phrase" тоже продолжают работать (обратная совместимость).
2. Новые поля, которые apply_search_template_filters теперь поддерживает:
   okpd2 (префикс группы) и active_only (та же семантика, что у GET
   /api/tenders).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import Organization, ProcedureType, Tender, TenderLaw, TenderStatus
from app.services.search_monitoring import apply_search_template_filters, find_template_tenders

REGION = "ТЕСТ-КЛЮЧИ-РЕГИОН"


async def _make_tender(session, **kwargs) -> Tender:
    defaults = dict(
        title="Поставка оборудования",
        subject="Поставка компьютерного оборудования",
        law=TenderLaw.FZ_44,
        region=REGION,
    )
    defaults.update(kwargs)
    tender = Tender(**defaults)
    session.add(tender)
    await session.flush()
    return tender


async def _run(session, filters: dict) -> set[str]:
    stmt = apply_search_template_filters(select(Tender), filters)
    stmt = stmt.where(Tender.region == REGION)
    result = await session.execute(stmt)
    return {str(t.id) for t in result.scalars().all()}


@pytest.mark.asyncio
async def test_q_key_actually_filters_by_subject(db_session):
    # Реальный баг: раньше ни один из этих двух тендеров не отфильтровывался
    # по фразе, потому что фраза сохранялась под "phrase", а не "q".
    matching = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000001", subject="Капитальный ремонт кровли школы №5"
    )
    other = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000002", subject="Поставка канцелярских товаров"
    )
    await db_session.commit()

    ids = await _run(db_session, {"q": "ремонт кровли"})
    assert str(matching.id) in ids
    assert str(other.id) not in ids


@pytest.mark.asyncio
async def test_legacy_phrase_key_still_works_for_old_templates(db_session):
    # Обратная совместимость: шаблоны, сохранённые старой версией формы (до
    # фикса), хранят фразу под "phrase" — они должны продолжить работать без
    # необходимости вручную пересоздавать каждый ключ.
    matching = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000003", subject="Капитальный ремонт кровли школы №7"
    )
    await db_session.commit()

    ids = await _run(db_session, {"phrase": "ремонт кровли"})
    assert str(matching.id) in ids


@pytest.mark.asyncio
async def test_okpd2_filters_by_group_prefix(db_session):
    matching = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000004", okpd2="26.20.11.110"
    )
    other_group = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000005", okpd2="14.12.11.110"
    )
    no_code = await _make_tender(db_session, registry_number="TEST-KEYS-0000000006", okpd2=None)
    await db_session.commit()

    ids = await _run(db_session, {"okpd2": "26.20"})
    assert str(matching.id) in ids
    assert str(other_group.id) not in ids
    assert str(no_code.id) not in ids


@pytest.mark.asyncio
async def test_active_only_excludes_expired_and_closed(db_session):
    now = datetime.now(timezone.utc)
    active = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000007",
        status=TenderStatus.PUBLISHED,
        submission_end_date=now + timedelta(days=2),
    )
    expired = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000008",
        status=TenderStatus.PUBLISHED,
        submission_end_date=now - timedelta(days=2),
    )
    cancelled = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000009",
        status=TenderStatus.CANCELLED,
        submission_end_date=now + timedelta(days=10),
    )
    await db_session.commit()

    ids = await _run(db_session, {"active_only": True})
    assert str(active.id) in ids
    assert str(expired.id) not in ids
    assert str(cancelled.id) not in ids


@pytest.mark.asyncio
async def test_combined_filters_are_all_applied_together(db_session):
    # Шаблон с несколькими полями одновременно — все должны учитываться
    # (это и есть смысл "больше полей для фильтра в шаблоне").
    matching = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000010",
        subject="Капитальный ремонт кровли административного здания",
        law=TenderLaw.FZ_223,
        okpd2="43.91.19.000",
        nmck=5_000_000,
        status=TenderStatus.PUBLISHED,
    )
    wrong_law = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000011",
        subject="Капитальный ремонт кровли склада",
        law=TenderLaw.FZ_44,
        okpd2="43.91.19.000",
        nmck=5_000_000,
        status=TenderStatus.PUBLISHED,
    )
    too_cheap = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000012",
        subject="Капитальный ремонт кровли гаража",
        law=TenderLaw.FZ_223,
        okpd2="43.91.19.000",
        nmck=100_000,
        status=TenderStatus.PUBLISHED,
    )
    await db_session.commit()

    ids = await _run(
        db_session,
        {"q": "ремонт кровли", "law": "223-ФЗ", "okpd2": "43.91", "min_nmck": 1_000_000, "status": "published"},
    )
    assert str(matching.id) in ids
    assert str(wrong_law.id) not in ids
    assert str(too_cheap.id) not in ids


@pytest.mark.asyncio
async def test_procedure_type_filter(db_session):
    auction = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000013",
        procedure_type=ProcedureType.ELECTRONIC_AUCTION,
    )
    single_supplier = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000014",
        procedure_type=ProcedureType.SINGLE_SUPPLIER,
    )
    await db_session.commit()

    ids = await _run(db_session, {"procedure_type": "электронный аукцион"})
    assert str(auction.id) in ids
    assert str(single_supplier.id) not in ids


@pytest.mark.asyncio
async def test_customer_filter_by_inn_or_name(db_session):
    hospital = Organization(inn="6450000002", name='ГБУЗ "Областная больница №2"')
    school = Organization(inn="6450000003", name='МБОУ "Школа №9"')
    db_session.add_all([hospital, school])
    await db_session.flush()

    hospital_tender = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000015", customer_id=hospital.id
    )
    school_tender = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000016", customer_id=school.id
    )
    await db_session.commit()

    by_inn = await _run(db_session, {"customer": "6450000002"})
    assert str(hospital_tender.id) in by_inn
    assert str(school_tender.id) not in by_inn

    by_name = await _run(db_session, {"customer": "школа"})
    assert str(school_tender.id) in by_name
    assert str(hospital_tender.id) not in by_name



@pytest.mark.asyncio
async def test_profile_fulltext_uses_document_index_ids_and_does_not_require_subject_match(db_session, monkeypatch):
    # В документе закупки найден ключ, хотя в названии/предмете закупки его нет.
    document_only = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-DOC-0001",
        subject="Поставка оборудования для предприятия",
        title="Поставка оборудования",
    )
    other = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-DOC-0002",
        subject="Поставка канцелярских товаров",
        title="Канцелярия",
    )
    await db_session.commit()

    async def fake_search_template_ids(filters):
        assert filters["q"] == "насосная станция"
        return [str(document_only.id)]

    monkeypatch.setattr(
        "app.services.search_monitoring.search_template_ids",
        fake_search_template_ids,
    )
    matches = await find_template_tenders(db_session, {"q": "насосная станция"})
    assert [str(item.id) for item in matches] == [str(document_only.id)]
    assert str(other.id) not in {str(item.id) for item in matches}


@pytest.mark.asyncio
async def test_profile_exclusions_apply_without_inclusion_terms(db_session):
    allowed = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-EXC-0001",
        subject="Поставка промышленного насоса",
    )
    excluded = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-EXC-0002",
        subject="Аренда промышленного насоса",
    )
    await db_session.commit()

    matches = await find_template_tenders(
        db_session,
        {"exclude_terms": ["аренда"]},
    )
    ids = {str(item.id) for item in matches}
    assert str(allowed.id) in ids
    assert str(excluded.id) not in ids
