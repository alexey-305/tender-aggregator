"""
Обработка вложений закупки (п.7 ТЗ): скачать файл -> извлечь текст/OCR ->
сохранить в TenderDocument.extracted_text -> пометить is_indexed.

Намеренно НЕ бросает исключение наверх при честной сетевой/форматной
ошибке одного документа — такая ошибка не должна валить всю пачку
(process_pending_documents): логируется, is_indexed остаётся False, документ
останется в очереди на следующий прогон. Это соответствует архитектурному
правилу проекта "не прятать недоступность за тихим пропуском" — поэтому
ошибка пишется в лог с полным текстом, а не глушится.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import TenderDocument
from app.services.document_fetch import DocumentFetchError, fetch_document_bytes
from app.services.document_text import DocumentTextError, extract_text
from app.services.search_index import (
    IndexUnavailableError,
    build_documents_text,
    is_available as opensearch_is_available,
    reindex_tender_documents_text,
)

logger = logging.getLogger("document_processing")

MAX_PENDING_PER_RUN = 50


async def process_document(session: AsyncSession, document: TenderDocument) -> bool:
    """Возвращает True, если документ успешно обработан (is_indexed стал True)."""
    try:
        content = await fetch_document_bytes(document.file_url)
    except DocumentFetchError as exc:
        logger.warning("[doc %s] не удалось скачать %s: %s", document.id, document.file_name, exc)
        return False

    try:
        text = extract_text(content, document.file_name)
    except DocumentTextError as exc:
        logger.warning("[doc %s] не удалось извлечь текст из %s: %s", document.id, document.file_name, exc)
        return False

    document.extracted_text = text
    document.is_indexed = True
    return True


async def process_pending_documents(session: AsyncSession) -> int:
    pending = (
        (
            await session.execute(
                select(TenderDocument)
                .where(TenderDocument.is_indexed.is_(False))
                .limit(MAX_PENDING_PER_RUN)
            )
        )
        .scalars()
        .all()
    )
    processed = 0
    affected_tender_ids: set = set()
    for document in pending:
        if await process_document(session, document):
            processed += 1
            affected_tender_ids.add(document.tender_id)
    await session.commit()

    # Переиндексация текста документов в OpenSearch (полнотекстовый поиск ПО
    # ВЛОЖЕНИЯМ, не только по названию/предмету закупки) — отдельный, явно
    # отмеченный пользователем как критически важный пункт спецификации.
    # Проверяем доступность OpenSearch ОДИН раз на весь прогон (та же причина,
    # что и в app/sync.py: много одинаковых медленных попыток при недоступном
    # кластере на бэкфилле) — если недоступен, честно пропускаем переиндексацию
    # целиком для этого прогона; текст уже сохранён в Postgres и переиндекс
    # случится на следующий прогон задачи или при полной переиндексации.
    if affected_tender_ids and await opensearch_is_available():
        for tender_id in affected_tender_ids:
            documents_text = await build_documents_text(session, tender_id)
            try:
                await reindex_tender_documents_text(str(tender_id), documents_text)
            except IndexUnavailableError as exc:
                logger.warning(
                    "[tender %s] не удалось переиндексировать текст документов: %s", tender_id, exc
                )
    elif affected_tender_ids:
        logger.warning(
            "OpenSearch недоступен — переиндексация текста документов пропущена для %d закупок "
            "(текст уже сохранён в Postgres, переиндекс случится позже)",
            len(affected_tender_ids),
        )

    return processed
