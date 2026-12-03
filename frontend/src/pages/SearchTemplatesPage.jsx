import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client.js";
import { MOCK_SEARCH_TEMPLATES } from "../api/mockData.js";

const STATUSES = [
  { value: "", label: "Любой статус" },
  { value: "published", label: "Подача заявок" },
  { value: "commission_work", label: "Работа комиссии" },
  { value: "completed", label: "Завершена" },
  { value: "cancelled", label: "Отменена" },
  { value: "failed", label: "Несостоявшаяся" },
];

// Значения — реальные строки TenderStatus/ProcedureType enum на бэкенде
// (app/models/enums.py), поэтому передаются как есть, без перевода значения.
const PROCEDURE_TYPES = [
  { value: "", label: "Любой способ" },
  { value: "электронный аукцион", label: "Электронный аукцион" },
  { value: "открытый конкурс", label: "Открытый конкурс" },
  { value: "запрос котировок", label: "Запрос котировок" },
  { value: "запрос предложений", label: "Запрос предложений" },
  { value: "единственный поставщик", label: "Единственный поставщик" },
  { value: "иное", label: "Иное" },
];

const EMPTY_FORM = {
  q: "",
  law: "",
  region: "",
  status: "",
  min_nmck: "",
  max_nmck: "",
  okpd2: "",
  procedure_type: "",
  customer: "",
  active_only: false,
  include_terms: "",
  exclude_terms: "",
  match_mode: "any",
};

// Реальный баг (2026-12-03, правки пользователя "больше полей для фильтра в
// шаблоне"): раньше форма сохраняла ключевую фразу под filters.phrase, а
// app/services/search_monitoring.py::apply_search_template_filters читает
// filters["q"] — в точности тот же набор ключей, что принимает GET
// /api/tenders. Из-за расхождения имени ключа фраза НИ РАЗУ не применялась
// как фильтр — ни в фоновом мониторинге, ни в "прогнать ключ". Теперь форма
// использует "q", как и основной поиск, плюс добавлены поля, которые бэкенд
// уже умел принимать, но форма их не показывала (статус, НМЦК от/до,
// "только активные"), и новые — ОКПД2 (префикс группы), способ определения
// поставщика и заказчик (ИНН или часть названия) — следующий этап той же
// доработки, после того как выяснилось, что для них вообще не было фильтров
// ни в GET /api/tenders, ни в apply_search_template_filters.
function buildFilters(form) {
  const filters = {};
  const includeTerms = form.include_terms.split("\n").map((x) => x.trim()).filter(Boolean);
  const excludeTerms = form.exclude_terms.split("\n").map((x) => x.trim()).filter(Boolean);
  if (form.q.trim()) filters.q = form.q.trim();
  if (includeTerms.length) filters.include_terms = includeTerms;
  if (excludeTerms.length) filters.exclude_terms = excludeTerms;
  if (form.match_mode) filters.match_mode = form.match_mode;
  if (form.law) filters.law = form.law;
  if (form.region.trim()) filters.region = form.region.trim();
  if (form.status) filters.status = form.status;
  if (form.min_nmck !== "") filters.min_nmck = Number(form.min_nmck);
  if (form.max_nmck !== "") filters.max_nmck = Number(form.max_nmck);
  if (form.okpd2.trim()) filters.okpd2 = form.okpd2.trim();
  if (form.procedure_type) filters.procedure_type = form.procedure_type;
  if (form.customer.trim()) filters.customer = form.customer.trim();
  if (form.active_only) filters.active_only = true;
  return filters;
}

function describeFilters(filters) {
  if (!filters) return "";
  const parts = [];
  parts.push(filters.law || "Любой закон");
  if (filters.region) parts.push(filters.region);
  if (filters.status) parts.push(STATUSES.find((s) => s.value === filters.status)?.label || filters.status);
  if (filters.min_nmck != null) parts.push(`от ${filters.min_nmck.toLocaleString("ru-RU")} ₽`);
  if (filters.max_nmck != null) parts.push(`до ${filters.max_nmck.toLocaleString("ru-RU")} ₽`);
  if (filters.okpd2) parts.push(`ОКПД2 ${filters.okpd2}*`);
  if (filters.procedure_type) {
    parts.push(PROCEDURE_TYPES.find((p) => p.value === filters.procedure_type)?.label || filters.procedure_type);
  }
  if (filters.customer) parts.push(`заказчик: ${filters.customer}`);
  if (filters.active_only) parts.push("только активные");
  return parts.join(" · ");
}

export default function SearchTemplatesPage() {
  const [templates, setTemplates] = useState([]);
  const [usingMock, setUsingMock] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState(null);
  const [editingId, setEditingId] = useState(null);

  const load = () => {
    api
      .listSearchTemplates()
      .then((res) => {
        setTemplates(res);
        setUsingMock(false);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) throw err; // уйдём на /login через AuthContext
        setTemplates(MOCK_SEARCH_TEMPLATES);
        setUsingMock(true);
      });
  };

  useEffect(load, []);

  const set = (key) => (e) => {
    const value = e.target.type === "checkbox" ? e.target.checked : e.target.value;
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    const firstTerm = form.q.trim() || form.include_terms.split("\n").map((x) => x.trim()).find(Boolean);
    if (!firstTerm) return;

    const filters = buildFilters(form);
    const payload = { name: firstTerm, filters };

    if (usingMock) {
      setTemplates((prev) => [
        {
          id: String(Date.now()),
          name: payload.name,
          filters: payload.filters,
          is_monitoring_active: true,
          last_run_at: null,
          last_found_count: 0,
          created_at: new Date().toISOString(),
        },
        ...prev,
      ]);
    } else {
      try {
        if (editingId) {
          await api.updateSearchTemplate(editingId, payload);
        } else {
          await api.createSearchTemplate(payload);
        }
        setEditingId(null);
        load();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Не удалось сохранить шаблон");
        return;
      }
    }
    setForm(EMPTY_FORM);
    setEditingId(null);
  };

  const handleEdit = (template) => {
    const filters = template.filters || {};
    setEditingId(template.id);
    setForm({
      ...EMPTY_FORM,
      q: filters.q || filters.phrase || "",
      include_terms: (filters.include_terms || filters.keywords || []).join("\n"),
      exclude_terms: (filters.exclude_terms || filters.excluded_terms || []).join("\n"),
      match_mode: filters.match_mode || "any",
      law: filters.law || "",
      region: filters.region || "",
      status: filters.status || "",
      min_nmck: filters.min_nmck ?? "",
      max_nmck: filters.max_nmck ?? "",
      okpd2: filters.okpd2 || "",
      procedure_type: filters.procedure_type || "",
      customer: filters.customer || "",
      active_only: Boolean(filters.active_only),
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleDelete = async (id) => {
    if (usingMock) {
      setTemplates((prev) => prev.filter((t) => t.id !== id));
    } else {
      await api.deleteSearchTemplate(id);
      load();
    }
  };

  return (
    <div className="page">
      <div className="page__header">
        <h1>Сохранённые ключи</h1>
        {usingMock && (
          <span className="page__hint">Бэкенд недоступен — показаны тестовые данные</span>
        )}
      </div>
      <p className="page__description">
        Мониторинг по условиям поиска: новые тендеры, подходящие под все заданные ниже
        условия, появляются в уведомлениях автоматически (планировщик проверяет шаблоны
        каждые 15 минут). Чем больше полей заполнено — тем точнее совпадения.
      </p>

      <form className="saved-key-form saved-key-form--grid" onSubmit={handleSubmit}>
        <input
          type="text"
          placeholder="Основная фраза (совместимость со старыми ключами)"
          value={form.q}
          onChange={set("q")}
        />
        <textarea
          placeholder={"Ключевые слова и фразы — по одному на строку\nнапример: насос\nнасосное оборудование\nмодель ABC-100"}
          value={form.include_terms}
          onChange={set("include_terms")}
          rows={3}
        />
        <textarea
          placeholder={"Исключающие слова — по одному на строку\nнапример: аренда\nб/у"}
          value={form.exclude_terms}
          onChange={set("exclude_terms")}
          rows={2}
        />
        <select value={form.match_mode} onChange={set("match_mode")}>
          <option value="any">Совпадает любое ключевое слово</option>
          <option value="all">Совпадают все ключевые слова</option>
          <option value="phrase">Точная фраза</option>
        </select>
        <select value={form.law} onChange={set("law")}>
          <option value="">Любой закон</option>
          <option value="44-ФЗ">44-ФЗ</option>
          <option value="223-ФЗ">223-ФЗ</option>
        </select>
        <input type="text" placeholder="Регион (необязательно)" value={form.region} onChange={set("region")} />
        <select value={form.status} onChange={set("status")}>
          {STATUSES.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
        <input type="number" placeholder="НМЦК от" value={form.min_nmck} onChange={set("min_nmck")} />
        <input type="number" placeholder="НМЦК до" value={form.max_nmck} onChange={set("max_nmck")} />
        <input
          type="text"
          placeholder="Код ОКПД2, например 26.20 (необязательно)"
          value={form.okpd2}
          onChange={set("okpd2")}
        />
        <select value={form.procedure_type} onChange={set("procedure_type")}>
          {PROCEDURE_TYPES.map((p) => (
            <option key={p.value} value={p.value}>
              {p.label}
            </option>
          ))}
        </select>
        <input
          type="text"
          placeholder="Заказчик — ИНН или часть названия"
          value={form.customer}
          onChange={set("customer")}
        />
        <label className="saved-key-form__checkbox">
          <input type="checkbox" checked={form.active_only} onChange={set("active_only")} />
          Только активные
        </label>
        <button type="submit">{editingId ? "Сохранить изменения" : "Добавить ключ"}</button>
        {editingId && <button type="button" onClick={() => { setEditingId(null); setForm(EMPTY_FORM); }}>Отменить редактирование</button>}
      </form>

      {error && <div className="page__hint">{error}</div>}

      <div className="saved-keys-list">
        {templates.map((t) => (
          <div key={t.id} className="saved-key-card">
            <div>
              <div className="saved-key-card__phrase">{t.name}</div>
              <div className="saved-key-card__meta">
                {describeFilters(t.filters)}
                {" · "}
                {t.is_monitoring_active ? "мониторинг активен" : "приостановлен"}
              </div>
            </div>
            <div className="saved-key-card__actions">
              {!usingMock && (
                <button type="button" onClick={() => handleEdit(t)}>Изменить</button>
              )}
              {!usingMock && (
                <button
                  type="button"
                  onClick={async () => {
                    await api.updateSearchTemplate(t.id, { is_monitoring_active: !t.is_monitoring_active });
                    load();
                  }}
                >
                  {t.is_monitoring_active ? "Приостановить" : "Возобновить"}
                </button>
              )}
              <button className="saved-key-card__delete" onClick={() => handleDelete(t.id)} type="button">
                Удалить
              </button>
            </div>
          </div>
        ))}
        {!templates.length && <div className="empty-state">Пока нет сохранённых ключей.</div>}
      </div>
    </div>
  );
}
