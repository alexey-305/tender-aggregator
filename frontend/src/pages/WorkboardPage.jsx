import { useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { api, ApiError } from "../api/client.js";
import { useAuth } from "../auth/AuthContext.jsx";
import WorkboardColumn from "../components/WorkboardColumn.jsx";
import AuctionBoard from "../components/AuctionBoard.jsx";
import { TABS } from "../constants/workboard.js";

export default function WorkboardPage() {
  const { me } = useAuth();
  const location = useLocation();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [activeTab, setActiveTab] = useState(null);

  const enabledCodes = me?.account?.enabled_workboard_tabs || ["applications", "auction", "contract"];
  const enabledStatuses = me?.account?.enabled_quick_statuses || ["analysis", "approval", "preparing_bid", "submitted", "won", "lost", "declined"];
  const visibleTabs = useMemo(() => TABS.filter((t) => enabledCodes.includes(t.code)), [enabledCodes]);

  useEffect(() => {
    // Переход из статической строки на WorkspacePage (?tab=...) сразу
    // открывает нужную вкладку, если она реально включена в настройках.
    const requestedTab = new URLSearchParams(location.search).get("tab");
    if (requestedTab && visibleTabs.some((t) => t.code === requestedTab)) {
      setActiveTab(requestedTab);
      return;
    }
    // Если текущая вкладка выключили в настройках (или это первая загрузка) —
    // переключаемся на первую оставшуюся включённой.
    if (visibleTabs.length === 0) {
      setActiveTab(null);
    } else if (!visibleTabs.some((t) => t.code === activeTab)) {
      setActiveTab(visibleTabs[0].code);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visibleTabs, location.search]);

  const load = () => {
    setLoading(true);
    api
      .listSavedTenders()
      .then((res) => {
        setItems(res);
        setError(null);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return; // уйдём на /login через AuthContext
        setError("Не удалось загрузить рабочую доску — бэкенд недоступен");
      })
      .finally(() => setLoading(false));
  };

  useEffect(load, []);

  const changeStatus = async (savedTenderId, status) => {
    setItems((prev) => prev.map((i) => (i.id === savedTenderId ? { ...i, status } : i)));
    try {
      await api.updateSavedTender(savedTenderId, { status });
    } finally {
      // Статус изменился -> stage на бэкенде мог тоже измениться (например,
      // карточка ушла из "Аукцион" в "Подписание контракта") — честный
      // пересчёт только на сервере, поэтому просто перезагружаем список,
      // а не угадываем новый stage на фронте.
      load();
    }
  };

  const hide = async (savedTenderId) => {
    setItems((prev) => prev.filter((i) => i.id !== savedTenderId));
    try {
      await api.updateSavedTender(savedTenderId, { is_hidden: true });
    } catch {
      load();
    }
  };

  const changeLabels = async (savedTenderId, labels) => {
    setItems((prev) => prev.map((i) => (i.id === savedTenderId ? { ...i, labels } : i)));
    try {
      await api.updateSavedTender(savedTenderId, { labels });
    } catch {
      load();
    }
  };

  const currentTab = TABS.find((t) => t.code === activeTab);
  const itemsForTab = currentTab ? items.filter((i) => i.stage === currentTab.code) : [];

  return (
    <div className="page">
      <div className="page__header">
        <h1>Мои тендеры</h1>
      </div>
      <p className="page__description">
        Тендеры, взятые в работу из общего поиска. Карточка со статусом «Подана» переходит в «Аукцион»
        сама, как только проходит срок подачи заявок — остальные статусы («Анализ», «Согласование»,
        «Подготовка заявки») остаются в «Подаче заявок», пока вы не измените статус вручную. Какие
        вкладки показывать — в <Link to="/settings">настройках</Link>.
      </p>

      {error && <div className="page__hint">{error}</div>}

      {visibleTabs.length === 0 ? (
        <div className="empty-state">
          Все вкладки рабочей доски скрыты — включите хотя бы одну в <Link to="/settings">настройках</Link>.
        </div>
      ) : (
        <div className="workboard-tabs">
          {visibleTabs.map((tab) => (
            <button
              key={tab.code}
              type="button"
              className={"workboard-tabs__item" + (tab.code === activeTab ? " workboard-tabs__item--active" : "")}
              onClick={() => setActiveTab(tab.code)}
            >
              {tab.label}
              <span className="kanban__count">{items.filter((i) => i.stage === tab.code).length}</span>
            </button>
          ))}
        </div>
      )}

      {loading ? (
        <div className="empty-state">Загрузка…</div>
      ) : items.length === 0 ? (
        <div className="empty-state">
          Рабочая доска пуста — добавьте тендер кнопкой «В работу» на странице поиска.
        </div>
      ) : currentTab?.statuses ? (
        <WorkboardColumn
          items={itemsForTab}
          statuses={currentTab.statuses.filter((status) => enabledStatuses.includes(status))}
          onStatusChange={changeStatus}
          onHide={hide}
          onLabelsChange={changeLabels}
        />
      ) : currentTab ? (
        <AuctionBoard items={itemsForTab} onStatusChange={changeStatus} onHide={hide} onLabelsChange={changeLabels} />
      ) : null}
    </div>
  );
}
