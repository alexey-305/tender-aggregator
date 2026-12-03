"""
Тесты идут против настоящего PostgreSQL (см. docker-compose.yml /
backend/.env.example), не против SQLite-заглушки — модели используют
PostgreSQL-специфичные типы (UUID, ENUM), так что только реальный Postgres
показывает реальное поведение.

Каждый тест получает свой движок с NullPool (без переиспользования
соединений между тестами/event loop'ами pytest-asyncio) и собственную
транзакцию, которая откатывается по завершении — тестовые данные никогда
не остаются в базе.
"""

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings


@pytest_asyncio.fixture
async def db_session():
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)

    connection = await engine.connect()
    transaction = await connection.begin()
    session = AsyncSession(bind=connection, expire_on_commit=False)

    try:
        yield session
    finally:
        await session.close()
        await transaction.rollback()
        await connection.close()
        await engine.dispose()
