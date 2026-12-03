import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client.js";
import { MOCK_TENDERS } from "../api/mockData.js";
import FilterBar from "../components/FilterBar.jsx";
import TenderTable from "../components/TenderTable.jsx";
import KanbanBoard from "../components/KanbanBoard.jsx";

export default function TendersPage({ forceView, favoritesOnly = false }) {
  const [filters, setFilters] = useState({});
  const [view, setView] = useState(forceView || "table");
  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [usingMock, setUsingMock] = useState(false);
  const [addedIds, setAddedIds] = useState(new Set());
  const [workboardError, setWorkboardError] = useState(null);
  const [compareIds, setCompareIds] = useState(new Set());
  const [showCompare, setShowCompare] = useState(false);

  useEffect(() => {
    setCompareIds(new Set());
    setShowCompare(false);
  }, [filters]);

  // TendersPage используется на нескольких маршрутах (/, /kanban, /favorites) —
  // React переиспользует один и тот же инстанс компонента, поэтому вид
  // нужно синхронизировать с пропом при каждой смене маршрута.
  useEffect(() => {
    if (forceView) setView(forceView);
  }, [forceView]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .listTenders(filters)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setUsingMock(false);
        }
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          // Токен истёк/недействителен — AuthContext уже получил событие
          // auth:unauthorized и уведёт на /login, здесь просто не мешаем этому мок-данными.
          if (!cancelled) setLoading(false);
          return;
        }
        // backend недоступен (сеть/500) — показываем тестовые данные, чтобы видеть интерфейс
        if (!cancelled) {
          setData(MOCK_TENDERS);
          setUsingMock(true);
        }
      })
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [filters]);

  const toggleFavorite = async (tender) => {
    const next = { ...tender, is_favorite: !tender.is_favorite };
    setData((d) => ({ ...d, items: d.items.map((t) => (t.id === tender.id ? next : t)) }));
    if (!usingMock) {
      try {
        await api.updateTender(tender.id, { is_favorite: next.is_favorite });
      } catch {
        // откат при ошибке API
        setData((d) => ({ ...d, items: d.items.map((t) => (t.id === tender.id ? tender : t)) }));
      }
    }
  };

  const changeStatus = async (tenderId, status) => {
    setData((d) => ({
      ...d,
      items: d.items.map((t) => (t.id === tenderId ? { ...t, status } : t)),
    }));
    if (!usingMock) {
      try {
        await api.updateTender(tenderId, { status });
      } catch {
        // игнорируем — пользователь может повторить действие
      }
    }
  };

  const addToWorkboard = async (tender) => {
    if (usingMock) {
      setWorkboardError("Бэкенд недоступен — показаны тестовые данные, добавление в работу недоступно");
      return;
    }
    try {
      await api.addSavedTender(tender.id);
      setAddedIds((prev) => new Set(prev).add(tender.id));
      setWorkboardError(null);
    } catch (err) {
      setWorkboardError(err instanceof ApiError ? err.message : "Не удалось добавить тендер в работу");
    }
  };

  const items = favoritesOnly ? data.items.filter((t) => t.is_favorite) : data.items;
  const compareItems = items.filter((t) => compareIds.has(t.id));

  const toggleCompare = (tender) => {
    setCompareIds((previous) => {
      const next = new Set(previous);
      if (next.has(tender.id)) {
        next.delete(tender.id);
      } else if (next.size < 4) {
        next.add(tender.id);
      }
      return next;
    });
  };

  return (
    <div className="page">
      <div className="page__header">
        <h1>{favoritesOnly ? "Избранное" : "Поиск тендеров"}</h1>
        {usingMock && (
          <span className="page__hint">Бэкенд недоступен — показаны тестовые данные</span>
        )}
      </div>

      {!favoritesOnly && (
        <FilterBar filters={filters} onChange={setFilters} view={view} onViewChange={setView} />
      )}

      {workboardError && <div className="page__hint">{workboardError}</div>}

      {compareIds.size > 0 && (
        <div className="compare-toolbar">
          <span>Выбрано для сравнения: {compareIds.size} из 4</span>
          <button type="button" className="btn-primary" onClick={() => setShowCompare(true)} disabled={compareItems.length < 2}>
            Сравнить закупки
          </button>
          <button type="button" className="btn-secondary" onClick={() => { setCompareIds(new Set()); setShowCompare(false); }}>
            Очистить
          </button>
          {compareItems.length < compareIds.size && <span className="page__hint">Часть выбранных закупок больше не отображается в текущей выборке.</span>}
        </div>
      )}

      {showCompare && compareItems.length >= 2 && (
        <TenderCompareTable tenders={compareItems} onClose={() => setShowCompare(false)} />
      )}

      {loading ? (
        <div className="empty-state">Загрузка…</div>
      ) : view === "table" || favoritesOnly ? (
        <TenderTable
          tenders={items}
          onToggleFavorite={toggleFavorite}
          onAddToWorkboard={addToWorkboard}
          addedIds={addedIds}
          documentSnippets={data.document_snippets}
          compareIds={compareIds}
          onToggleCompare={toggleCompare}
        />
      ) : (
        <KanbanBoard tenders={items} onStatusChange={changeStatus} />
      )}
    </div>
  );
}



function formatCompareMoney(value, currency = "RUB") {
  if (value == null) return "—";
  return new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(value);
}

function formatCompareDate(value, hasTime = true) {
  if (!value) return "—";
  return new Intl.DateTimeFormat(
    "ru-RU",
    hasTime ? { dateStyle: "medium", timeStyle: "short" } : { dateStyle: "medium" },
  ).format(new Date(value));
}

function TenderCompareTable({ tenders, onClose }) {
  const rows = [
    ["Заказчик", (t) => t.customer?.name || "—"],
    ["ИНН заказчика", (t) => t.customer?.inn || "—"],
    ["Предмет закупки", (t) => t.subject || t.title || "—"],
    ["Категория предмета", (t) => ({ goods: "Товар", work: "Работа", service: "Услуга" })[t.procurement_category] || "Не определено"],
    ["НМЦК", (t) => formatCompareMoney(t.nmck, t.currency)],
    ["Регион заказчика", (t) => t.region || "—"],
    ["Способ закупки", (t) => t.procedure_type || "—"],
    ["Срок подачи заявок", (t) => formatCompareDate(t.submission_end_date, t.submission_end_date_has_time)],
    ["Обеспечение заявки", (t) => t.bid_security_required == null ? "Не определено" : t.bid_security_required ? [t.bid_security_amount != null ? formatCompareMoney(t.bid_security_amount, t.currency) : null, t.bid_security_percent != null ? `${t.bid_security_percent}%` : null, t.bid_security_form].filter(Boolean).join(" · ") || "Требуется" : "Не требуется"],
    ["Обеспечение контракта", (t) => t.contract_security_required == null ? "Не определено" : t.contract_security_required ? [t.contract_security_amount != null ? formatCompareMoney(t.contract_security_amount, t.currency) : null, t.contract_security_percent != null ? `${t.contract_security_percent}%` : null, t.contract_security_form].filter(Boolean).join(" · ") || "Требуется" : "Не требуется"],
    ["Независимая гарантия", (t) => t.independent_guarantee_required == null ? "Не определено" : t.independent_guarantee_required ? "Требуется" : "Не требуется"],
    ["Аванс", (t) => t.advance_percent == null ? "Не определён" : `${t.advance_percent}%`],
    ["Условия оплаты", (t) => t.payment_terms || "Не определены"],
    ["Требования к участникам", (t) => t.participant_requirements || "Не определены"],
    ["Место поставки / исполнения", (t) => t.delivery_address || "—"],
    ["Основные характеристики объекта", (t) => t.description || t.subject || "—"],
    ["Ссылка на извещение", (t) => t.source_url || "—"],
  ];

  return (
    <section className="compare-panel">
      <div className="compare-panel__header">
        <h2>Сравнение закупок</h2>
        <button type="button" className="btn-secondary" onClick={onClose}>Закрыть сравнение</button>
      </div>
      <div className="compare-panel__scroll">
        <table className="compare-table">
          <thead>
            <tr>
              <th>Параметр</th>
              {tenders.map((t) => (
                <th key={t.id}>
                  <strong>{t.registry_number}</strong>
                  <span>{t.law}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, getter]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                {tenders.map((t) => (
                  <td key={t.id}>{getter(t)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
