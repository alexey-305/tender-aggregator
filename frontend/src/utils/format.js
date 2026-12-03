// Общие форматтеры для денег/дат — раньше formatMoney/formatDate были
// продублированы в AuctionBoard.jsx и WorkboardColumn.jsx; новые компоненты
// рабочего пространства (левая/средняя/правая колонки) используют эти же
// функции, вынесенные сюда, чтобы не плодить третью-четвёртую копию.

export function formatMoney(value, currency = "RUB") {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("ru-RU", { style: "currency", currency, maximumFractionDigits: 0 }).format(value);
}

export function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium" }).format(new Date(value));
}

export function formatDateTime(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

// Сколько дней осталось до дедлайна — используется и в карточке списка (как
// в Тендерплане), и в детальной панели. Отрицательное значение — срок уже
// прошёл (честно, не маскируется под "0 дней").
export function daysLeft(deadlineIso, hasTime = true) {
  if (!deadlineIso) return null;
  if (!hasTime) {
    const deadline = new Date(deadlineIso);
    const endDay = new Date(deadline.getFullYear(), deadline.getMonth(), deadline.getDate());
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    return Math.round((endDay.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
  }
  const diffMs = new Date(deadlineIso).getTime() - Date.now();
  return Math.ceil(diffMs / (1000 * 60 * 60 * 24));
}

export function daysLeftLabel(deadlineIso, hasTime = true) {
  const days = daysLeft(deadlineIso, hasTime);
  if (days === null) return null;
  if (days < 0) return "срок истёк";
  if (days === 0) return "сегодня последний день";
  return `осталось ${days} дн.`;
}
