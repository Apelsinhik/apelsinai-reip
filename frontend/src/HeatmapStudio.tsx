import { analyticalColors, useVisualTheme } from "./analytic-theme";
import { ActionButton } from "./component-ui";
import {
  useCallback,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import type { FeatureCollection, Polygon } from "geojson";
import { DataView, ErrorNotice, InfoList, Panel, useApi } from "./data-ui";
import { dispositionLabels, number, propertyLabels, request } from "./research";

type Cell = {
  x: number;
  y: number;
  cell_id: string;
  observations: number;
  valid_values: number;
  identified_listings: number;
  without_listing_id: number;
  minimum: number | null;
  maximum: number | null;
  mean: number | null;
  median: number | null;
  q1: number | null;
  q3: number | null;
  area_m2: number;
  observations_per_km2: number;
  period_from: string | null;
  period_to: string | null;
  sample_status: "complete" | "insufficient";
};
type Heatmap = FeatureCollection<Polygon, Cell> & {
  summary: {
    source_rows: number;
    filtered_rows: number;
    duplicate_rows: number;
    mapped: number;
    excluded_by_spatial_validation: number;
    identified_listings: number;
    without_listing_id: number;
    valid_values: number;
    period_from: string | null;
    period_to: string | null;
  };
  source: string;
  source_sha256: string;
  cells_in_view: number;
  cells_displayed: number;
  map_truncated: boolean;
  parameters: {
    cell_m: number;
    min_sample: number;
    mode: "density" | "price";
    currency: string | null;
    metric: string;
  };
};
type Colour = {
  cell_id: string;
  label: string;
  metric_color: string;
  metric_status: string;
  is_selected: boolean;
};
type CellRows = {
  total: number;
  items: {
    source_row: number;
    source_listing_id: string | null;
    observation_date: string | null;
  }[];
  next_after_row: number | null;
  sample_status: "complete" | "insufficient";
};
type MapView = (
  data: FeatureCollection<Polygon, Colour>,
  opacity: number,
  select: (id: string) => void,
) => ReactNode;

const initial = "mode=density&cell_m=1000&min_sample=5&quality=accepted";
const primaryMetric: Record<string, string> = {
  apartment: "apartment_m2",
  residential_house: "building_m2",
  land_parcel: "land_sotka",
};
const metricLabels: Record<string, string> = {
  total_price: "Цена предложения",
  apartment_m2: "Цена за м² квартиры",
  building_m2: "Цена предложения / площадь здания",
  land_sotka: "Цена за сотку",
};
const fmt = (value: number | null) =>
  value === null ? "—" : number.format(value);
const period = (from: string | null, to: string | null) =>
  from ? [from, to].filter(Boolean).join(" — ") : "Даты отсутствуют";

function CellListings({
  endpoint,
  query,
  version,
  cell,
}: {
  endpoint: string;
  query: string;
  version: string;
  cell: Cell;
}) {
  const [after, setAfter] = useState(0);
  const href =
    endpoint +
    "?" +
    query +
    "&cell_x=" +
    cell.x +
    "&cell_y=" +
    cell.y +
    "&after_row=" +
    after;
  const get = useCallback(
    (signal: AbortSignal) => request<CellRows>(href, { signal }),
    [href],
  );
  const result = useApi(href, get);
  return (
    <DataView result={result}>
      {(data) => (
        <div>
          <p>Объявления в ячейке · {number.format(data.total)}</p>
          {data.sample_status === "insufficient" ? (
            <p>Выдача записей из малой стоимостной выборки скрыта.</p>
          ) : (
            <ul>
              {data.items.map((item) => (
                <li key={item.source_row}>
                  <a
                    href={
                      "/research/listings?version=" +
                      encodeURIComponent(version) +
                      "&row=" +
                      item.source_row
                    }
                  >
                    Строка {item.source_row}
                  </a>
                  {item.observation_date ? " · " + item.observation_date : ""}
                </li>
              ))}
            </ul>
          )}
          {data.next_after_row !== null && (
            <ActionButton
              type="button"
              className="button button--secondary"
              onClick={() => setAfter(data.next_after_row!)}
            >
              Следующие объявления
            </ActionButton>
          )}
          {after > 0 && (
            <ActionButton
              type="button"
              className="button button--secondary"
              onClick={() => setAfter(0)}
            >
              К первой странице
            </ActionButton>
          )}
        </div>
      )}
    </DataView>
  );
}

function saveRecipe(
  version: string,
  query: string,
  data: Heatmap,
  stat: string,
) {
  const recipe = {
    version,
    source_sha256: data.source_sha256,
    source: data.source,
    parameters: data.parameters,
    filters: Object.fromEntries(new URLSearchParams(query)),
    statistic: stat,
  };
  const objectUrl = URL.createObjectURL(
    new Blob([JSON.stringify(recipe, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = "reip-heatmap-" + version + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

function Result({
  data,
  endpoint,
  query,
  version,
  renderMap,
  opacity,
  stat,
}: {
  data: Heatmap;
  endpoint: string;
  query: string;
  version: string;
  renderMap: MapView;
  opacity: number;
  stat: "median" | "mean" | "observations" | "observations_per_km2";
}) {
  const [selected, setSelected] = useState<string>();
  const theme = useVisualTheme();
  const scale = useMemo(() => {
    const color = analyticalColors();
    return { colors: color.sequential, scarce: color.noData };
  }, [theme]);
  const { colors, scarce } = scale;
  const cell = data.features.find(
    (item) => item.properties.cell_id === selected,
  )?.properties;
  const ranges = useMemo<[number, number] | null>(() => {
    const values = data.features
      .map((item) => item.properties[stat])
      .filter((x): x is number => x !== null);
    return values.length ? [Math.min(...values), Math.max(...values)] : null;
  }, [data, stat]);
  const [lower, upper] = ranges ?? [0, 0];
  const shapes: FeatureCollection<Polygon, Colour> = useMemo(
    () => ({
      type: "FeatureCollection",
      features: data.features.map((item) => {
        const value = item.properties[stat];
        const index =
          lower === upper
            ? 2
            : Math.min(
                colors.length - 1,
                Math.floor(
                  (((value ?? lower) - lower) / (upper - lower)) *
                    colors.length,
                ),
              );
        const description =
          item.properties.sample_status === "insufficient"
            ? "Малая выборка"
            : fmt(value);
        return {
          ...item,
          properties: {
            cell_id: item.properties.cell_id,
            label: description,
            metric_color: value === null ? scarce : colors[index]!,
            metric_status: item.properties.sample_status,
            is_selected: item.properties.cell_id === selected,
          },
        };
      }),
    }),
    [data, stat, lower, upper, colors, scarce, selected],
  );
  const summary = data.summary;
  const currency = data.parameters.currency ?? "";
  const unit =
    stat === "observations_per_km2"
      ? "набл./км²"
      : stat === "observations"
        ? "наблюдения"
        : currency +
          ({
            apartment_m2: "/м²",
            building_m2: "/м²",
            land_sotka: "/сотку",
            total_price: "",
          }[data.parameters.metric] ?? "");
  return (
    <div className="data-stack">
      <InfoList
        items={[
          {
            label: "Источник и даты",
            value:
              data.source +
              " · " +
              period(summary.period_from, summary.period_to),
          },
          {
            label: "Наблюдения",
            value:
              fmt(summary.source_rows) +
              " в версии · " +
              fmt(summary.filtered_rows) +
              " после фильтров · " +
              fmt(summary.mapped) +
              " с координатами",
          },
          {
            label: "Исключены",
            value:
              fmt(summary.duplicate_rows) +
              " точных дублей · " +
              fmt(summary.excluded_by_spatial_validation) +
              " без пригодной привязки",
          },
          {
            label: "Идентификаторы объявлений",
            value:
              fmt(summary.identified_listings) +
              " разных идентификаторов · " +
              fmt(summary.without_listing_id) +
              " наблюдений без идентификатора",
          },
          {
            label: "Ячейки",
            value:
              fmt(data.cells_displayed) +
              " показано из " +
              fmt(data.cells_in_view) +
              " в области · " +
              fmt(data.parameters.cell_m) +
              " м",
          },
        ]}
      />
      {data.map_truncated && (
        <p role="status">
          Карта показывает часть ячеек. Сузьте область или увеличьте размер
          ячейки. Сводка выше рассчитана по полной отфильтрованной версии.
        </p>
      )}
      {data.parameters.mode === "price" && (
        <p>
          Метка «Недостаточно наблюдений» относится к выборке меньше{" "}
          {data.parameters.min_sample}. Для дома предложение может включать
          участок.
        </p>
      )}
      <ul
        className="gis-legend"
        aria-label="Легенда пространственной аналитики"
      >
        {ranges &&
          (lower === upper ? (
            <li>
              <span
                className="legend-swatch"
                style={{ background: colors[2] }}
              />
              {fmt(lower)} {unit}
            </li>
          ) : (
            colors.map((color, index) => {
              const left = lower + ((upper - lower) * index) / colors.length;
              const right =
                lower + ((upper - lower) * (index + 1)) / colors.length;
              return (
                <li key={color}>
                  <span
                    className="legend-swatch"
                    style={{ background: color }}
                  />
                  {fmt(left)} – {fmt(right)} {unit}
                </li>
              );
            })
          ))}
        {data.parameters.mode === "price" && (
          <li>
            <span className="legend-scarce" style={{ background: scarce }} />
            Недостаточно наблюдений
          </li>
        )}
      </ul>
      <div>
        <ActionButton
          type="button"
          className="button button--secondary"
          onClick={() => saveRecipe(version, query, data, stat)}
        >
          Скачать параметры расчёта
        </ActionButton>
      </div>
      <label className="field">
        Ячейка карты
        <select
          value={selected ?? ""}
          onChange={(event) =>
            setSelected(event.currentTarget.value || undefined)
          }
        >
          <option value="">Выберите ячейку</option>
          {data.features.map(({ properties }) => (
            <option key={properties.cell_id} value={properties.cell_id}>
              {properties.cell_id} · {fmt(properties.observations)} наблюдений
              {properties.sample_status === "insufficient" &&
                " · недостаточно наблюдений"}
            </option>
          ))}
        </select>
      </label>
      {renderMap(shapes, opacity, setSelected)}
      {cell && (
        <Panel title={"Ячейка " + cell.cell_id}>
          <InfoList
            items={[
              { label: "Наблюдения", value: fmt(cell.observations) },
              {
                label: "Идентификаторы объявлений",
                value: fmt(cell.identified_listings),
              },
              { label: "Площадь ячейки", value: fmt(cell.area_m2) + " м²" },
              {
                label: "Период",
                value: period(cell.period_from, cell.period_to),
              },
              {
                label: "Плотность",
                value: fmt(cell.observations_per_km2) + " набл./км²",
              },
              ...(data.parameters.mode === "price"
                ? [
                    {
                      label: "Допустимые значения",
                      value: fmt(cell.valid_values),
                    },
                    {
                      label: "Полнота",
                      value:
                        cell.sample_status === "insufficient"
                          ? "Малая выборка"
                          : "Порог выполнен",
                    },
                    {
                      label: "Среднее / медиана",
                      value: [fmt(cell.mean), fmt(cell.median)].join(" / "),
                    },
                    {
                      label: "Минимум / максимум",
                      value: [fmt(cell.minimum), fmt(cell.maximum)].join(" / "),
                    },
                    {
                      label: "Квартили Q1 / Q3",
                      value: [fmt(cell.q1), fmt(cell.q3)].join(" / "),
                    },
                  ]
                : []),
            ]}
          />
          <CellListings
            key={cell.cell_id + query}
            endpoint={endpoint}
            query={query}
            version={version}
            cell={cell}
          />
        </Panel>
      )}
    </div>
  );
}

export default function HeatmapStudio({
  endpoint,
  version,
  renderMap,
  bbox,
}: {
  endpoint: string;
  version: string;
  renderMap: MapView;
  bbox: string;
}) {
  const [mode, setMode] = useState("density");
  const [segment, setSegment] = useState("");
  const [filter, setFilter] = useState(initial);
  const [stat, setStat] = useState<
    "median" | "mean" | "observations" | "observations_per_km2"
  >("observations");
  const [opacity, setOpacity] = useState(0.85);
  const query = filter + "&bbox=" + encodeURIComponent(bbox);
  const route = endpoint + "/heatmap";
  const get = useCallback(
    (signal: AbortSignal) => request<Heatmap>(route + "?" + query, { signal }),
    [route, query],
  );
  const result = useApi(query, get);
  const last = useRef<{ data: Heatmap; query: string } | null>(null);
  if (result.state.phase === "ready")
    last.current = { data: result.state.data, query };
  if (result.state.phase === "error") last.current = null;
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    for (const [key, value] of fields) {
      if (key === "display") continue;
      if (typeof value === "string" && value.trim())
        params.set(key, value.trim());
    }
    const value = fields.get("display");
    setStat(
      value === "mean" || value === "median" || value === "observations_per_km2"
        ? value
        : "observations",
    );
    setFilter(params.toString());
  }
  return (
    <Panel title="Heatmap Studio">
      <form className="data-stack" onSubmit={apply}>
        <div className="mapping-grid">
          <label className="field">
            Тип карты
            <select
              name="mode"
              value={mode}
              onChange={(e) => setMode(e.target.value)}
            >
              <option value="density">Плотность объявлений</option>
              <option value="price">Тематическая карта цен</option>
            </select>
          </label>
          <label className="field">
            Сегмент карты
            <select
              name="property_type"
              value={segment}
              required={mode === "price"}
              onChange={(e) => setSegment(e.target.value)}
            >
              <option value="">Все типы</option>
              {Object.entries(propertyLabels)
                .filter(([key]) => key !== "unknown")
                .map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
            </select>
          </label>
          {mode === "price" && (
            <>
              <label className="field">
                Показатель цены
                <select key={segment} name="metric">
                  <option value="total_price">
                    {metricLabels.total_price}
                  </option>
                  {segment && (
                    <option value={primaryMetric[segment]}>
                      {metricLabels[primaryMetric[segment]!]}
                    </option>
                  )}
                </select>
              </label>
              <label className="field">
                Валюта
                <input
                  name="currency"
                  pattern="[A-Z]{3}"
                  maxLength={3}
                  defaultValue="RUB"
                  required
                />
              </label>
              <label className="field">
                Минимальная выборка
                <input
                  name="min_sample"
                  type="number"
                  min={2}
                  max={100}
                  defaultValue={5}
                  required
                />
              </label>
            </>
          )}
          <label className="field">
            Статистика карты
            <select name="display" key={mode}>
              {mode === "price" ? (
                <>
                  <option value="median">Медиана</option>
                  <option value="mean">Среднее</option>
                </>
              ) : (
                <>
                  <option value="observations">Число наблюдений</option>
                  <option value="observations_per_km2">
                    Наблюдений на км²
                  </option>
                </>
              )}
            </select>
          </label>
          <label className="field">
            Размер ячейки, м
            <input
              name="cell_m"
              type="number"
              min={100}
              max={100000}
              defaultValue={1000}
              required
            />
          </label>
          <label className="field">
            Наблюдения с<input name="from_date" type="date" />
          </label>
          <label className="field">
            Наблюдения по
            <input name="to_date" type="date" />
          </label>
          <label className="field">
            Регион
            <input name="region" maxLength={160} />
          </label>
          <label className="field">
            Точность
            <input name="accuracy" maxLength={80} />
          </label>
          <label className="field">
            Качество
            <select name="quality" defaultValue="accepted">
              <option value="all">Все статусы</option>
              {Object.entries(dispositionLabels).map(([key, label]) => (
                <option value={key} key={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Цена от
            <input name="min_price" type="number" min={0} />
          </label>
          <label className="field">
            Цена до
            <input name="max_price" type="number" min={0} />
          </label>
          {segment && (
            <>
              <label className="field">
                Площадь от, м²
                <input name="min_area" type="number" min={0} step="any" />
              </label>
              <label className="field">
                Площадь до, м²
                <input name="max_area" type="number" min={0} step="any" />
              </label>
            </>
          )}
          <label className="field">
            Прозрачность карты
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={opacity}
              onChange={(e) => setOpacity(e.target.valueAsNumber)}
            />
          </label>
        </div>
        <div>
          <ActionButton type="submit" className="button button--primary">
            Рассчитать карту
          </ActionButton>
        </div>
      </form>
      {result.state.phase === "loading" && (
        <p role="status">Рассчитываем пространственную выборку…</p>
      )}
      {result.state.phase === "error" && (
        <ErrorNotice error={result.state.error} />
      )}
      {last.current && (
        <Result
          data={last.current.data}
          endpoint={route}
          query={last.current.query}
          version={version}
          renderMap={renderMap}
          opacity={opacity}
          stat={stat}
        />
      )}
    </Panel>
  );
}
