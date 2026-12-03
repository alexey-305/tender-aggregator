from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.deps import get_current_account_id
from app.main import app
from app.models import (
    Account,
    Organization,
    ParticipantResult,
    SavedTender,
    Tender,
    TenderLaw,
    TenderParticipant,
    TenderStatus,
    WorkboardStatus,
)


@pytest.mark.asyncio
async def test_analytics_is_scoped_to_current_account(db_session):
    account_a = Account(name="Analytics account A")
    account_b = Account(name="Analytics account B")
    customer = Organization(inn="6459000001", name="Customer A")
    competitor = Organization(inn="6459000002", name="Competitor A")
    db_session.add_all([account_a, account_b, customer, competitor])
    await db_session.flush()

    tender_a = Tender(
        registry_number="TEST-ANALYTICS-0001",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
        nmck=1000000,
        final_price=900000,
    )
    tender_b = Tender(
        registry_number="TEST-ANALYTICS-0002",
        title="Поставка компьютеров",
        subject="Поставка компьютеров",
        law=TenderLaw.FZ_223,
        nmck=500000,
    )
    db_session.add_all([tender_a, tender_b])
    await db_session.flush()
    db_session.add_all([
        SavedTender(account_id=account_a.id, tender_id=tender_a.id, status=WorkboardStatus.WON),
        SavedTender(account_id=account_b.id, tender_id=tender_b.id),
        TenderParticipant(
            tender_id=tender_a.id,
            organization_id=competitor.id,
            bid_price=900000,
            result=ParticipantResult.WON,
        ),
    ])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_account_id] = lambda: account_a.id
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/analytics/overview")
        assert response.status_code == 200
        payload = response.json()
        assert payload["overview"]["tenders_count"] == 1
        assert payload["overview"]["nmck_by_currency"] == [{"currency": "RUB", "total": 1000000.0}]
        assert payload["overview"]["marked_won_count"] == 1
        assert payload["top_customers"][0]["name"] == "Customer A"
        assert payload["competitors"][0]["name"] == "Competitor A"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_customer_analytics_reports_activity_reduction_and_winners(db_session):
    account = Account(name="Customer analytics account")
    customer = Organization(inn="6459000999", name="Customer analytics", full_name="Customer analytics LLC")
    winner = Organization(inn="6459000888", name="Winner LLC")
    db_session.add_all([account, customer, winner])
    await db_session.flush()
    tender = Tender(
        registry_number="TEST-CUSTOMER-ANALYTICS-01",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
        nmck=1000000,
        final_price=850000,
        status=TenderStatus.COMPLETED,
    )
    failed = Tender(
        registry_number="TEST-CUSTOMER-ANALYTICS-02",
        title="Поставка двигателей",
        subject="Поставка двигателей",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
        nmck=500000,
        status=TenderStatus.FAILED,
    )
    db_session.add_all([tender, failed])
    await db_session.flush()
    db_session.add(TenderParticipant(
        tender_id=tender.id,
        organization_id=winner.id,
        bid_price=850000,
        result=ParticipantResult.WON,
    ))
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_account_id] = lambda: account.id
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/analytics/customers/" + str(customer.id))
        assert response.status_code == 200
        payload = response.json()
        assert payload["summary"]["tenders_count"] == 2
        assert payload["summary"]["failed_count"] == 1
        assert payload["summary"]["average_reduction_percent"] == pytest.approx(15.0)
        assert payload["top_winners"][0]["name"] == "Winner LLC"
        assert payload["top_winners"][0]["wins"] == 1
    finally:
        app.dependency_overrides.clear()
