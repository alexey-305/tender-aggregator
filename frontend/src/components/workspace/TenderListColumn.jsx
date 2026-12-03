import { useEffect, useState } from "react";
import { api, ApiError } from "../../api/client.js";
import { formatMoney, daysLeftLabel } from "../../utils/format.js";

// Средняя колонка — список закупок, подходящих под activeKey (встроенный
// "Все тендеры"/"Избранное" или сохранённый шаблон слева). Ширина задаётся
// в CSS (workspace__list) как 1.5x левой колонки, см. styles.css.
export default function TenderListColumn({
  activeKey,
  selectedId,
  onSelectTender,
  refreshToken,
  savedByTenderId,
  statusColors,
}) {
  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [q, setQ] = useState("");
  const [activeOnly, setActiveOnly] = useState(false);

  useEffect(() => {
    if (!activeKey) return;
    let cancelled = false;
    setLoading(true);
    setError(null);

    const request =
      activeKey.type === "template"
        ? api.runSearchTemplate(activeKey.id)
        : api.listTenders({
            page_size: 100,
            is_favorite: activeKey.id === "favorites" ? true : undefined,
            q: q || undefined,
            active_only: activeOnly || undefined,
          });

    request
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return;
        if (!cancelled) setError("Не удалось загрузить список — бэкенд недоступен");
      })
      .finally(() => !cancelled && setLoading(false));

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeKey, q, activeOnly, refreshToken]);

  return (
    <div className="workspace-list">
      <div className="workspace-list__header">
        <h2>{activeKey?.label || "Тендеры"}</h2>
        <span className="workspace-list__total">{data.total} найдено</span>
      </div>

      {activeKey?.type === "builtin" && (
        <>
          <input
            className="workspace-list__search"
            type="text"
            placeholder="Поиск по предмету закупки…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <label className="workspace-list__active-only">
            <input
              type="checkbox"
              checked={activeOnly}
              onChange={(e) => setActiveOnly(e.target.checked)}
            />
            Только активные
          </label>
        </>
      )}

      {error && <div className="page__hint">{error}</div>}

      {loading ? (
        <div className="empty-state">Загрузка…</div>
      ) : data.items.length === 0 ? (
        <div className="empty-state">Ничего не найдено по этому ключу.</div>
      ) : (
        <div className="workspace-list__items">
          {data.items.map((tender) => {
            // Цвет статуса (настраивается на странице "Настройки") подсвечивает
            // строку тендера слева — виден прямо в списке, без открытия карточки.
            const saved = savedByTenderId?.get(tender.id);
            const color = saved ? statusColors?.[saved.status] : null;
            return (
              <button
                key={tender.id}
                type="button"
                className={
                  "workspace-list__card" + (selectedId === tender.id ? " workspace-list__card--active" : "")
                }
                style={color ? { borderLeft: `4px solid ${color}` } : undefined}
                onClick={() => onSelectTender(tender.id)}
              >
                <div className="workspace-list__card-top">
                  <span className="workspace-list__card-law">{tender.law}</span>
                  {tender.is_favorite && <span title="Избранное">⭐</span>}
                </div>
                <div className="workspace-list__card-subject">{tender.subject}</div>
                {(data.document_matches?.[tender.id] || []).slice(0, 2).map((match) => (
                  <div className="workspace-list__document-match" key={match.document_id}>
                    <span className="workspace-list__document-match-title">
                      Совпадение: {match.file_name}{match.page_number ? ` · стр. ${match.page_number}` : ""}
                    </span>
                    <span className="workspace-list__document-match-snippet">{match.snippet}</span>
                  </div>
                ))}
                <div className="workspace-list__card-customer">{tender.customer?.name || "—"}</div>
                <div className="workspace-list__card-bottom">
                  <span className="workspace-list__card-money">
                    {formatMoney(tender.nmck, tender.currency)}
                  </span>
                  {daysLeftLabel(tender.submission_end_date) && (
                    <span className="workspace-list__card-deadline">
                      {daysLeftLabel(tender.submission_end_date)}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
