import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  GeoJSONSource,
  LngLatBounds,
  Map as LibreMap,
  Marker,
  NavigationControl,
  Popup,
  setWorkerUrl,
} from "maplibre-gl";
import type { FeatureCollection, Geometry } from "geojson";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import "maplibre-gl/dist/maplibre-gl.css";
import { RecordAI } from "./AIEnrichment";
import { DataView, ErrorNotice, InfoList, Panel, useApi } from "./data-ui";
import { PropertyFilter, valueLabel } from "./property-ui";
import {
  dispositionLabels,
  number,
  offerPrice,
  propertyLabels,
  request,
  research,
  type PropertyType,
} from "./research";

setWorkerUrl(workerUrl);

type Props = {
  source_row: number | null;
  property_type: PropertyType | null;
  label?: string;
  price: number | null;
  currency: string | null;
  area_m2: number | null;
  land_area_m2?: number | null;
  address: string | null;
  observed_at: string | null;
  source_reference: string;
  accuracy: string;
  spatial_status: string;
  geometry_version: number;
  geometry_area_m2?: number | null;
};
type Collection = FeatureCollection<Geometry, Props>;
type Reply = Collection & {
  matching: number;
  displayed: number;
  in_view: number;
  unmapped: number;
  validation: Record<string, number>;
  regions: string[];
  accuracies: string[];
};
type Layer = { id: string; name: string; version: number };
const empty: Collection = { type: "FeatureCollection", features: [] };
const colors = {
  apartment: "#2671a2",
  residential_house: "#aa4318",
  land_parcel: "#327252",
  unknown: "#61666d",
};
const accuracyLabel = (value: string) =>
  value === "unspecified" ? "Не указана" : value;
const title = (props: Props) =>
  props.label ||
  (props.property_type
    ? propertyLabels[props.property_type]
    : "Геометрия слоя");
const defaultBBox = "-180,-90,180,90";

function viewport(map: LibreMap) {
  const bounds = map.getBounds();
  const values = [
    Math.max(-180, bounds.getWest()),
    Math.max(-90, bounds.getSouth()),
    Math.min(180, bounds.getEast()),
    Math.min(90, bounds.getNorth()),
  ];
  return values[0]! < values[2]! && values[1]! < values[3]!
    ? values.map((n) => n.toFixed(6)).join(",")
    : defaultBBox;
}

function fit(map: LibreMap, data: Collection) {
  const bounds = new LngLatBounds();
  for (const { geometry } of data.features) {
    if (geometry.type === "Point")
      bounds.extend([geometry.coordinates[0]!, geometry.coordinates[1]!]);
    if (geometry.type === "Polygon" || geometry.type === "MultiPolygon") {
      const polygons =
        geometry.type === "Polygon"
          ? [geometry.coordinates]
          : geometry.coordinates;
      for (const polygon of polygons)
        for (const ring of polygon)
          for (const point of ring) bounds.extend([point[0]!, point[1]!]);
    }
  }
  if (!bounds.isEmpty())
    map.fitBounds(bounds, { padding: 52, maxZoom: 14, duration: 0 });
}

function MapCanvas({
  points,
  overlay,
  onArea,
  onSelect,
}: {
  points: Collection;
  overlay: Collection;
  onArea: (bbox: string) => void;
  onSelect: (props: Props) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<LibreMap | null>(null);
  const markers = useRef(new Map<number, Marker>());
  const popup = useRef<Popup | null>(null);
  const initialFit = useRef(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!container.current) return;
    let map: LibreMap;
    try {
      map = new LibreMap({
        container: container.current,
        style: {
          version: 8,
          sources: {},
          layers: [
            {
              id: "paper",
              type: "background",
              paint: { "background-color": "#e9edeb" },
            },
          ],
        },
        center: [30.2, 59.2],
        zoom: 3,
        maxZoom: 18,
        renderWorldCopies: false,
        attributionControl: false,
        dragRotate: false,
        locale: {
          "NavigationControl.ZoomIn": "Приблизить",
          "NavigationControl.ZoomOut": "Отдалить",
          "NavigationControl.ResetBearing": "Восстановить север",
        },
      });
    } catch {
      setFailed(true);
      return;
    }
    mapRef.current = map;
    map.addControl(new NavigationControl({ showCompass: false }));
    const currentMarkers = markers.current;
    const clusterMarkers = () => {
      if (!map.getLayer("clusters")) return;
      const source = map.getSource<GeoJSONSource>("offers");
      const visible = new Set<number>();
      for (const { geometry, properties } of map.queryRenderedFeatures({
        layers: ["clusters"],
      })) {
        const id = Number(properties?.cluster_id);
        if (
          geometry.type !== "Point" ||
          !Number.isFinite(id) ||
          visible.has(id)
        )
          continue;
        visible.add(id);
        const coords: [number, number] = [
          geometry.coordinates[0]!,
          geometry.coordinates[1]!,
        ];
        const count = Number(properties?.point_count);
        if (currentMarkers.has(id)) continue;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "gis-cluster";
        button.textContent = number.format(count);
        button.setAttribute("aria-label", `Кластер: ${count} объявлений`);
        button.addEventListener("click", () => {
          void source
            ?.getClusterExpansionZoom(id)
            .then((zoom) => map.easeTo({ center: coords, zoom, duration: 240 }))
            .catch(() => undefined);
        });
        currentMarkers.set(
          id,
          new Marker({ element: button }).setLngLat(coords).addTo(map),
        );
      }
      for (const [id, marker] of currentMarkers)
        if (!visible.has(id)) {
          marker.remove();
          currentMarkers.delete(id);
        }
    };
    const pointer = (active: boolean) => {
      map.getCanvas().style.cursor = active ? "pointer" : "";
    };
    map.on("load", () => {
      map.addSource("offers", {
        type: "geojson",
        data: empty,
        cluster: true,
        clusterRadius: 42,
        clusterMaxZoom: 15,
      });
      map.addSource("layers", { type: "geojson", data: empty });
      map.addLayer({
        id: "shapes",
        type: "fill",
        source: "layers",
        filter: ["!=", ["geometry-type"], "Point"],
        paint: { "fill-color": "#60827a", "fill-opacity": 0.22 },
      });
      map.addLayer({
        id: "shape-lines",
        type: "line",
        source: "layers",
        filter: ["!=", ["geometry-type"], "Point"],
        paint: {
          "line-color": "#4d675d",
          "line-width": 2,
          "line-dasharray": [2, 2],
        },
      });
      map.addLayer({
        id: "layer-points",
        type: "circle",
        source: "layers",
        filter: ["==", ["geometry-type"], "Point"],
        paint: {
          "circle-radius": 5,
          "circle-color": "#755a8f",
          "circle-stroke-color": "#fff",
          "circle-stroke-width": 2,
        },
      });
      map.addLayer({
        id: "clusters",
        type: "circle",
        source: "offers",
        filter: ["has", "point_count"],
        paint: {
          "circle-radius": 18,
          "circle-color": "#344d44",
          "circle-opacity": 0.35,
        },
      });
      map.addLayer({
        id: "observations",
        type: "circle",
        source: "offers",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": 8,
          "circle-color": [
            "match",
            ["get", "property_type"],
            "apartment",
            colors.apartment,
            "residential_house",
            colors.residential_house,
            "land_parcel",
            colors.land_parcel,
            colors.unknown,
          ],
          "circle-stroke-color": "#fff",
          "circle-stroke-width": 2,
        },
      });
      map.on("mouseenter", ["observations", "layer-points", "shapes"], () =>
        pointer(true),
      );
      map.on("mouseleave", ["observations", "layer-points", "shapes"], () =>
        pointer(false),
      );
      map.on("click", (event) => {
        const [feature] = map.queryRenderedFeatures(event.point, {
          layers: ["observations", "layer-points", "shapes"],
        });
        if (!feature?.properties) return;
        const props = feature.properties as Props;
        onSelect(props);
        const wrapper = document.createElement("div");
        wrapper.textContent = `${title(props)} · ${offerPrice(props.price, props.currency)}`;
        popup.current?.remove();
        popup.current = new Popup({ offset: 12, closeButton: true })
          .setLngLat(event.lngLat)
          .setDOMContent(wrapper)
          .addTo(map);
      });
      map.on("moveend", () => onArea(viewport(map)));
      map.on("move", clusterMarkers);
      map.on("idle", clusterMarkers);
      setReady(true);
    });
    const resize = new ResizeObserver(() => map.resize());
    resize.observe(container.current);
    return () => {
      resize.disconnect();
      popup.current?.remove();
      for (const item of currentMarkers.values()) item.remove();
      currentMarkers.clear();
      map.remove();
      mapRef.current = null;
    };
  }, [onArea, onSelect]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    for (const marker of markers.current.values()) marker.remove();
    markers.current.clear();
    void map.getSource<GeoJSONSource>("offers")?.setData(points);
    void map.getSource<GeoJSONSource>("layers")?.setData(overlay);
    if (!initialFit.current && points.features.length) {
      initialFit.current = true;
      fit(map, points);
    }
  }, [ready, points, overlay]);

  return (
    <>
      <div className="gis-toolbar">
        <button
          type="button"
          className="button button--secondary"
          disabled={
            !ready || !(points.features.length + overlay.features.length)
          }
          onClick={() => {
            if (mapRef.current)
              fit(mapRef.current, {
                type: "FeatureCollection",
                features: [...points.features, ...overlay.features],
              });
          }}
        >
          Вместить объекты
        </button>
        <button
          type="button"
          className="button button--secondary"
          disabled={!ready}
          onClick={() => {
            onArea(defaultBBox);
            initialFit.current = false;
          }}
        >
          Сбросить область
        </button>
        <span>Координатная схема WGS84 · локальный режим</span>
      </div>
      <div
        className="gis-map"
        role="region"
        aria-label="Интерактивная карта недвижимости"
        data-map-ready={ready}
        ref={container}
      />
      {failed && (
        <p className="notice notice--error" role="alert">
          В этом сеансе Edge недоступен WebGL 2. Записи доступны в реестре.
        </p>
      )}
    </>
  );
}

function SpatialCard({
  version,
  selected,
}: {
  version: string;
  selected: Props;
}) {
  const row = selected.source_row;
  const load = useCallback(
    (signal: AbortSignal) =>
      row ? research.record(version, row, signal) : Promise.resolve(null),
    [row, version],
  );
  const record = useApi(`${version}:${row}`, load);
  const land = selected.property_type === "land_parcel";
  const ratio =
    selected.price !== null && selected.area_m2 && selected.area_m2 > 0
      ? (selected.price / selected.area_m2) * (land ? 100 : 1)
      : null;
  return (
    <Panel title={title(selected)}>
      <InfoList
        items={[
          {
            label: "Цена предложения",
            value: offerPrice(selected.price, selected.currency),
          },
          {
            label: land ? "Площадь участка, сотки" : "Площадь, м²",
            value:
              selected.area_m2 === null
                ? null
                : number.format(
                    land ? selected.area_m2 / 100 : selected.area_m2,
                  ),
          },
          {
            label: land
              ? "Цена предложения за сотку"
              : "Отношение цены к площади, м²",
            value: offerPrice(ratio, selected.currency),
          },
          { label: "Адрес", value: selected.address },
          { label: "Источник геометрии", value: selected.source_reference },
          { label: "Наблюдение", value: selected.observed_at },
          {
            label: "Точность источника",
            value: accuracyLabel(selected.accuracy),
          },
          {
            label: "Статус привязки",
            value:
              selected.spatial_status === "listing_reported"
                ? "Координаты объявления"
                : selected.spatial_status === "requires_verification"
                  ? "Требуется проверка"
                  : "Предоставлено источником",
          },
          { label: "Версия геометрии", value: selected.geometry_version },
        ]}
      />
      {row && (
        <DataView result={record}>
          {(detail) =>
            detail && (
              <>
                {detail.property_data?.cadastral.map((item, index) => (
                  <p key={index}>
                    {item.number} · {valueLabel(item.status)}
                  </p>
                ))}
                {detail.cadastral_reviews.map((item) => (
                  <p key={item.id}>
                    {item.cadastral_number} · {valueLabel(item.status)} ·{" "}
                    {item.checked_on}
                  </p>
                ))}
                <a
                  className="button button--secondary"
                  href={`/research/listings?version=${encodeURIComponent(version)}&row=${row}`}
                >
                  Открыть карточку реестра
                </a>
                <RecordAI version={version} row={row} />
              </>
            )
          }
        </DataView>
      )}
    </Panel>
  );
}

function LayerImport({
  endpoint,
  onImported,
}: {
  endpoint: string;
  onImported: () => void;
}) {
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const file = fields.get("geojson");
    if (!(file instanceof File) || !file.size || file.size > 1024 ** 2 || busy)
      return;
    setBusy(true);
    setError(undefined);
    setSaved("");
    try {
      const document = JSON.parse(await file.text()) as unknown;
      const result = await request<{ count: number; version: number }>(
        endpoint + "/layers",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            document,
            name: fields.get("name"),
            source_reference: fields.get("source"),
            accuracy: fields.get("accuracy"),
            license_note: fields.get("license"),
            observed_on: fields.get("observed") || null,
            synthetic: true,
            allow_local: fields.has("allow"),
          }),
        },
      );
      setSaved(`Слой версии ${result.version} · геометрий ${result.count}`);
      onImported();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="expand">
      <summary>Импортировать синтетический GeoJSON</summary>
      <form
        className="data-stack gis-layer-form"
        onSubmit={(e) => void submit(e)}
      >
        <div className="mapping-grid">
          <label className="field">
            Файл GeoJSON
            <input
              name="geojson"
              required
              type="file"
              accept=".geojson,.json,application/json,application/geo+json"
            />
          </label>
          <label className="field">
            Название слоя
            <input name="name" minLength={3} maxLength={120} required />
          </label>
          <label className="field">
            Источник слоя
            <input name="source" minLength={5} maxLength={400} required />
          </label>
          <label className="field">
            Основание использования
            <input name="license" minLength={5} maxLength={400} required />
          </label>
          <label className="field">
            Точность слоя
            <input
              name="accuracy"
              maxLength={80}
              defaultValue="учебная"
              required
            />
          </label>
          <label className="field">
            Дата наблюдения слоя
            <input name="observed" type="date" />
          </label>
        </div>
        <label className="checkbox-field">
          <input name="allow" type="checkbox" required />
          Подтверждаю синтетическое происхождение и локальное использование
        </label>
        <div>
          <button
            type="submit"
            className="button button--primary"
            disabled={busy}
          >
            {busy ? "Проверяем геометрию…" : "Импортировать слой"}
          </button>
        </div>
        {error instanceof SyntaxError ? (
          <p className="notice notice--error">
            Файл содержит некорректный JSON.
          </p>
        ) : (
          error !== undefined && <ErrorNotice error={error} />
        )}
        {saved && <p role="status">{saved}</p>}
      </form>
    </details>
  );
}

const numericFilters = [
  ["min_price", "Цена от"],
  ["max_price", "Цена до"],
  ["min_building_area", "Площадь дома от, м²"],
  ["max_building_area", "Площадь дома до, м²"],
  ["min_land_area", "Площадь участка от, м²"],
  ["max_land_area", "Площадь участка до, м²"],
] as const;

export default function GisStudio({
  version,
  synthetic,
}: {
  version: string;
  synthetic: boolean;
}) {
  const endpoint = `/gis/v1/datasets/${encodeURIComponent(version)}`;
  const [draftType, setDraftType] = useState<PropertyType | "">("");
  const [filters, setFilters] = useState("");
  const [bbox, setBBox] = useState(defaultBBox);
  const [selection, setSelection] = useState<Props>();
  const [layerIds, setLayerIds] = useState<string[]>([]);
  const updateArea = useCallback((value: string) => setBBox(value), []);
  const choose = useCallback((value: Props) => setSelection(value), []);
  const parameters = new URLSearchParams(filters);
  parameters.set("bbox", bbox);
  const query = parameters.toString();
  const get = useCallback(
    (signal: AbortSignal) =>
      request<Reply>(`${endpoint}/features?${query}`, { signal }),
    [endpoint, query],
  );
  const result = useApi(query, get);
  const latest = useRef<Reply | null>(null);
  if (result.state.phase === "ready") latest.current = result.state.data;
  if (result.state.phase === "error") latest.current = null;
  const response = latest.current;
  const list = useCallback(
    (signal: AbortSignal) =>
      request<{ items: Layer[] }>(endpoint + "/layers", { signal }),
    [endpoint],
  );
  const layers = useApi(version, list);
  const loadLayers = useCallback(
    async (signal: AbortSignal) => {
      const documents = await Promise.all(
        layerIds.map((id) =>
          request<Collection>(`${endpoint}/layers/${id}/features?${query}`, {
            signal,
          }),
        ),
      );
      return {
        type: "FeatureCollection" as const,
        features: documents.flatMap((item) => item.features),
      };
    },
    [endpoint, layerIds, query],
  );
  const overlays = useApi(`${layerIds.join(",")}:${query}`, loadLayers);
  const styles = overlays.state.phase === "ready" ? overlays.state.data : empty;

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new URLSearchParams();
    for (const [key, value] of new FormData(event.currentTarget))
      if (typeof value === "string" && value.trim())
        values.set(key, value.trim());
    if (draftType) values.set("property_type", draftType);
    setFilters(values.toString());
    setSelection(undefined);
  }
  return (
    <div className="data-stack">
      <Panel title="Фильтры карты">
        <form className="data-stack" onSubmit={apply}>
          <div className="mapping-grid">
            <PropertyFilter value={draftType} onChange={setDraftType} />
            <label className="field">
              Качество записи
              <select name="quality" defaultValue="accepted">
                <option value="all">Все статусы</option>
                {Object.entries(dispositionLabels).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Регион
              <select name="region">
                <option value="">Все регионы</option>
                {response?.regions.map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </label>
            <label className="field">
              Точность
              <select name="accuracy">
                <option value="">Любая</option>
                {response?.accuracies.map((value) => (
                  <option key={value} value={value}>
                    {accuracyLabel(value)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Геометрия
              <select name="geometry_type">
                <option value="">Все типы</option>
                <option value="Point">Точка</option>
                <option value="Polygon">Полигон</option>
                <option value="MultiPolygon">Мультиполигон</option>
              </select>
            </label>
            <label className="field">
              Валюта
              <input name="currency" pattern="[A-Z]{3}" maxLength={3} />
            </label>
            {numericFilters.map(([key, label]) => (
              <label key={key} className="field">
                {label}
                <input name={key} min="0" step="any" type="number" />
              </label>
            ))}
          </div>
          <div>
            <button className="button button--primary" type="submit">
              Применить фильтры
            </button>
          </div>
        </form>
      </Panel>
      <Panel title="Карта предложений">
        {result.state.phase === "error" && (
          <ErrorNotice error={result.state.error} />
        )}
        {overlays.state.phase === "error" && (
          <ErrorNotice error={overlays.state.error} />
        )}
        <p role="status">
          {response
            ? `Подходит ${number.format(response.matching)} · в области ${number.format(response.in_view)} · показано ${number.format(response.displayed)} · вне карты по проверке координат ${number.format(response.unmapped)}`
            : "Проверяем пространственные данные…"}
        </p>
        {response && response.in_view > response.displayed && (
          <p className="notice">
            Приблизьте область, чтобы увидеть больше объявлений. Лимит выдачи —
            500.
          </p>
        )}
        {response && (
          <MapCanvas
            points={response}
            overlay={styles}
            onArea={updateArea}
            onSelect={choose}
          />
        )}
        <ul className="gis-legend" aria-label="Легенда карты">
          {Object.entries(propertyLabels).map(([key, label]) => (
            <li key={key}>
              <span style={{ background: colors[key as PropertyType] }} />
              {label}
            </li>
          ))}
          <li>Число в кластере показывает объявления.</li>
        </ul>
        {response && (
          <details className="expand">
            <summary>Объявления в области карты</summary>
            <ul className="gis-feature-list">
              {response.features.slice(0, 12).map((entry) => (
                <li key={entry.properties.source_row}>
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => choose(entry.properties)}
                  >
                    Объявление {entry.properties.source_row} ·{" "}
                    {title(entry.properties)}
                  </button>
                </li>
              ))}
            </ul>
          </details>
        )}
      </Panel>
      {response && selection && (
        <SpatialCard version={version} selected={selection} />
      )}
      <Panel title="Слои версии">
        <DataView result={layers}>
          {({ items }) =>
            items.length ? (
              <div className="gis-layer-list">
                {items.map((layer) => (
                  <label key={layer.id} className="checkbox-field">
                    <input
                      type="checkbox"
                      checked={layerIds.includes(layer.id)}
                      disabled={
                        !layerIds.includes(layer.id) && layerIds.length === 3
                      }
                      onChange={(e) =>
                        setLayerIds(
                          e.currentTarget.checked
                            ? [...layerIds, layer.id]
                            : layerIds.filter((id) => id !== layer.id),
                        )
                      }
                    />
                    {layer.name} · версия {layer.version}
                  </label>
                ))}
              </div>
            ) : (
              <p className="notice">В выбранной версии пока нет слоёв.</p>
            )
          }
        </DataView>
        {synthetic && (
          <LayerImport endpoint={endpoint} onImported={layers.retry} />
        )}
      </Panel>
    </div>
  );
}
