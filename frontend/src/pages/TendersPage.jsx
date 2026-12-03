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

      {loading ? (
        <div className="empty-state">Загрузка…</div>
      ) : view === "table" || favoritesOnly ? (
        <TenderTable
          tenders={items}
          onToggleFavorite={toggleFavorite}
          onAddToWorkboard={addToWorkboard}
          addedIds={addedIds}
          documentSnippets={data.document_snippets}
        />
      ) : (
        <KanbanBoard tenders={items} onStatusChange={changeStatus} />
      )}
    </div>
  );
}
