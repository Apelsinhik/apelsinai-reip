import { ActionButton, EmptyNotice } from "./component-ui";
import { useCallback, useState, type FormEvent } from "react";
import { DataView, ErrorNotice, Panel, useApi } from "./data-ui";
import { PropertyFilter } from "./property-ui";
import {
  number,
  offerPrice,
  propertyLabels,
  request,
  type PropertyType,
} from "./research";

type Mode = "search" | "similar" | "analogs";
type Index = {
  status: "missing" | "stale" | "ready";
  records: number;
  limit: number;
  regions: string[];
  categories: string[];
};
type Result = {
  eligible: number;
  stale_excluded: number;
  search_ms: number;
  items: {
    source_row: number;
    price: number | null;
    area: number | null;
    rooms: number | null;
    category: string | null;
    property_type: PropertyType;
    currency: string | null;
    region: string | null;
    score: number;
    description: string;
  }[];
};

const modes: Record<Mode, string> = {
  search: "По запросу",
  similar: "Похожие описания",
  analogs: "Потенциальные аналоги",
};
const fields = [
  ["min_price", "Цена от, ₽"],
  ["max_price", "Цена до, ₽"],
  ["min_area", "Площадь от, м²"],
  ["max_area", "Площадь до, м²"],
  ["rooms", "Количество комнат"],
] as const;
const plannedIndex = {
  missing: "Индекс ещё не построен",
  stale: "Индекс нужно обновить",
  ready: "Индекс готов",
};
const scoreNumber = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 3,
  maximumFractionDigits: 4,
});
const modelState: Record<string, string> = {
  configured: "Локальные артефакты найдены",
  missing_artifacts: "Локальные артефакты не найдены",
  missing_dependencies: "CPU runtime не установлен",
};
const model = (signal: AbortSignal) =>
  request<{ status: string }>("/semantic/model", { signal });

export default function SemanticSearch({ version }: { version: string }) {
  const initial = new URLSearchParams(window.location.search);
  const endpoint = "/datasets/" + encodeURIComponent(version) + "/semantic";
  const [mode, setMode] = useState<Mode>(
    initial.has("row") ? "similar" : "search",
  );
  const [anchor, setAnchor] = useState(initial.get("row") ?? "");
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<"index" | "search">();
  const [result, setResult] = useState<Result>();
  const [error, setError] = useState<unknown>();
  const load = useCallback(
    (signal: AbortSignal) => request<Index>(endpoint + "/index", { signal }),
    [endpoint],
  );
  const index = useApi(version, load);
  const health = useApi("embedding-model", model);

  async function build() {
    setError(undefined);
    setBusy("index");
    setResult(undefined);
    try {
      await request<Index>(endpoint + "/index", { method: "POST" }, 170_000);
      index.retry();
      health.retry();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(undefined);
    }
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setResult(undefined);
    setError(undefined);
    setBusy("search");
    const conditions = Object.fromEntries(
      Object.entries(filters)
        .filter(([, value]) => value !== "")
        .map(([key, value]) => [
          key,
          ["region", "property_type", "area_unit", "currency"].includes(key)
            ? value
            : Number(value),
        ]),
    );
    try {
      setResult(
        await request<Result>(
          endpoint + "/search",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              mode,
              filters: conditions,
              ...(mode === "search"
                ? { query: query.trim() }
                : { source_row: Number(anchor) }),
            }),
          },
          170_000,
        ),
      );
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(undefined);
    }
  }

  const update = (key: string, value: string) =>
    setFilters((previous) => ({ ...previous, [key]: value }));
  return (
    <div className="data-stack">
      <Panel title="Локальный семантический индекс">
        <DataView result={health}>
          {(info) => (
            <p className="panel-description">
              E5 CPU · {modelState[info.status]}
            </p>
          )}
        </DataView>
        <DataView result={index}>
          {(entry) => (
            <>
              <p role="status">
                {plannedIndex[entry.status]} · {entry.records} из {entry.limit}{" "}
                возможных записей
              </p>
              <ActionButton
                type="button"
                className="button button--secondary"
                disabled={Boolean(busy)}
                onClick={() => void build()}
              >
                {entry.status === "ready"
                  ? "Обновить индекс"
                  : "Построить индекс"}
              </ActionButton>
            </>
          )}
        </DataView>
        {busy === "index" && (
          <p className="notice" role="status">
            Индексируем описания на CPU…
          </p>
        )}
      </Panel>
      <Panel title="Поиск и сравнение">
        <DataView result={index}>
          {(entry) => (
            <form
              className="data-stack"
              onSubmit={(event) => void search(event)}
            >
              <label className="field">
                <span>Сценарий</span>
                <select
                  value={mode}
                  onChange={(event) => {
                    setMode(event.target.value as Mode);
                    setResult(undefined);
                  }}
                >
                  {Object.entries(modes).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              {mode === "search" ? (
                <label className="field">
                  <span>Поисковый запрос</span>
                  <textarea
                    maxLength={1000}
                    required
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                  />
                </label>
              ) : (
                <label className="field">
                  <span>Номер строки для сравнения</span>
                  <input
                    type="number"
                    min="1"
                    step="1"
                    required
                    value={anchor}
                    onChange={(event) => setAnchor(event.target.value)}
                  />
                </label>
              )}
              {mode === "analogs" && (
                <p className="panel-description">
                  При наличии полей учитываются тип, комнатность, регион и
                  площадь в пределах ±20% от исходной записи.
                </p>
              )}
              <fieldset className="ai-controls">
                <legend>Строгие фильтры</legend>
                {fields.map(([key, label]) => (
                  <label className="field" key={key}>
                    <span>
                      {key.includes("area") &&
                      filters.area_unit !== "m2" &&
                      filters.area_unit
                        ? label.replace(
                            "м²",
                            filters.area_unit === "ha" ? "га" : "сотки",
                          )
                        : label}
                    </span>
                    <input
                      type="number"
                      min="0"
                      step={key === "rooms" ? "1" : "any"}
                      value={filters[key] ?? ""}
                      onChange={(event) => update(key, event.target.value)}
                    />
                  </label>
                ))}
                <PropertyFilter
                  value={(filters.property_type ?? "") as PropertyType | ""}
                  onChange={(kind) =>
                    setFilters({
                      ...filters,
                      property_type: kind,
                      area_unit: kind === "land_parcel" ? "sotka" : "m2",
                      min_area: "",
                      max_area: "",
                    })
                  }
                />
                {filters.property_type === "land_parcel" && (
                  <label className="field">
                    <span>Единица площади</span>
                    <select
                      value={filters.area_unit}
                      onChange={(event) =>
                        setFilters({
                          ...filters,
                          area_unit: event.currentTarget.value,
                          min_area: "",
                          max_area: "",
                        })
                      }
                    >
                      <option value="sotka">Сотки</option>
                      <option value="m2">м²</option>
                      <option value="ha">Гектары</option>
                    </select>
                  </label>
                )}
                {entry.regions.length > 0 && (
                  <label className="field">
                    <span>Регион</span>
                    <select
                      value={filters.region ?? ""}
                      onChange={(event) => update("region", event.target.value)}
                    >
                      <option value="">Все регионы</option>
                      {entry.regions.map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </fieldset>
              <div>
                <ActionButton
                  className="button button--primary"
                  disabled={Boolean(busy) || entry.status !== "ready"}
                >
                  {mode === "search" ? "Найти" : "Найти похожие"}
                </ActionButton>
              </div>
            </form>
          )}
        </DataView>
        {busy === "search" && (
          <p className="notice" role="status">
            Ищем похожие записи…
          </p>
        )}
        {error !== undefined && <ErrorNotice error={error} />}
      </Panel>
      {result && (
        <Panel title="Результаты поиска">
          <p className="panel-description">
            Косинусное сходство ранжирует близость текстов от −1 до 1. Фильтры
            проверяются по полям набора. Оценка сходства не является
            вероятностью идентичности объекта.
          </p>
          <p role="status">
            Показано {result.items.length} из {result.eligible} ·{" "}
            {number.format(result.search_ms)} мс
          </p>
          {result.stale_excluded > 0 && (
            <p className="notice">
              Устаревших векторов исключено: {result.stale_excluded}.
            </p>
          )}
          {!result.items.length && (
            <EmptyNotice title="По заданным условиям записи не найдены." />
          )}
          <div className="data-stack">
            {result.items.map((item) => (
              <article className="ai-candidate" key={item.source_row}>
                <h3>Строка {item.source_row}</h3>
                <p>Сходство: {scoreNumber.format(item.score)}</p>
                <p>
                  {[
                    item.price === null
                      ? null
                      : offerPrice(item.price, item.currency),
                    item.area === null
                      ? null
                      : number.format(item.area) + " м²",
                    item.rooms === null ? null : "Комнат: " + item.rooms,
                    propertyLabels[item.property_type],
                    item.region,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                <p className="ai-description">{item.description}</p>
                <a
                  className="button button--secondary"
                  href={
                    "/research/listings?version=" +
                    encodeURIComponent(version) +
                    "&row=" +
                    item.source_row
                  }
                >
                  Открыть запись
                </a>
              </article>
            ))}
          </div>
        </Panel>
      )}
    </div>
  );
}
