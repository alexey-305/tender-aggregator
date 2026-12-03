import { useEffect, useState } from "react";
import { api } from "../../api/client.js";

export default function CustomerAnalytics({ customerId }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!customerId) return;
    let active = true;
    api.getCustomerAnalytics(customerId)
      .then((result) => { if (active) { setData(result); setError(""); } })
      .catch(() => { if (active) setError("Не удалось загрузить аналитику заказчика"); });
    return () => { active = false; };
  }, [customerId]);

  if (!customerId) return null;
  return (
    <div className="customer-analytics">
      <h4>Аналитика заказчика</h4>
      {error && <p className="customer-analytics__error">{error}</p>}
      {!data && !error && <p className="customer-analytics__muted">Загрузка…</p>}
      {data && (
        <>
          <div className="customer-analytics__metrics">
            <div><strong>{data.summary.tenders_count}</strong><span>Закупок</span></div>
            <div><strong>{data.summary.average_reduction_percent == null ? "—" : data.summary.average_reduction_percent.toFixed(1) + "%"}</strong><span>Среднее снижение</span></div>
            <div><strong>{data.summary.failed_count}</strong><span>Несостоявшихся</span></div>
          </div>
          <div className="customer-analytics__totals">
            {data.summary.nmck_by_currency.map((item) => (
              <span key={item.currency}>Объём НМЦК: {Number(item.total).toLocaleString("ru-RU")} {item.currency}</span>
            ))}
          </div>
          <div className="customer-analytics__winners">
            <strong>Основные победители</strong>
            {data.top_winners.length ? data.top_winners.slice(0, 5).map((winner) => (
              <div key={winner.id + "-" + winner.currency}>
                <span>{winner.name} · ИНН {winner.inn}</span>
                <span>{winner.wins} побед · {Number(winner.won_sum).toLocaleString("ru-RU")} {winner.currency}</span>
              </div>
            )) : <p className="customer-analytics__muted">Нет подтверждённых сведений о победителях</p>}
          </div>
        </>
      )}
    </div>
  );
}
