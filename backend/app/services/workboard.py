"""
Вычисление "этапа" карточки рабочей доски — какую из трёх верхних вкладок
(подача заявок/аукцион/подписание контракта, раздел 11 ТЗ, по образцу
Тендервин) показать для конкретной сохранённой закупки.

Это сознательно НЕ отдельное хранимое поле и не ещё один статус-дубликат:
WorkboardStatus — ручной пайплайн пользователя (анализ/согласование/
подготовка заявки/подана/победа/проигрыш/отказ — см. STATUS_ORDER во
frontend/src/constants/workboard.js), Tender.status — статус самой процедуры
от источника (публикация/работа комиссии/завершена и т.п.), а stage() лишь
честно комбинирует уже существующие данные для отображения.

Реальный баг (правки пользователя, 2026-11-27/28, раздел про разделение
статусов доски): раньше ЛЮБОЙ нетерминальный статус автоматически уезжал в
"auction", как только проходил дедлайн подачи заявок — не считаясь с тем, что
пользователь мог сам выставить "Подготовка заявки" (ещё не подана!) или
"Анализ"/"Согласование". Цитата пользователя: "Если пользователь присваивает
закупке статус «Подготовка заявки», закупка автоматически попадает в плашку
«Подача заявок» ... Сейчас все такие закупки ошибочно попадают в «Аукцион»."

Правило теперь:
- WON/LOST/DECLINED всегда "contract" — пользователь сам решил, что заявочный
  этап для этой закупки закрыт, независимо от дедлайна подачи.
- ANALYSIS/APPROVAL/PREPARING_BID (а также устаревшие NEW/REVIEW — см.
  frontend/src/constants/workboard.js) — всегда "applications", даже если
  дедлайн уже прошёл. Это осознанный ручной статус пользователя ("ещё
  готовлю/согласовываю заявку"), и дедлайн сам по себе не повод тихо
  переносить карточку в другую вкладку без участия пользователя.
- SUBMITTED ("Подана") — единственный нетерминальный статус, для которого
  дедлайн действительно имеет значение: заявка уже отправлена, и после
  закрытия приёма заявок закупка объективно переходит в стадию аукциона.
  Если дедлайн ещё не наступил — остаётся "applications" (тот же канбан,
  колонка "Подана").
- если по каким-то причинам дедлайна нет (Tender.submission_end_date is
  None) — SUBMITTED тоже остаётся "applications": переносить в "auction"
  без реального дедлайна означало бы гадать.

Никакой фоновой задачи/миграции статуса это не требует: stage пересчитывается
на лету при каждом ответе API, поэтому не может "зависнуть" устаревшим.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.models import SavedTender, WorkboardStatus

TERMINAL_STATUSES = frozenset({WorkboardStatus.WON, WorkboardStatus.LOST, WorkboardStatus.DECLINED})

Stage = str  # "applications" | "auction" | "contract"


def compute_stage(saved: SavedTender) -> Stage:
    if saved.status in TERMINAL_STATUSES:
        return "contract"

    if saved.status != WorkboardStatus.SUBMITTED:
        # Статус явно говорит "ещё готовлю заявку" — дедлайн не переопределяет
        # ручной выбор пользователя.
        return "applications"

    deadline = saved.tender.submission_end_date if saved.tender is not None else None
    if deadline is not None:
        # Дедлайны из источников (ЕИС и т.п.) приходят timezone-aware; на
        # случай наивного datetime (ручное создание в тестах/скриптах)
        # честно считаем его UTC, а не падаем на сравнении naive/aware.
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if deadline <= datetime.now(timezone.utc):
            return "auction"

    return "applications"
