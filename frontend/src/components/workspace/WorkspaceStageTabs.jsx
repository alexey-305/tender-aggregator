import { useNavigate } from "react-router-dom";
import { TABS } from "../../constants/workboard.js";

// Статичная строка наверху рабочего пространства — дубликат вкладок рабочей
// доски (/workboard) с количеством тендеров в каждой, для быстрого обзора,
// не покидая поиск. Сама ничего не фильтрует в среднем столбце (поэтому
// "статична") — клик переносит на полноценную доску с нужной вкладкой.
export default function WorkspaceStageTabs({ savedTenders, enabledCodes }) {
  const navigate = useNavigate();
  const visibleTabs = TABS.filter((t) => enabledCodes.includes(t.code));

  if (visibleTabs.length === 0) return null;

  const countFor = (tab) => savedTenders.filter((i) => i.stage === tab.code).length;

  return (
    <div className="workspace-stage-tabs" aria-label="Этапы закупок">
      {visibleTabs.map((tab) => (
        <button
          key={tab.code}
          type="button"
          className="workspace-stage-tabs__item"
          onClick={() => navigate(`/workboard?tab=${tab.code}`)}
          title="Открыть на рабочей доске"
        >
          {tab.label}
          <span className="kanban__count">{countFor(tab)}</span>
        </button>
      ))}
    </div>
  );
}
