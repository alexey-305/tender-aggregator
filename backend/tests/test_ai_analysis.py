"""
Тесты сервиса ИИ-анализа документации (раздел 14 ТЗ, Этап 12).

Реальный сетевой вызов модели (anthropic.AsyncAnthropic) здесь НЕ делается —
в песочнице нет API-ключа и нет доступа к api.anthropic.com. Честно
проверяется весь остальной путь против настоящего Postgres: сборка
промпта/контекста документов, разбор и строгая валидация ответа модели
(включая обязательную ссылку на реально существующий документ-источник —
п.14 ТЗ), запись AIReport/AIChatMessage, и явные ошибки (AIAnalysisError /
AIServiceUnavailableError) вместо тихого фейкового результата. Для этого
вызов модели подменяется стабом AIClient, реализующим тот же протокол, что
и AnthropicAIClient.
"""

from __future__ import annotations

import json
import uuid

import pytest

from app.models import Tender, TenderDocument, TenderLaw
from app.services.ai_analysis import (
    AIAnalysisError,
    AIServiceUnavailableError,
    _ModelReply,
    continue_ai_chat,
    generate_ai_report,
    get_ai_client,
)


class StubAIClient:
    def __init__(self, reply_text: str, model_version: str = "stub-model-v1"):
        self.reply_text = reply_text
        self.model_version = model_version
        self.calls: list[dict] = []

    async def complete(self, *, system: str, messages: list[dict[str, str]]) -> _ModelReply:
        self.calls.append({"system": system, "messages": messages})
        return _ModelReply(text=self.reply_text, model_version=self.model_version)


async def _make_tender_with_document(db_session, *, text: str = "Срок поставки — 30 дней с даты заключения контракта."):
    tender = Tender(
        registry_number=f"TEST-AI-{uuid.uuid4().hex[:12]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    document = TenderDocument(
        tender_id=tender.id,
        file_name="tz.docx",
        file_url="http://example.invalid/tz.docx",
        extracted_text=text,
    )
    db_session.add(document)
    await db_session.flush()

    return tender, document


def _valid_report_json(document_id: uuid.UUID) -> str:
    return json.dumps(
        {
            "summary": "Поставка оборудования с монтажом.",
            "requirements": [
                {
                    "text": "Товар должен соответствовать ГОСТ",
                    "source_document_id": str(document_id),
                    "quote": "Срок поставки — 30 дней",
                }
            ],
            "risks": [],
            "key_dates": [
                {
                    "text": "Срок поставки",
                    "value": "30 дней с даты заключения контракта",
                    "source_document_id": str(document_id),
                    "quote": "Срок поставки — 30 дней с даты заключения контракта.",
                }
            ],
            "security": [],
        },
        ensure_ascii=False,
    )


@pytest.mark.asyncio
async def test_generate_ai_report_happy_path(db_session):
    tender, document = await _make_tender_with_document(db_session)
    stub = StubAIClient(_valid_report_json(document.id))

    report = await generate_ai_report(db_session, tender_id=tender.id, client=stub)

    assert report.tender_id == tender.id
    assert report.model_provider == "anthropic"
    assert report.model_version == "stub-model-v1"
    assert report.structured_result["summary"] == "Поставка оборудования с монтажом."
    assert len(report.structured_result["requirements"]) == 1
    # Документ реально передан модели в контексте промпта (по id и тексту).
    assert str(document.id) in stub.calls[0]["messages"][0]["content"]
    assert "Срок поставки" in stub.calls[0]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_generate_ai_report_without_documents_raises_honest_error(db_session):
    tender = Tender(
        registry_number=f"TEST-AI-NODOC-{uuid.uuid4().hex[:8]}",
        title="Закупка без вложений",
        subject="Закупка без вложений",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    with pytest.raises(AIAnalysisError):
        await generate_ai_report(db_session, tender_id=tender.id, client=StubAIClient("{}"))


@pytest.mark.asyncio
async def test_generate_ai_report_rejects_fabricated_source_document(db_session):
    """
    п.14 ТЗ: модель не должна иметь возможности сослаться на документ,
    которого не было среди переданных ей — иначе отчёт выглядит
    подтверждённым цитатой, которой на самом деле нет.
    """
    tender, _document = await _make_tender_with_document(db_session)
    fabricated_id = uuid.uuid4()
    stub = StubAIClient(_valid_report_json(fabricated_id))

    with pytest.raises(AIAnalysisError, match="не входящий в переданные"):
        await generate_ai_report(db_session, tender_id=tender.id, client=stub)


@pytest.mark.asyncio
async def test_generate_ai_report_rejects_non_json_reply(db_session):
    tender, _document = await _make_tender_with_document(db_session)
    stub = StubAIClient("Конечно, вот анализ: это хорошая закупка!")

    with pytest.raises(AIAnalysisError):
        await generate_ai_report(db_session, tender_id=tender.id, client=stub)


@pytest.mark.asyncio
async def test_generate_ai_report_rejects_missing_required_field(db_session):
    tender, document = await _make_tender_with_document(db_session)
    incomplete = json.dumps({"summary": "ок", "requirements": [], "risks": []}, ensure_ascii=False)
    stub = StubAIClient(incomplete)

    with pytest.raises(AIAnalysisError, match="отсутствуют обязательные поля"):
        await generate_ai_report(db_session, tender_id=tender.id, client=stub)


@pytest.mark.asyncio
async def test_continue_ai_chat_appends_messages_in_order(db_session):
    tender, document = await _make_tender_with_document(db_session)
    stub = StubAIClient(_valid_report_json(document.id))
    report = await generate_ai_report(db_session, tender_id=tender.id, client=stub)

    chat_stub = StubAIClient("Срок поставки — 30 дней, это указано в проекте контракта.")
    assistant_message = await continue_ai_chat(
        db_session,
        report_id=report.id,
        user_id=None,
        content="Какой срок поставки?",
        client=chat_stub,
    )

    assert assistant_message.role == "assistant"
    assert "30 дней" in assistant_message.content

    # Модель должна была увидеть и сам отчёт (JSON), и вопрос пользователя.
    sent_system = chat_stub.calls[0]["system"]
    assert "summary" in sent_system
    sent_messages = chat_stub.calls[0]["messages"]
    assert sent_messages[-1] == {"role": "user", "content": "Какой срок поставки?"}


@pytest.mark.asyncio
async def test_get_ai_client_without_api_key_is_unavailable(monkeypatch):
    from app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("AI_API_KEY", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(AIServiceUnavailableError):
            get_ai_client()
    finally:
        get_settings.cache_clear()
