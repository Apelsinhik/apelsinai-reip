import { analyticalColors, useVisualTheme } from "./analytic-theme";
import { ActionButton } from "./component-ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { Map as LocalMap, LngLatBounds, NavigationControl } from "maplibre-gl";
import type { FeatureCollection, Polygon } from "geojson";
import "maplibre-gl/dist/maplibre-gl.css";
import { mapStyle, type Basemap } from "./Basemap";
import { DataTable, DataView, ErrorNotice, Panel, useApi } from "./data-ui";
import { MathChart } from "./MathCharts";
import { request } from "./research";

export const segments = {
  apartment: "Квартиры",
  residential_house: "Жилые дома",
  land_parcel: "Земельные участки",
};
export const monitoringPath = "/monitoring";
const fmt = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const number = (value: number | null) =>
  value === null ? "—" : fmt.format(value);
const states: Record<string, string> = {
  first_observed: "Первое наблюдение",
  observed_again: "Повторное наблюдение",
  changed: "Изменилось",
  corrected: "Исправление источника",
  not_observed: "Отсутствует в полном снимке",
  explicitly_removed: "Снято по сведениям источника",
  status_unknown: "Статус неизвестен",
  reappeared: "Появилось снова",
  incompatible: "Несопоставимые значения",
};

type Segment = keyof typeof segments;
type Coverage = "complete" | "partial" | "unavailable";
type Snapshot = {
  dataset_version_id: string;
  series: string;
  dataset_class: string;
  observed_at: string | null;
  coverage: Coverage;
  name: string;
};
type Listing = {
  listing_id: string;
  external_id: string | null;
  property_type: Segment;
  status: string;
  dataset_version_id: string;
  source_row: number;
};
type Observation = {
  observation_id: string;
  observed_at: string | null;
  published_at: string | null;
  retrieved_at: string | null;
  imported_at: string;
  updated_at: string | null;
  fields: { price: number | null };
  dataset_version_id: string;
  source_row: number;
  currency: string;
  quality: string;
};
type Timeline = {
  status: string;
  duration_days: number | null;
  observations: Observation[];
  events: {
    id: string;
    type: string;
    observed_at: string;
    attribute: string | null;
    previous_value?: unknown;
    current_value?: unknown;
    absolute_change?: number;
    evidence?: string;
  }[];
  price_history: {
    property_type: Segment;
    currency: string;
    first: number;
    last: number;
    min: number;
    max: number;
    changes: number;
    relative_change: number | null;
    items: {
      observation_id: string;
      per_m2: number | null;
      per_sotka: number | null;
    }[];
  }[];
};
type Stats = {
  valid: number;
  median: number | null;
  mean: number | null;
  q1: number | null;
  q3: number | null;
};
type Period = {
  period: string;
  observations: number;
  listings: number;
  first_observed: number;
  observed_again: number;
  price_changed: number;
  complete: boolean;
  price: Stats;
  unit_price: Stats;
  distribution: {
    from_price: number;
    to_price: number | null;
    count: number;
  }[];
  index?: {
    value: number | null;
    matched_value: number | null;
    entry_count: number;
    exit_count: number;
  };
};
type Series = {
  items: Period[];
  unknown_date_rows: number;
  conflicting_observations: number;
  unit: string;
};
type CellGroup = {
  listings: number;
  median: number | null;
  members: { listing_id: string; source_row: number; version: string }[];
};
type Cell = {
  x: number;
  y: number;
  geometry: Polygon;
  base: CellGroup;
  current: CellGroup;
  listing_delta: number | null;
  median_delta: number | null;
};
type Spatial = { cells: Cell[]; compatible_coverage: boolean };
type Dataset = {
  dataset_version_id: string;
  status: string;
  name: string;
  dataset_class: string;
};

const readSnapshots = (signal: AbortSignal) =>
  request<{ items: Snapshot[] }>(monitoringPath + "/snapshots", { signal });
const readDatasets = (signal: AbortSignal) =>
  request<{ items: Dataset[] }>("/datasets", { signal });
const readMaps = (signal: AbortSignal) =>
  request<{ items: Basemap[] }>("/basemaps", { signal });
const submit = <T,>(path: string, body: unknown) =>
  request<T>(monitoringPath + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

function registry(version: string, row: number) {
  return "/research/listings?version=" + version + "&row=" + row;
}

function Charts({ data, currency }: { data: Series; currency: string }) {
  const labels = data.items.map((p) => p.period);
  return (
    <>
      <MathChart
        title="Количество объявлений по периодам"
        options={{
          legend: {},
          xAxis: { type: "category", data: labels },
          yAxis: { minInterval: 1 },
          series: [
            {
              name: "В расчёте",
              type: "bar",
              data: data.items.map((p) => p.listings),
            },
            {
              name: "Впервые наблюдались",
              type: "line",
              data: data.items.map((p) => p.first_observed),
            },
          ],
        }}
      />
      <MathChart
        title="Медианные цены предложения"
        options={{
          xAxis: { type: "category", data: labels },
          yAxis: { name: currency },
          series: [
            {
              name: "Медиана",
              type: "line",
              connectNulls: false,
              data: data.items.map((p) => p.price.median),
            },
          ],
        }}
      />
      {data.items.some((p) => p.index) && (
        <MathChart
          title="Описательный индекс цен предложения"
          options={{
            legend: {},
            xAxis: { type: "category", data: labels },
            yAxis: { name: "База = 100", scale: true },
            series: [
              {
                name: "Медианы периодов",
                type: "line",
                data: data.items.map((p) => p.index?.value ?? null),
              },
              {
                name: "Совпадающие ID",
                type: "line",
                data: data.items.map((p) => p.index?.matched_value ?? null),
              },
            ],
          }}
        />
      )}
      <DataTable
        title="Результаты расчёта по периодам"
        columns={[
          "Период",
          "Наблюдения",
          "Объявления",
          "Повторные",
          "Изменилась цена",
          "Валидных цен",
          "Средняя",
          "Медиана",
          "Q1–Q3",
          data.unit === "per_sotka" ? "Медиана за сотку" : "Медиана за м²",
          "Индекс",
          "Охват",
        ]}
      >
        {data.items.map((row) => (
          <tr key={row.period}>
            <th scope="row">{row.period}</th>
            <td className="numeric">{row.observations}</td>
            <td className="numeric">{row.listings}</td>
            <td className="numeric">{row.observed_again}</td>
            <td className="numeric">{row.price_changed}</td>
            <td className="numeric">{row.price.valid}</td>
            <td className="numeric">{number(row.price.mean)}</td>
            <td className="numeric">{number(row.price.median)}</td>
            <td className="numeric">
              {number(row.price.q1)} – {number(row.price.q3)}
            </td>
            <td className="numeric">{number(row.unit_price.median)}</td>
            <td className="numeric">{number(row.index?.value ?? null)}</td>
            <td>
              {row.complete ? "Полный по паспорту" : "Неполный или неизвестен"}
            </td>
          </tr>
        ))}
      </DataTable>
      {data.items.some((p) => p.index) && (
        <DataTable
          title="Состав сопоставляемой выборки"
          columns={[
            "Период",
            "Новые относительно базы",
            "Выбыли",
            "Индекс совпадающих ID",
          ]}
        >
          {data.items.map((p) => (
            <tr key={p.period}>
              <td>{p.period}</td>
              <td>{p.index?.entry_count}</td>
              <td>{p.index?.exit_count}</td>
              <td>{number(p.index?.matched_value ?? null)}</td>
            </tr>
          ))}
        </DataTable>
      )}
      <details className="expand">
        <summary>Распределение цен</summary>
        <DataTable
          title="Распределение цен предложения"
          columns={["Период", "От", "До", "Число"]}
        >
          {data.items.flatMap((p) =>
            p.distribution.map((b) => (
              <tr key={p.period + b.from_price}>
                <td>{p.period}</td>
                <td>{fmt.format(b.from_price)}</td>
                <td>{number(b.to_price)}</td>
                <td>{b.count}</td>
              </tr>
            )),
          )}
        </DataTable>
      </details>
      <p>
        Строк без известной даты: {data.unknown_date_rows}. Противоречий в одну
        дату: {data.conflicting_observations}. Индекс отражает медианы
        наблюдаемых цен предложения и зависит от состава выборки.
      </p>
    </>
  );
}

function spatialScale(cells: Cell[]) {
  const medians = cells
    .flatMap((cell) => [cell.base.median, cell.current.median])
    .filter((number): number is number => number !== null);
  const extent = medians.length
    ? ([Math.min(...medians), Math.max(...medians)] as const)
    : null;
  const absoluteChange = Math.max(
    0,
    ...cells.map((cell) => Math.abs(cell.median_delta ?? 0)),
  );
  return { extent, absoluteChange };
}

function CellMap({
  cells,
  mode,
  picked,
  onCell,
  basemap,
}: {
  cells: Cell[];
  mode: "base" | "current" | "change";
  picked: number;
  onCell: (value: number) => void;
  basemap?: Basemap;
}) {
  const root = useRef<HTMLDivElement>(null);
  const mapRef = useRef<LocalMap | null>(null);
  const active = useRef(picked);
  active.current = picked;
  const theme = useVisualTheme();
  useEffect(() => {
    const map = mapRef.current;
    if (map?.getLayer("temporal-active"))
      map.setFilter("temporal-active", ["==", ["get", "index"], picked]);
  }, [picked]);
  useEffect(() => {
    const container = root.current;
    if (!container || !cells.length) return;
    const map = new LocalMap({
      container,
      style: mapStyle(basemap),
      attributionControl: { compact: true },
    });
    mapRef.current = map;
    const colors = analyticalColors();
    const scale = spatialScale(cells);
    const bounds = new LngLatBounds();
    const features: FeatureCollection<Polygon> = {
      type: "FeatureCollection",
      features: cells.map((cell, index) => {
        for (const [lng, lat] of cell.geometry.coordinates[0] ?? []) {
          if (lng !== undefined && lat !== undefined) bounds.extend([lng, lat]);
        }
        const value = mode === "change" ? cell.median_delta : cell[mode].median;
        let color = colors.noData;
        if (value !== null && mode === "change") {
          const half = scale.absoluteChange / 2;
          const index =
            value === 0
              ? 2
              : value < 0
                ? value < -half
                  ? 0
                  : 1
                : value <= half
                  ? 3
                  : 4;
          color = colors.diverging[index]!;
        } else if (value !== null && scale.extent) {
          const [low, high] = scale.extent;
          const index =
            high === low
              ? 2
              : Math.min(4, Math.floor((5 * (value - low)) / (high - low)));
          color = colors.sequential[index]!;
        }
        return {
          type: "Feature",
          geometry: cell.geometry,
          properties: {
            index,
            color,
            unknown: value === null,
          },
        };
      }),
    };
    map.addControl(new NavigationControl());
    map.on("load", () => {
      map.addSource("temporal-cells", { type: "geojson", data: features });
      map.addLayer({
        id: "temporal-cells",
        source: "temporal-cells",
        type: "fill",
        paint: {
          "fill-color": ["get", "color"],
          "fill-opacity": 0.65,
          "fill-outline-color": colors.outline,
        },
      });
      map.addLayer({
        id: "temporal-active",
        source: "temporal-cells",
        type: "line",
        filter: ["==", ["get", "index"], active.current],
        paint: { "line-width": 4, "line-color": colors.selected },
      });
      map.fitBounds(bounds, { padding: 35, maxZoom: 14, duration: 0 });
      map.on("click", "temporal-cells", (event) => {
        const selected = event.features?.[0]?.properties.index;
        if (typeof selected === "number") onCell(selected);
      });
      map.once("idle", () => {
        container.dataset.mapReady = "true";
      });
    });
    return () => {
      delete container.dataset.mapReady;
      mapRef.current = null;
      map.remove();
    };
  }, [cells, mode, onCell, basemap, theme]);
  return (
    <div
      ref={root}
      className="chart studio-plot"
      aria-label="Карта динамики пространственных ячеек"
    />
  );
}

function SpatialMap({ data, currency }: { data: Spatial; currency: string }) {
  const maps = useApi("maps", readMaps);
  const [mode, setMode] = useState<"base" | "current" | "change">("change");
  const [picked, setPicked] = useState(0);
  const cell = data.cells[picked];
  const scale = spatialScale(data.cells);
  return (
    <Panel title="Пространственная динамика">
      {cell ? (
        <>
          <label>
            Слой карты{" "}
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as typeof mode)}
            >
              <option value="base">Базовый период</option>
              <option value="current">Текущий период</option>
              <option value="change">Изменение медианы</option>
            </select>
          </label>
          <CellMap
            cells={data.cells}
            mode={mode}
            picked={picked}
            onCell={setPicked}
            basemap={
              maps.state.phase === "ready"
                ? maps.state.data.items[0]
                : undefined
            }
          />
          <ul className="gis-legend" aria-label="Шкала сравнения периодов">
            {mode === "change" ? (
              <>
                <li>
                  <span
                    className="legend-swatch"
                    style={{ background: "var(--viz-diverge-1)" }}
                  />
                  Снижение до −{fmt.format(scale.absoluteChange)} {currency}
                </li>
                <li>
                  <span
                    className="legend-swatch"
                    style={{ background: "var(--viz-diverge-3)" }}
                  />
                  Ноль · без изменения
                </li>
                <li>
                  <span
                    className="legend-swatch"
                    style={{ background: "var(--viz-diverge-5)" }}
                  />
                  Рост до +{fmt.format(scale.absoluteChange)} {currency}
                </li>
              </>
            ) : (
              scale.extent && (
                <li>
                  <span
                    className="legend-swatch"
                    style={{ background: "var(--viz-sequence-3)" }}
                  />
                  Общая шкала двух периодов · {fmt.format(scale.extent[0])}–
                  {fmt.format(scale.extent[1])} {currency}
                </li>
              )
            )}
            <li>
              <span
                className="legend-scarce"
                style={{ background: "var(--viz-no-data)" }}
              />
              Нет сопоставимого значения или малая выборка
            </li>
          </ul>
          <label>
            Ячейка{" "}
            <select
              value={picked}
              onChange={(e) => setPicked(Number(e.target.value))}
            >
              {data.cells.map((item, i) => (
                <option key={item.x + ":" + item.y} value={i}>
                  {item.x} / {item.y}
                </option>
              ))}
            </select>
          </label>
          <p>
            Объявления: {cell.base.listings} → {cell.current.listings}. Медиана:{" "}
            {number(cell.base.median)} → {number(cell.current.median)}.
            Изменение: {number(cell.median_delta)}.
          </p>
          <p>
            {data.compatible_coverage
              ? "Медиана публикуется от пяти цен в ячейке."
              : "Охват периодов несопоставим."}
          </p>
          <details className="expand">
            <summary>Таблица ячеек и охвата</summary>
            <DataTable
              title="Ячейки пространственной динамики"
              columns={[
                "Ячейка",
                "База · объявления",
                "Текущий период · объявления",
                "Медиана базы, " + currency,
                "Текущая медиана, " + currency,
                "Изменение, " + currency,
              ]}
            >
              {data.cells.map((item) => (
                <tr key={item.x + ":" + item.y}>
                  <th scope="row">
                    {item.x} / {item.y}
                  </th>
                  <td>{item.base.listings}</td>
                  <td>{item.current.listings}</td>
                  <td>{number(item.base.median)}</td>
                  <td>{number(item.current.median)}</td>
                  <td>{number(item.median_delta)}</td>
                </tr>
              ))}
            </DataTable>
          </details>
          {(["base", "current"] as const).map((label) => (
            <details className="expand" key={label}>
              <summary>
                Состав ячейки · {label === "base" ? "база" : "текущий период"}
              </summary>
              <ul>
                {cell[label].members.map((item) => (
                  <li key={item.listing_id}>
                    <a href={registry(item.version, item.source_row)}>
                      Строка {item.source_row} в реестре
                    </a>
                    {" · "}
                    <a href={"/research/gis?version=" + item.version}>
                      GIS Studio
                    </a>
                  </li>
                ))}
              </ul>
            </details>
          ))}
        </>
      ) : (
        <p>В выбранных периодах нет записей с подходящими координатами.</p>
      )}
    </Panel>
  );
}

function History({
  scope,
  initial,
}: {
  scope: Snapshot;
  initial: string | null;
}) {
  const path = "/series/" + scope.series + "/listings";
  const qs = "?dataset_class=" + scope.dataset_class;
  const load = useCallback(
    (signal: AbortSignal) =>
      request<{ items: Listing[] }>(monitoringPath + path + qs, { signal }),
    [path, qs],
  );
  const listings = useApi(path + qs, load);
  const [selected, setSelected] = useState(initial ?? "");
  return (
    <Panel title="История наблюдений">
      <DataView result={listings}>
        {({ items }) => (
          <>
            <label>
              Объявление{" "}
              <select
                value={selected}
                onChange={(e) => setSelected(e.target.value)}
              >
                <option value="">Выберите объявление</option>
                {items.map((item) => (
                  <option key={item.listing_id} value={item.listing_id}>
                    {item.external_id ?? "Исходная строка " + item.source_row} ·{" "}
                    {states[item.status]}
                  </option>
                ))}
              </select>
            </label>
            {selected && <ListingTimeline path={path + "/" + selected + qs} />}
          </>
        )}
      </DataView>
    </Panel>
  );
}

function ListingTimeline({ path }: { path: string }) {
  const load = useCallback(
    (signal: AbortSignal) =>
      request<Timeline>(monitoringPath + path, { signal }),
    [path],
  );
  const history = useApi(path, load);
  return (
    <DataView result={history}>
      {(data) => (
        <>
          <p>
            {states[data.status]} · период наблюдения, дней:{" "}
            {number(data.duration_days)}
          </p>
          {data.price_history.map((group) => (
            <p key={group.property_type + group.currency}>
              {segments[group.property_type]} · {group.currency} · первая{" "}
              {fmt.format(group.first)} · последняя {fmt.format(group.last)}·
              мин. {fmt.format(group.min)} · макс. {fmt.format(group.max)} ·
              изменений {group.changes}· разница{" "}
              {number(
                group.relative_change === null
                  ? null
                  : 100 * group.relative_change,
              )}{" "}
              %
            </p>
          ))}
          <DataTable
            title="Наблюдения объявления"
            columns={[
              "Наблюдалось",
              "Опубликовано",
              "Получено",
              "Импорт",
              "Обновлено",
              "Цена",
              "За м²",
              "За сотку",
              "Качество",
              "Реестр",
            ]}
          >
            {data.observations.map((row) => {
              const detail = data.price_history
                .flatMap((g) => g.items)
                .find((item) => item.observation_id === row.observation_id);
              return (
                <tr key={row.observation_id}>
                  <td>{row.observed_at?.slice(0, 10) ?? "Неизвестно"}</td>
                  <td>{row.published_at ?? "Неизвестно"}</td>
                  <td>{row.retrieved_at?.slice(0, 10) ?? "Неизвестно"}</td>
                  <td>{row.imported_at.slice(0, 10)}</td>
                  <td>{row.updated_at?.slice(0, 10) ?? "Неизвестно"}</td>
                  <td>
                    {number(row.fields.price)} {row.currency}
                  </td>
                  <td>{number(detail?.per_m2 ?? null)}</td>
                  <td>{number(detail?.per_sotka ?? null)}</td>
                  <td>{row.quality}</td>
                  <td>
                    <a href={registry(row.dataset_version_id, row.source_row)}>
                      Открыть строку
                    </a>
                  </td>
                </tr>
              );
            })}
          </DataTable>
          <DataTable
            title="Изменения объявления"
            columns={[
              "Дата",
              "Событие",
              "Атрибут",
              "Было",
              "Стало",
              "Δ",
              "Доказательство",
            ]}
          >
            {data.events.map((event) => (
              <tr key={event.id}>
                <td>{event.observed_at.slice(0, 10)}</td>
                <td>{states[event.type]}</td>
                <td>{event.attribute ?? "—"}</td>
                <td>{JSON.stringify(event.previous_value) ?? "—"}</td>
                <td>{JSON.stringify(event.current_value) ?? "—"}</td>
                <td>{number(event.absolute_change ?? null)}</td>
                <td>{event.evidence ?? "—"}</td>
              </tr>
            ))}
          </DataTable>
        </>
      )}
    </DataView>
  );
}

function RegisterForm({ onSave }: { onSave: () => void }) {
  const choice = useApi("all", readDatasets);
  const [message, setMessage] = useState<string>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  return (
    <details className="expand">
      <summary>Зарегистрировать снимок</summary>
      <DataView result={choice}>
        {({ items }) => (
          <form
            className="studio-grid"
            onSubmit={async (event) => {
              event.preventDefault();
              const fields = new FormData(event.currentTarget);
              const value = (key: string) => String(fields.get(key) ?? "");
              const when = (key: string) =>
                value(key) ? value(key) + "T00:00:00Z" : null;
              setError(undefined);
              setMessage(undefined);
              setBusy(true);
              try {
                await submit("/snapshots", {
                  series: value("series"),
                  dataset_version_id: value("version"),
                  observed_at: when("observed"),
                  retrieved_at: when("retrieved"),
                  coverage: value("coverage"),
                  scope: {
                    coverage_key: value("scope"),
                    operation: value("operation"),
                    region: value("region") || null,
                    locality: value("locality") || null,
                  },
                });
                setMessage("Снимок зарегистрирован.");
                onSave();
              } catch (error) {
                setError(error);
              } finally {
                setBusy(false);
              }
            }}
          >
            <label>
              Версия набора{" "}
              <select name="version" required>
                <option value="">Выберите версию</option>
                {items
                  .filter(
                    (item) =>
                      item.status === "committed" &&
                      item.dataset_class !== "historical",
                  )
                  .map((item) => (
                    <option
                      key={item.dataset_version_id}
                      value={item.dataset_version_id}
                    >
                      {item.name}
                    </option>
                  ))}
              </select>
            </label>
            <label>
              Код серии{" "}
              <input
                name="series"
                required
                pattern="[a-z0-9][a-z0-9\-]{1,59}"
              />
            </label>
            <label>
              Ключ территории и фильтров{" "}
              <input name="scope" required maxLength={160} />
            </label>
            <label>
              Дата наблюдения <input name="observed" type="date" />
            </label>
            <label>
              Дата получения <input name="retrieved" type="date" />
            </label>
            <label>
              Операция <input name="operation" defaultValue="sale" required />
            </label>
            <label>
              Регион <input name="region" />
            </label>
            <label>
              Населённый пункт <input name="locality" />
            </label>
            <label>
              Охват{" "}
              <select name="coverage" defaultValue="partial">
                <option value="partial">Неполный</option>
                <option value="complete">Полный в указанных границах</option>
                <option value="unavailable">Источник недоступен</option>
              </select>
            </label>
            <ActionButton className="button" disabled={busy}>
              Сохранить снимок
            </ActionButton>
            {message && <p role="status">{message}</p>}
            {error != null && <ErrorNotice error={error} />}
          </form>
        )}
      </DataView>
    </details>
  );
}

function Dynamics({
  scope,
  entries,
}: {
  scope: Snapshot;
  entries: Snapshot[];
}) {
  const [result, setResult] = useState<Series>();
  const [map, setMap] = useState<Spatial>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const dates = entries
    .flatMap((item) =>
      item.observed_at ? [item.observed_at.slice(0, 10)] : [],
    )
    .sort();
  const params = new URLSearchParams(location.search);
  const initialFrom =
    params.get("from") ?? (dates[0] ? dates[0].slice(0, 7) + "-01" : "");
  const initialThrough = params.get("to") ?? dates.at(-1) ?? "";
  const [currency, setCurrency] = useState("RUB");
  return (
    <Panel title="Динамика рынка">
      <form
        className="studio-grid"
        onSubmit={async (event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          const get = (key: string) => String(values.get(key) ?? "");
          const num = (key: string) => (get(key) ? Number(get(key)) : null);
          const body = {
            series: scope.series,
            dataset_class: scope.dataset_class,
            property_type: get("segment"),
            currency: get("currency").toUpperCase(),
            operation: get("operation"),
            from_date: get("from"),
            to_date: get("to"),
            unit: get("unit"),
            base_period: get("base") || null,
            region: get("region") || null,
            locality: get("locality") || null,
            bbox: get("bbox") || null,
            min_price: num("min_price"),
            max_price: num("max_price"),
            min_area: num("min_area"),
            max_area: num("max_area"),
            quality: get("quality"),
          };
          setBusy(true);
          setError(undefined);
          setResult(undefined);
          setMap(undefined);
          try {
            const result = await submit<Series>("/time-series", body);
            setResult(result);
            setCurrency(body.currency);
            if (body.base_period && get("comparison"))
              setMap(
                await submit<Spatial>("/spatial-comparison", {
                  ...body,
                  comparison_period: get("comparison"),
                  cell_m: num("cell"),
                }),
              );
          } catch (failure) {
            setError(failure);
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          Сегмент{" "}
          <select name="segment">
            {Object.entries(segments).map(([key, val]) => (
              <option key={key} value={key}>
                {val}
              </option>
            ))}
          </select>
        </label>
        <label>
          Начало{" "}
          <input type="date" name="from" defaultValue={initialFrom} required />
        </label>
        <label>
          Окончание{" "}
          <input type="date" name="to" defaultValue={initialThrough} required />
        </label>
        <label>
          Интервал{" "}
          <select name="unit" defaultValue="month">
            <option value="day">День</option>
            <option value="week">Неделя</option>
            <option value="month">Месяц</option>
            <option value="quarter">Квартал</option>
          </select>
        </label>
        <label>
          Валюта{" "}
          <input
            name="currency"
            minLength={3}
            maxLength={3}
            defaultValue="RUB"
            required
          />
        </label>
        <label>
          Операция <input name="operation" defaultValue="sale" required />
        </label>
        <label>
          Регион <input name="region" />
        </label>
        <label>
          Населённый пункт <input name="locality" />
        </label>
        <label>
          Мин. цена <input name="min_price" type="number" min="0" />
        </label>
        <label>
          Макс. цена <input name="max_price" type="number" min="0" />
        </label>
        <label>
          Мин. площадь <input name="min_area" type="number" min="1" />
        </label>
        <label>
          Макс. площадь <input name="max_area" type="number" min="1" />
        </label>
        <label>
          Качество{" "}
          <select name="quality">
            <option value="all">Все допущенные</option>
            <option value="clean">Без предупреждений</option>
            <option value="warning">С предупреждениями</option>
          </select>
        </label>
        <label>
          Границы GIS (запад, юг, восток, север) <input name="bbox" />
        </label>
        <label>
          Начало базового интервала <input name="base" type="date" />
        </label>
        <label>
          Начало второго интервала для карты{" "}
          <input name="comparison" type="date" />
        </label>
        <label>
          Размер ячейки, м{" "}
          <input
            name="cell"
            type="number"
            defaultValue={1000}
            min={100}
            max={100000}
            required
          />
        </label>
        <ActionButton className="button" disabled={busy}>
          Рассчитать динамику
        </ActionButton>
      </form>
      {busy && <p role="status">Рассчитываем…</p>}
      {error != null && <ErrorNotice error={error} />}
      {result && <Charts data={result} currency={currency} />}
      {map && <SpatialMap data={map} currency={currency} />}
    </Panel>
  );
}

export default function MarketMonitoring() {
  const params = new URLSearchParams(location.search);
  const snapshots = useApi("monitoring", readSnapshots);
  const [key, setKey] = useState(
    params.get("series")
      ? (params.get("class") ?? "synthetic") + "/" + params.get("series")
      : "",
  );
  const [view, setView] = useState(
    params.get("view") === "history" ? "history" : "dynamics",
  );
  return (
    <>
      <RegisterForm onSave={snapshots.retry} />
      <DataView result={snapshots}>
        {({ items }) => {
          const identity = (row: Snapshot) =>
            row.dataset_class + "/" + row.series;
          const groups = [
            ...new Map(items.map((row) => [identity(row), row])).values(),
          ];
          const scope =
            groups.find((row) => identity(row) === key) ?? groups[0];
          if (!scope)
            return (
              <p className="notice">
                Зарегистрируйте снимок существующей версии.
              </p>
            );
          const entries = items.filter(
            (row) => identity(row) === identity(scope),
          );
          return (
            <>
              <Panel title="Обзор наблюдений">
                <label className="field">
                  Серия{" "}
                  <select
                    value={identity(scope)}
                    onChange={(e) => setKey(e.target.value)}
                  >
                    {groups.map((row) => (
                      <option key={identity(row)} value={identity(row)}>
                        {row.series} ·{" "}
                        {row.dataset_class === "synthetic"
                          ? "синтетика"
                          : "локальные данные"}
                      </option>
                    ))}
                  </select>
                </label>
                <p>
                  Зарегистрировано снимков: {entries.length}. Неполные и
                  недоступные:{" "}
                  {entries.filter((row) => row.coverage !== "complete").length}.
                </p>
                <div className="form-actions">
                  <ActionButton
                    className="button button--secondary"
                    aria-pressed={view === "dynamics"}
                    onClick={() => setView("dynamics")}
                  >
                    Динамика рынка
                  </ActionButton>
                  <ActionButton
                    className="button button--secondary"
                    aria-pressed={view === "history"}
                    onClick={() => setView("history")}
                  >
                    История объявлений
                  </ActionButton>
                </div>
              </Panel>
              {view === "history" ? (
                <History
                  key={identity(scope)}
                  scope={scope}
                  initial={params.get("listing")}
                />
              ) : (
                <Dynamics
                  key={identity(scope)}
                  scope={scope}
                  entries={entries}
                />
              )}
            </>
          );
        }}
      </DataView>
    </>
  );
}
