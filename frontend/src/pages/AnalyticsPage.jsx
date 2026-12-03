import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client.js";
import { formatMoney } from "../utils/format.js";

const STATUS_LABELS = {
  analysis: "Анализ",
  approval: "Согласование",
  preparing_bid: "Подготовка заявки",
  submitted: "Заявка подана",
  won: "Выиграна",
  lost: "Проиграна",
  declined: "Отказались",
  new: "Новая",
  review: "Рассмотрение",
};

export default function AnalyticsPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    api.getAnalytics()
      .then((result) => { if (!cancelled) setData(result); })
      .catch((err) => { if (!cancelled) setError(err instanceof ApiError ? err.message : "Не удалось загрузить аналитику"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="page"><div className="empty-state">Загрузка аналитики…</div></div>;
  if (error) return <div className="page"><div className="page__hint">{error}</div></div>;
  if (!data) return null;

  const overview = data.overview;
  const maxCustomer = Math.max(1, ...data.top_customers.map((row) => row.nmck_total));
  const amountLabel = (rows) => rows.length
    ? rows.map((row) => formatMoney(row.total, row.currency)).join(" · ")
    : "—";
  return (
    <div className="page analytics-page">
      <div className="page__header">
        <div>
          <h1>Аналитика</h1>
          <p className="page__hint">{data.scope}</p>
        </div>
        <button type="button" onClick={() => { setLoading(true); api.getAnalytics().then(setData).catch((err) => setError(err.message)).finally(() => setLoading(false)); }}>
          Обновить
        </button>
      </div>

      <div className="analytics-kpis">
        <div className="analytics-kpi"><span>Закупок в работе</span><strong>{overview.tenders_count}</strong></div>
        <div className="analytics-kpi"><span>Суммарная НМЦК</span><strong>{amountLabel(overview.nmck_by_currency)}</strong></div>
        <div className="analytics-kpi"><span>Цена заключённых контрактов</span><strong>{amountLabel(overview.final_price_by_currency)}</strong></div>
        <div className="analytics-kpi"><span>Отмечено как выигранные</span><strong>{overview.marked_won_count}</strong></div>
      </div>

      <div className="analytics-grid">
        <section className="analytics-card">
          <h2>Воронка закупок</h2>
          {data.status_breakdown.length ? data.status_breakdown.map((row) => (
            <div className="analytics-status-row" key={row.status}>
              <span>{STATUS_LABELS[row.status] || row.status}</span>
              <strong>{row.count}</strong>
              <div className="analytics-bar"><i style={{ width: `${Math.max(3, row.count / Math.max(1, overview.tenders_count) * 100)}%` }} /></div>
            </div>
          )) : <p className="page__hint">Пока нет закупок на рабочей доске.</p>}
        </section>

        <section className="analytics-card">
          <h2>Основные заказчики</h2>
          {data.top_customers.length ? (
            <div className="analytics-table-wrap">
              <table className="analytics-table">
                <thead><tr><th>Заказчик</th><th>Закупок</th><th>Сумма НМЦК</th></tr></thead>
                <tbody>{data.top_customers.map((row) => (
                  <tr key={row.inn || row.name}>
                    <td><strong>{row.name}</strong><small>ИНН {row.inn || "не указан"}</small></td>
                    <td>{row.tenders_count}</td>
                    <td>
                      <div>{formatMoney(row.nmck_total, row.currency)}</div>
                      <div className="analytics-bar"><i style={{ width: `${row.nmck_total / maxCustomer * 100}%` }} /></div>
                    </td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : <p className="page__hint">Данные о заказчиках появятся после добавления закупок в «Мои тендеры».</p>}
        </section>
      </div>

      <section className="analytics-card">
        <h2>Конкуренты по участию в ваших закупках</h2>
        <p className="page__hint">Расчёт строится только по участникам, которых источник раскрыл в протоколах. Если протоколы не содержат идентифицируемых участников, строки не появятся.</p>
        {data.competitors.length ? (
          <div className="analytics-table-wrap">
            <table className="analytics-table">
              <thead><tr><th>Организация</th><th>Участий</th><th>Побед</th><th>Проигрышей</th><th>Средняя цена заявки</th></tr></thead>
              <tbody>{data.competitors.map((row) => (
                <tr key={row.inn || row.name}>
                  <td><strong>{row.name}</strong><small>ИНН {row.inn || "не указан"}</small></td>
                  <td>{row.participations}</td>
                  <td>{row.wins}</td>
                  <td>{row.losses}</td>
                  <td>{row.average_bid == null ? "—" : formatMoney(row.average_bid, row.currency)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <p className="page__hint">Пока нет достаточных данных о конкурентах в протоколах закупок на вашей доске.</p>}
      </section>
    </div>
  );
}
