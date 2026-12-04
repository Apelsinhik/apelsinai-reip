import { ActionButton } from "./component-ui";
import {
  useCallback,
  useId,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import type { Geometry, FeatureCollection } from "geojson";
import { DataView, ErrorNotice, InfoList, Panel, useApi } from "./data-ui";
import { number, propertyLabels, request, type PropertyType } from "./research";
export type Point = [number, number];
type Layer = {
  id: string;
  name: string;
  version: number;
  category: string;
  permission_status: string;
  infrastructure_types?: string[];
};
type Choice =
  "rectangle" | "polygon" | "circle" | "administrative" | "features";
type Segment = {
  property_type: PropertyType;
  currency: string | null;
  selected: number;
  valid: number;
  priced: number;
  price: {
    mean: number | null;
    median: number | null;
    min: number | null;
    max: number | null;
    mean_per_unit: number | null;
    median_per_unit: number | null;
  } | null;
};
type Selection = {
  geometry: Geometry;
  mode: string;
  method: string;
  export_allowed: boolean;
  radius_m: number | null;
  counts: {
    selected: number;
    valid: number;
    filtered: number;
    unmapped: number;
    duplicates: number;
  };
  segments: Segment[];
  items: {
    source_row: number;
    property_type: PropertyType;
    price: number;
    currency: string;
    quality: string;
  }[];
  next_after_row: number | null;
  infrastructure_intersections: {
    layer_id: string;
    infrastructure_type: string;
    intersecting: number;
  }[];
};
type FeatureRun = {
  run_id: string;
  export_allowed: boolean;
  method_version: string;
  features: {
    name: string;
    value: number | string | null;
    unit: string | null;
    quality: string;
    limitations: string;
    sources: {
      name?: string;
      version?: string;
      source?: string;
      source_reference?: string;
    }[];
  }[];
  infrastructure: Record<
    string,
    {
      count: number | null;
      status: string;
      nearest: {
        label: string | null;
        distance_m: number;
        contains: boolean;
      } | null;
    }
  >;
};
type Shape = { label: string; metric_color: string };
type MapRender = (
  shape: FeatureCollection<Geometry, Shape>,
  click: (point: Point) => void,
) => ReactNode;

const names: Record<string, string> = {
  metro: "Станции метро",
  rail: "Железнодорожные станции",
  stop: "Остановки транспорта",
  school: "Школы",
  kindergarten: "Детские сады",
  healthcare: "Медицинские учреждения",
  shop: "Магазины",
  road: "Дороги",
  park: "Парки",
  water: "Водоёмы",
};
const quality: Record<string, string> = {
  covered: "Покрытие заявлено",
  partial: "Неполное покрытие",
  unknown_source: "Нет сведений",
  missing_anchor: "Нет пригодной точки",
  observed: "Рассчитан",
  observed_in_available_layer: "В подключённых данных",
  available_projection: "Полная локальная версия",
  ambiguous: "Несколько границ",
  segment_required: "Нужен сегмент",
  insufficient_sample: "Малая выборка",
};
const value = (n: number | string | null) =>
  n === null ? "Неизвестно" : typeof n === "number" ? number.format(n) : n;
const initialMap: FeatureCollection<Geometry, Shape> = {
  type: "FeatureCollection",
  features: [],
};

function readPolygon(text: string): Point[] | undefined {
  const vertices: Point[] = [];
  for (const line of text.trim().split(/\r?\n/)) {
    if (!line.trim()) continue;
    const [longitudeText = "", latitudeText = "", ...extra] = line.split(",");
    const decimal = /^[+-]?\d+(?:\.\d+)?$/;
    if (
      extra.length ||
      !decimal.test(longitudeText.trim()) ||
      !decimal.test(latitudeText.trim())
    ) {
      return undefined;
    }
    const longitude = Number(longitudeText);
    const latitude = Number(latitudeText);
    if (Math.abs(longitude) > 180 || Math.abs(latitude) > 90) return undefined;
    vertices.push([longitude, latitude]);
  }
  return vertices.length >= 3 && vertices.length <= 999 ? vertices : undefined;
}

function save(name: string, data: unknown) {
  const ref = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  const a = document.createElement("a");
  a.href = ref;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(ref), 1000);
}

export default function SpatialStudio({
  version,
  endpoint,
  available,
  renderMap,
  view,
}: {
  version: string;
  endpoint: string;
  available: Layer[];
  renderMap: MapRender;
  view: string;
}) {
  const [mode, setMode] = useState<Choice>("rectangle");
  const [radius, setRadius] = useState(1000);
  const [anchorRow, setAnchorRow] = useState("");
  const [points, setPoints] = useState<Point[]>([]);
  const [polygonText, setPolygonText] = useState("");
  const [invalidPolygon, setInvalidPolygon] = useState(false);
  const polygonHint = useId();
  const statusId = useId();
  const [layers, setLayers] = useState<string[]>([]);
  const [admin, setAdmin] = useState("");
  const [adminOrdinal, setAdminOrdinal] = useState("");
  const [draft, setDraft] = useState("");
  const [segment, setSegment] = useState("");
  const [result, setResult] = useState<Selection>();
  const [run, setRun] = useState<FeatureRun>();
  const [failure, setFailure] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<{ route: string; body: object }>();
  const validLayers = layers.filter((id) =>
    available.some(
      (item) => item.id === id && item.permission_status === "admitted",
    ),
  );
  const layerList = available.filter(
    (layer) => layer.permission_status === "admitted",
  );
  const clean = JSON.stringify(
    layerList.map((layer) => [layer.id, layer.version]),
  );
  const adminActive = layerList.some(
    (layer) => layer.id === admin && layer.category === "administrative",
  );
  const fetchAdmin = useCallback(
    (signal: AbortSignal) =>
      admin && adminActive
        ? request<
            FeatureCollection<
              Geometry,
              { ordinal: number; label: string | null }
            >
          >(endpoint + "/layers/" + admin + "/features", { signal })
        : Promise.resolve({ type: "FeatureCollection" as const, features: [] }),
    [admin, adminActive, endpoint],
  );
  const boundaries = useApi(admin + clean, fetchAdmin);
  const click = useCallback(
    (point: Point) => {
      setDraft("");
      setResult(undefined);
      setRun(undefined);
      const rounded: Point = point.map((x) => Number(x.toFixed(7))) as Point;
      setPoints((current) =>
        mode === "polygon"
          ? [...current.slice(0, 998), rounded]
          : mode === "rectangle" && current.length === 1
            ? [...current, rounded]
            : [rounded],
      );
    },
    [mode],
  );

  function setChoice(next: Choice) {
    setMode(next);
    setPoints([]);
    setPolygonText("");
    setInvalidPolygon(false);
    setResult(undefined);
    setRun(undefined);
    setDraft("");
    setFailure(undefined);
    setLast(undefined);
  }
  function updateLayers(next: string[]) {
    setLayers(next);
    setRun(undefined);
    setResult(undefined);
    setLast(undefined);
  }
  async function execute(route: string, body: object, features: boolean) {
    setBusy(true);
    setFailure(undefined);
    try {
      const options = {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      };
      if (features) setRun(await request<FeatureRun>(route, options));
      else setResult(await request<Selection>(route, options));
    } catch (err) {
      setFailure(err);
      setResult(undefined);
      setRun(undefined);
    } finally {
      setBusy(false);
    }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setDraft("");
    setRun(undefined);
    setResult(undefined);
    const extra = { layer_ids: validLayers };
    const anchor = anchorRow
      ? { source_row: Number(anchorRow) }
      : { center: points[0] };
    if (mode === "features") {
      if (!anchorRow && !points.length) {
        setDraft("Выберите точку карты или номер строки.");
        return;
      }
      void execute(
        endpoint + "/spatial/features",
        { ...extra, ...anchor, radius_m: radius },
        true,
      );
      return;
    }
    const filter = new URLSearchParams({ quality: "all" });
    if (segment) filter.set("property_type", segment);
    const route = endpoint + "/spatial/selection?" + filter.toString();
    let args: object = { ...extra, mode };
    if (mode === "rectangle") {
      const a = points[0],
        b = points[1];
      const bbox =
        a && b
          ? [
              Math.min(a[0], b[0]),
              Math.min(a[1], b[1]),
              Math.max(a[0], b[0]),
              Math.max(a[1], b[1]),
            ].join(",")
          : view;
      args = { ...args, bbox };
    }
    if (mode === "polygon") {
      const typed = polygonText.trim();
      const vertices = typed ? readPolygon(typed) : points;
      if (!vertices) {
        setInvalidPolygon(true);
        setDraft(
          "Введите от 3 до 999 вершин. Укажите долготу и широту через запятую.",
        );
        return;
      }
      if (vertices.length < 3) {
        setDraft("Отметьте минимум три вершины полигона.");
        return;
      }
      args = { ...args, rings: [[...vertices, vertices[0]]] };
    }
    if (mode === "circle") {
      if (!anchorRow && !points.length) {
        setDraft("Выберите центр буфера.");
        return;
      }
      args = { ...args, ...anchor, radius_m: radius };
    }
    if (mode === "administrative")
      args = {
        ...args,
        admin_layer_id: admin,
        admin_ordinal: Number(adminOrdinal),
      };
    setLast({ route, body: args });
    void execute(route, args, false);
  }
  const geometry =
    result?.geometry ??
    (points.length > 1
      ? { type: "LineString" as const, coordinates: points }
      : points[0]
        ? { type: "Point" as const, coordinates: points[0] }
        : undefined);
  const drawn = geometry
    ? {
        type: "FeatureCollection" as const,
        features: [
          {
            type: "Feature" as const,
            geometry,
            properties: { label: "Область анализа", metric_color: "#a25937" },
          },
        ],
      }
    : initialMap;
  const safeToShow =
    validLayers.length === layers.length &&
    (mode !== "administrative" || adminActive);
  return (
    <Panel title="Пространственный анализ">
      <form className="data-stack" onSubmit={submit}>
        <div className="mapping-grid">
          <label className="field">
            Режим пространственного анализа
            <select
              value={mode}
              onChange={(e) => setChoice(e.target.value as Choice)}
            >
              <option value="rectangle">Прямоугольная область</option>
              <option value="polygon">Произвольный полигон</option>
              <option value="circle">Буферная зона</option>
              <option value="administrative">Административная граница</option>
              <option value="features">Инфраструктура и признаки</option>
            </select>
          </label>
          {mode !== "features" && (
            <label className="field">
              Тип недвижимости
              <select
                value={segment}
                onChange={(e) => setSegment(e.target.value)}
              >
                <option value="">Все типы</option>
                {Object.entries(propertyLabels).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          )}
          {(mode === "circle" || mode === "features") && (
            <>
              <label className="field">
                Строка объявления для анализа
                <input
                  value={anchorRow}
                  onChange={(e) => setAnchorRow(e.target.value)}
                  placeholder="Или выберите точку на карте"
                  type="number"
                  min={1}
                  max={10000}
                />
              </label>
              <label className="field">
                Радиус, м
                <input
                  value={radius}
                  onChange={(e) => setRadius(e.target.valueAsNumber)}
                  type="number"
                  min={25}
                  max={10000}
                  required
                />
              </label>
            </>
          )}
          {mode === "administrative" && (
            <>
              <label className="field">
                Административный слой
                <select
                  required
                  value={admin}
                  onChange={(e) => {
                    setAdmin(e.target.value);
                    setAdminOrdinal("");
                    setResult(undefined);
                  }}
                >
                  <option value="">Выберите слой</option>
                  {layerList
                    .filter((layer) => layer.category === "administrative")
                    .map((layer) => (
                      <option key={layer.id} value={layer.id}>
                        {layer.name} · {layer.version}
                      </option>
                    ))}
                </select>
              </label>
              {admin && (
                <DataView result={boundaries}>
                  {(data) => (
                    <label className="field">
                      Граница
                      <select
                        required
                        value={adminOrdinal}
                        onChange={(e) => setAdminOrdinal(e.target.value)}
                      >
                        <option value="">Выберите геометрию</option>
                        {data.features
                          .filter((item) =>
                            ["Polygon", "MultiPolygon"].includes(
                              item.geometry.type,
                            ),
                          )
                          .map((item) => (
                            <option
                              key={item.properties.ordinal}
                              value={item.properties.ordinal}
                            >
                              {item.properties.label ??
                                String(item.properties.ordinal)}
                            </option>
                          ))}
                      </select>
                    </label>
                  )}
                </DataView>
              )}
            </>
          )}
        </div>
        {mode === "polygon" && (
          <label className="field">
            <span id={polygonHint + "-label"}>Координаты вершин полигона</span>
            <textarea
              rows={4}
              maxLength={40000}
              value={polygonText}
              aria-labelledby={polygonHint + "-label"}
              aria-describedby={
                invalidPolygon ? polygonHint + " " + statusId : polygonHint
              }
              aria-invalid={invalidPolygon}
              onChange={(event) => {
                setPolygonText(event.target.value);
                setInvalidPolygon(false);
                setDraft("");
                setResult(undefined);
                setRun(undefined);
                setLast(undefined);
              }}
            />
            <span id={polygonHint}>
              Для ввода с клавиатуры укажите долготу и широту через запятую, по
              одной вершине на строку. Используйте точку для десятичных долей.
              Например: 30.313, 59.937.
            </span>
          </label>
        )}
        {(mode === "circle" || mode === "features") && (
          <div className="gis-toolbar">
            {[250, 500, 1000, 2000].map((size) => (
              <ActionButton
                type="button"
                className="button button--secondary"
                key={size}
                onClick={() => setRadius(size)}
              >
                {size} м
              </ActionButton>
            ))}
          </div>
        )}
        <fieldset>
          <legend>Инфраструктурные слои</legend>
          {layerList
            .filter(
              (layer) =>
                layer.category === "administrative" ||
                layer.infrastructure_types?.length,
            )
            .map((layer) => (
              <label className="checkbox-field" key={layer.id}>
                <input
                  type="checkbox"
                  checked={validLayers.includes(layer.id)}
                  disabled={
                    !validLayers.includes(layer.id) && validLayers.length >= 12
                  }
                  onChange={(e) =>
                    updateLayers(
                      e.target.checked
                        ? [...validLayers, layer.id]
                        : validLayers.filter((id) => id !== layer.id),
                    )
                  }
                />
                {layer.name} · версия {layer.version}
              </label>
            ))}
        </fieldset>
        <div className="gis-toolbar">
          <button
            type="submit"
            disabled={busy}
            className="button button--primary"
          >
            Выполнить пространственный анализ
          </button>
          <ActionButton
            type="button"
            className="button button--secondary"
            onClick={() => {
              setPoints([]);
              setPolygonText("");
              setInvalidPolygon(false);
              setDraft("");
              setResult(undefined);
              setRun(undefined);
              setLast(undefined);
            }}
          >
            Очистить выделение
          </ActionButton>
        </div>
      </form>
      {mode === "rectangle" && (
        <p>Отметьте два угла или используйте текущую область карты.</p>
      )}
      {mode === "polygon" && (
        <p>
          Вводите или отмечайте вершины по порядку. Граница замкнётся при
          расчёте.
        </p>
      )}
      <p id={statusId} role="status">
        {draft ||
          (busy
            ? "Рассчитываем…"
            : points.length
              ? "Отмечено точек " + points.length
              : "")}
      </p>
      {failure !== undefined && <ErrorNotice error={failure} />}
      {renderMap(safeToShow ? drawn : initialMap, click)}
      {result && safeToShow && (
        <Panel title="Статистика территории">
          <InfoList
            items={[
              {
                label: "Отфильтровано / внутри",
                value: [result.counts.filtered, result.counts.selected]
                  .map(number.format)
                  .join(" / "),
              },
              {
                label: "Допустимые наблюдения",
                value: number.format(result.counts.valid),
              },
              {
                label: "Без координат вне пространственной оценки",
                value: number.format(result.counts.unmapped),
              },
              {
                label: "Точные дубли внутри",
                value: number.format(result.counts.duplicates),
              },
              {
                label: "Метод",
                value: result.radius_m
                  ? "Геодезический радиус " + result.radius_m + " м"
                  : "Вхождение с учётом границы",
              },
            ]}
          />
          {result.segments.map((item) => (
            <section key={item.property_type + item.currency}>
              <h4>
                {propertyLabels[item.property_type]} ·{" "}
                {item.currency ?? "Валюта не указана"} ·{" "}
                {number.format(item.selected)} записей
              </h4>
              {item.price && item.priced > 0 && (
                <InfoList
                  items={[
                    {
                      label: "Среднее / медиана",
                      value: [item.price.mean, item.price.median]
                        .map(value)
                        .join(" / "),
                    },
                    {
                      label: "Минимум / максимум",
                      value: [item.price.min, item.price.max]
                        .map(value)
                        .join(" / "),
                    },
                    {
                      label:
                        item.property_type === "land_parcel"
                          ? "Среднее / медиана за сотку"
                          : item.property_type === "residential_house"
                            ? "Цена предложения / площадь здания, среднее и медиана"
                            : "Среднее / медиана за м²",
                      value: [
                        item.price.mean_per_unit,
                        item.price.median_per_unit,
                      ]
                        .map(value)
                        .join(" / "),
                    },
                  ]}
                />
              )}
            </section>
          ))}
          {result.infrastructure_intersections.length > 0 && (
            <ul>
              {result.infrastructure_intersections.map((item) => (
                <li key={item.layer_id + item.infrastructure_type}>
                  {names[item.infrastructure_type]} · пересечений{" "}
                  {item.intersecting}
                </li>
              ))}
            </ul>
          )}
          <details className="expand">
            <summary>Недвижимость внутри территории</summary>
            <ul>
              {result.items.map((item) => (
                <li key={item.source_row}>
                  <a
                    href={
                      "/research/listings?version=" +
                      encodeURIComponent(version) +
                      "&row=" +
                      item.source_row
                    }
                  >
                    Строка {item.source_row} ·{" "}
                    {propertyLabels[item.property_type]} · {value(item.price)}{" "}
                    {item.currency}
                  </a>
                </li>
              ))}
            </ul>
            {last && result.next_after_row !== null && (
              <button
                disabled={busy}
                type="button"
                className="button button--secondary"
                onClick={() =>
                  void execute(
                    last.route,
                    { ...last.body, after_row: result.next_after_row },
                    false,
                  )
                }
              >
                Следующая страница
              </button>
            )}
          </details>
          {result.export_allowed && (
            <ActionButton
              type="button"
              className="button button--secondary"
              onClick={() => save("reip-spatial-selection.json", result)}
            >
              Скачать выборку JSON
            </ActionButton>
          )}
        </Panel>
      )}
      {run && safeToShow && (
        <Panel title="Инфраструктура и пространственные признаки">
          <p>
            Прямое расстояние до ближайшей точки геометрии. Покрытие относится к
            выбранным источникам.
          </p>
          <InfoList
            items={Object.entries(run.infrastructure).map(([key, item]) => ({
              label: names[key] ?? key,
              value: [
                item.nearest?.label,
                item.nearest
                  ? number.format(item.nearest.distance_m) + " м"
                  : null,
                item.nearest?.contains ? "Точка входит в объект" : null,
                value(item.count) + " внутри",
                quality[item.status] ?? item.status,
              ]
                .filter(Boolean)
                .join(" · "),
            }))}
          />
          <InfoList
            items={run.features.map((item) => ({
              label: item.name,
              value: [
                value(item.value),
                item.unit,
                quality[item.quality] ?? item.quality,
                item.sources
                  .map((source) => source.name ?? source.source)
                  .filter(Boolean)
                  .join(", "),
              ]
                .filter(Boolean)
                .join(" · "),
            }))}
          />
          {run.export_allowed && (
            <ActionButton
              type="button"
              className="button button--secondary"
              onClick={() => save("reip-spatial-features.json", run)}
            >
              Скачать признаки JSON
            </ActionButton>
          )}
        </Panel>
      )}
    </Panel>
  );
}
