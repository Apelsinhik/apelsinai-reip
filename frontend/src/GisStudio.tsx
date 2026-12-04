import { analyticalColors, useVisualTheme } from "./analytic-theme";
import { ActionButton } from "./component-ui";
import {
  useCallback,
  useEffect,
  useMemo,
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
  AttributionControl,
  Popup,
  type ExpressionSpecification,
} from "maplibre-gl";
import type { FeatureCollection, Geometry } from "geojson";
import "maplibre-gl/dist/maplibre-gl.css";
import { RecordAI } from "./AIEnrichment";
import CadastralStudio from "./CadastralStudio";
import { applyBasemapTheme, mapStyle, type Basemap } from "./Basemap";
import HeatmapStudio from "./HeatmapStudio";
import SpatialStudio, { type Point } from "./SpatialStudio";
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
  metric_color?: string;
  metric_status?: string;
  is_selected?: boolean;
  cell_id?: string;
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
type Bounds = [number, number, number, number];
type Layer = {
  id: string;
  name: string;
  version: number;
  category: string;
  permission_status: "admitted" | "revoked";
  verification_status: string;
  source_reference: string;
  source_sha256: string;
  accuracy: string;
  observed_on: string | null;
  crs: string;
  license_note: string;
  synthetic: boolean;
  bounds: Bounds | null;
  geometry_types: string[];
  object_count: number;
  infrastructure_types?: string[];
  complete_coverage?: boolean;
};
type VisibleLayer = { id: string; opacity: number; shapes: Collection };
const noOverlays: VisibleLayer[] = [];
const layerCategories = {
  base: "Картографическая основа",
  administrative: "Административные границы",
  parcels: "Земельные участки",
  buildings: "Здания",
  roads: "Дорожная сеть",
  transport: "Транспорт",
  social: "Социальная инфраструктура",
  water: "Водоёмы",
  forest: "Лесные массивы",
  restrictions: "Зоны ограничений",
  analytical: "Аналитический слой",
  cadastral: "Кадастровый слой",
};
const empty: Collection = { type: "FeatureCollection", features: [] };
const propertySeries = {
  apartment: 1,
  residential_house: 4,
  land_parcel: 2,
  unknown: 0,
};
const propertyRadius = {
  apartment: 8,
  residential_house: 10,
  land_parcel: 6,
  unknown: 5,
};

function observationPaint(): {
  colors: ExpressionSpecification;
  radii: ExpressionSpecification;
} {
  const theme = analyticalColors();
  function color(key: PropertyType) {
    return theme.categorical[propertySeries[key] - 1] ?? theme.axis;
  }
  return {
    colors: [
      "match",
      ["get", "property_type"],
      "apartment",
      color("apartment"),
      "residential_house",
      color("residential_house"),
      "land_parcel",
      color("land_parcel"),
      color("unknown"),
    ],
    radii: [
      "match",
      ["get", "property_type"],
      "apartment",
      propertyRadius.apartment,
      "residential_house",
      propertyRadius.residential_house,
      "land_parcel",
      propertyRadius.land_parcel,
      propertyRadius.unknown,
    ],
  };
}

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
  function extend(coordinates: unknown[]) {
    if (
      typeof coordinates[0] === "number" &&
      typeof coordinates[1] === "number"
    )
      bounds.extend([coordinates[0], coordinates[1]]);
    else for (const part of coordinates) if (Array.isArray(part)) extend(part);
  }
  for (const { geometry } of data.features)
    if ("coordinates" in geometry) extend(geometry.coordinates);
  if (!bounds.isEmpty())
    map.fitBounds(bounds, { padding: 52, maxZoom: 14, duration: 0 });
}

function MapCanvas({
  points,
  overlay,
  onArea,
  onSelect,
  fitLayer,
  basemap,
  synthetic,
  onCoordinate,
}: {
  points: Collection;
  overlay: VisibleLayer[];
  fitLayer?: { bounds: Bounds };
  basemap?: Basemap;
  synthetic?: boolean;
  onCoordinate?: (point: [number, number]) => void;
  onArea: (bbox: string) => void;
  onSelect: (props: Props) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<LibreMap | null>(null);
  const markers = useRef(new Map<number, Marker>());
  const popup = useRef<Popup | null>(null);
  const initialFit = useRef(Boolean(basemap));
  const coordinate = useRef(onCoordinate);
  coordinate.current = onCoordinate;
  const activeOverlays = useRef<string[]>([]);
  const theme = useVisualTheme();
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!container.current) return;
    let map: LibreMap;
    try {
      map = new LibreMap({
        container: container.current,
        style: mapStyle(basemap),
        ...(basemap
          ? {
              bounds: basemap.bounds,
              fitBoundsOptions: { padding: 28, maxZoom: 14 },
            }
          : { center: [30.2, 59.2], zoom: 3 }),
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
    if (basemap)
      map.addControl(
        new AttributionControl({ compact: false }),
        "bottom-right",
      );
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
      const colors = analyticalColors();
      const markers = observationPaint();
      map.addLayer({
        id: "clusters",
        type: "circle",
        source: "offers",
        filter: ["has", "point_count"],
        paint: {
          "circle-radius": 18,
          "circle-color": colors.comparison,
          "circle-opacity": 0.35,
        },
      });
      map.addLayer({
        id: "observations",
        type: "circle",
        source: "offers",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": markers.radii,
          "circle-color": markers.colors,
          "circle-stroke-color": colors.surface,
          "circle-stroke-width": 2,
        },
      });
      map.addLayer({
        id: "selected-observation",
        type: "circle",
        source: "offers",
        filter: ["==", ["get", "source_row"], -1],
        paint: {
          "circle-radius": 14,
          "circle-opacity": 0,
          "circle-stroke-color": colors.selected,
          "circle-stroke-width": 3,
        },
      });
      const interactiveLayers = () => [
        "observations",
        ...activeOverlays.current.flatMap((id) => [
          id + "-fill",
          id + "-line",
          id + "-point",
        ]),
      ];
      map.on("mousemove", (event) =>
        pointer(
          map.queryRenderedFeatures(event.point, {
            layers: interactiveLayers(),
          }).length > 0,
        ),
      );
      map.on("click", (event) => {
        if (coordinate.current) {
          coordinate.current([event.lngLat.lng, event.lngLat.lat]);
          return;
        }
        const [feature] = map.queryRenderedFeatures(event.point, {
          layers: interactiveLayers(),
        });
        if (!feature?.properties) return;
        const props = feature.properties as Props;
        onSelect(props);
        map.setFilter("selected-observation", [
          "==",
          ["get", "source_row"],
          props.source_row ?? -1,
        ]);
        const wrapper = document.createElement("div");
        wrapper.textContent = props.cell_id
          ? title(props)
          : title(props) + " · " + offerPrice(props.price, props.currency);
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
  }, [basemap, onArea, onSelect]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    for (const marker of markers.current.values()) marker.remove();
    markers.current.clear();
    void map.getSource<GeoJSONSource>("offers")?.setData(points);
    if (!initialFit.current && points.features.length) {
      initialFit.current = true;
      fit(map, points);
    }
  }, [ready, points]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const colors = analyticalColors();
    const next = overlay.map((layer) => "local-" + layer.id);
    for (const id of activeOverlays.current) {
      if (next.includes(id)) continue;
      for (const suffix of ["fill", "line", "point"])
        map.removeLayer(id + "-" + suffix);
      map.removeSource(id);
      popup.current?.remove();
    }
    for (const layer of overlay) {
      const id = "local-" + layer.id;
      const existing = map.getSource<GeoJSONSource>(id);
      if (existing) void existing.setData(layer.shapes);
      else {
        map.addSource(id, { type: "geojson", data: layer.shapes });
        map.addLayer(
          {
            id: id + "-fill",
            type: "fill",
            source: id,
            filter: ["==", ["geometry-type"], "Polygon"],
            paint: {
              "fill-color": [
                "coalesce",
                ["get", "metric_color"],
                colors.positive,
              ],
              "fill-opacity": 0.45,
            },
          },
          "clusters",
        );
        map.addLayer(
          {
            id: id + "-line",
            type: "line",
            source: id,
            filter: [
              "in",
              ["geometry-type"],
              ["literal", ["Polygon", "LineString"]],
            ],
            paint: { "line-color": colors.outline, "line-width": 2 },
          },
          "clusters",
        );
        map.addLayer(
          {
            id: id + "-point",
            type: "circle",
            source: id,
            filter: ["==", ["geometry-type"], "Point"],
            paint: {
              "circle-radius": 5,
              "circle-color": colors.selected,
              "circle-stroke-color": colors.surface,
              "circle-stroke-width": 2,
            },
          },
          "clusters",
        );
      }
      map.setPaintProperty(id + "-fill", "fill-color", [
        "coalesce",
        ["get", "metric_color"],
        colors.positive,
      ]);
      map.setPaintProperty(id + "-line", "line-color", [
        "case",
        ["==", ["get", "is_selected"], true],
        colors.selected,
        ["==", ["get", "metric_status"], "insufficient"],
        colors.missingInk,
        colors.outline,
      ]);
      map.setPaintProperty(id + "-line", "line-width", [
        "case",
        ["==", ["get", "is_selected"], true],
        4,
        ["==", ["get", "metric_status"], "insufficient"],
        2.5,
        1.5,
      ]);
      map.setPaintProperty(id + "-point", "circle-color", colors.selected);
      map.setPaintProperty(
        id + "-point",
        "circle-stroke-color",
        colors.surface,
      );
      const alpha = layer.opacity;
      map.setPaintProperty(id + "-fill", "fill-opacity", alpha * 0.6);
      map.setPaintProperty(id + "-line", "line-opacity", alpha);
      map.setPaintProperty(id + "-point", "circle-opacity", alpha);
      map.setPaintProperty(id + "-point", "circle-stroke-opacity", alpha);
      for (const suffix of ["fill", "line", "point"])
        map.moveLayer(id + "-" + suffix, "clusters");
    }
    activeOverlays.current = next;
    if (!initialFit.current && overlay[0]?.shapes.features.length) {
      initialFit.current = true;
      fit(map, overlay[0].shapes);
    }
  }, [ready, overlay, theme]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map?.getLayer("observations")) return;
    const colors = analyticalColors();
    applyBasemapTheme(map, basemap);
    map.setPaintProperty("clusters", "circle-color", colors.comparison);
    map.setPaintProperty(
      "observations",
      "circle-color",
      observationPaint().colors,
    );
    map.setPaintProperty("observations", "circle-stroke-color", colors.surface);
    map.setPaintProperty(
      "selected-observation",
      "circle-stroke-color",
      colors.selected,
    );
  }, [ready, theme, basemap]);

  useEffect(() => {
    if (ready && fitLayer) {
      const [west, south, east, north] = fitLayer.bounds;
      mapRef.current?.fitBounds(
        [
          [west, south],
          [east, north],
        ],
        { padding: 52, maxZoom: 15, duration: 0 },
      );
    }
  }, [fitLayer, ready]);

  return (
    <>
      <div className="gis-toolbar">
        <ActionButton
          type="button"
          className="button button--secondary"
          disabled={
            !ready ||
            (!points.features.length &&
              !overlay.some((layer) => layer.shapes.features.length))
          }
          onClick={() => {
            if (mapRef.current)
              fit(mapRef.current, {
                type: "FeatureCollection",
                features: [
                  ...points.features,
                  ...overlay.flatMap((layer) => layer.shapes.features),
                ],
              });
          }}
        >
          Вместить объекты
        </ActionButton>
        <ActionButton
          type="button"
          className="button button--secondary"
          disabled={!ready}
          onClick={() => {
            onArea(defaultBBox);
            initialFit.current = false;
          }}
        >
          Сбросить область
        </ActionButton>
        <span>
          {basemap
            ? basemap.name +
              " · локальный PMTiles" +
              (synthetic ? " · учебные объекты" : "")
            : "Координатная схема WGS84 · локальный режим"}
        </span>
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
  synthetic,
}: {
  endpoint: string;
  synthetic: boolean;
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
            category: fields.get("category"),
            infrastructure_types: String(fields.get("kinds") ?? "")
              .split(",")
              .map((item) => item.trim())
              .filter(Boolean),
            coverage_bounds: fields.get("coverage")
              ? String(fields.get("coverage")).split(",").map(Number)
              : null,
            complete_coverage: fields.has("complete"),
            synthetic,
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
      <summary>
        {synthetic
          ? "Импортировать синтетический GeoJSON"
          : "Импортировать допущенный локальный GeoJSON"}
      </summary>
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
            Категория слоя
            <select name="category" defaultValue="analytical">
              {Object.entries(layerCategories).map(([key, label]) => (
                <option value={key} key={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Дата наблюдения слоя
            <input name="observed" type="date" required={!synthetic} />
          </label>
        </div>
        <details className="expand">
          <summary>Покрытие инфраструктуры</summary>
          <div className="mapping-grid">
            <label className="field">
              Типы покрытия через запятую
              <input name="kinds" placeholder="metro, school, shop, water" />
            </label>
            <label className="field">
              Границы покрытия W,S,E,N
              <input name="coverage" maxLength={110} />
            </label>
          </div>
          <label className="checkbox-field">
            <input type="checkbox" name="complete" />
            Подтверждаю полноту заявленных типов внутри границ
          </label>
        </details>
        <label className="checkbox-field">
          <input name="allow" type="checkbox" required />
          {synthetic
            ? "Подтверждаю синтетическое происхождение и локальное использование"
            : "Подтверждаю документированный допуск к локальному использованию"}
        </label>
        <div>
          <ActionButton
            type="submit"
            className="button button--primary"
            disabled={busy}
          >
            {busy ? "Проверяем геометрию…" : "Импортировать слой"}
          </ActionButton>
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

function SpatialMap({
  shape,
  onCoordinate,
  onArea,
  basemap,
  synthetic,
  points,
  existing,
}: {
  shape: FeatureCollection<Geometry, { label: string; metric_color: string }>;
  onCoordinate: (point: Point) => void;
  onArea: (bbox: string) => void;
  basemap?: Basemap;
  synthetic?: boolean;
  points: Collection;
  existing: VisibleLayer[];
}) {
  const noop = useCallback(() => {}, []);
  const overlay = useMemo(
    (): VisibleLayer[] => [
      ...existing,
      {
        id: "selection",
        opacity: 0.75,
        shapes: {
          type: "FeatureCollection",
          features: shape.features.map((item) => ({
            ...item,
            properties: {
              ...item.properties,
              source_row: null,
              property_type: null,
              price: null,
              currency: null,
              area_m2: null,
              address: null,
              observed_at: null,
              source_reference: "",
              accuracy: "",
              spatial_status: "",
              geometry_version: 1,
            },
          })),
        },
      },
    ],
    [shape, existing],
  );
  return (
    <MapCanvas
      basemap={basemap}
      synthetic={synthetic}
      key={basemap?.id ?? "paper"}
      points={points}
      overlay={overlay}
      onArea={onArea}
      onCoordinate={onCoordinate}
      onSelect={noop}
    />
  );
}

function HeatmapMap({
  data,
  opacity,
  onSelect,
  onArea,
  basemap,
  synthetic,
}: {
  basemap?: Basemap;
  synthetic?: boolean;
  data: FeatureCollection<
    Geometry,
    { cell_id: string; label: string; metric_color: string }
  >;
  opacity: number;
  onSelect: (id: string) => void;
  onArea: (bbox: string) => void;
}) {
  const select = useCallback(
    (props: Props) => {
      if (props.cell_id) onSelect(props.cell_id);
    },
    [onSelect],
  );
  const layers = useMemo(
    () => [
      {
        id: "heatmap",
        opacity,
        shapes: {
          type: "FeatureCollection" as const,
          features: data.features.map((entry) => ({
            ...entry,
            properties: {
              ...entry.properties,
              source_row: null,
              property_type: null,
              price: null,
              currency: null,
              area_m2: null,
              address: null,
              observed_at: null,
              source_reference: "",
              accuracy: "",
              spatial_status: "",
              geometry_version: 1,
            },
          })),
        },
      },
    ],
    [data, opacity],
  );
  return (
    <MapCanvas
      basemap={basemap}
      synthetic={synthetic}
      key={basemap?.id ?? "paper"}
      points={empty}
      overlay={layers}
      onArea={onArea}
      onSelect={select}
    />
  );
}

export default function GisStudio({
  version,
  synthetic,
}: {
  version: string;
  synthetic: boolean;
}) {
  const endpoint = `/gis/v1/datasets/${encodeURIComponent(version)}`;
  const getMaps = useCallback(
    (signal: AbortSignal) =>
      request<{ items: Basemap[] }>("/basemaps", { signal }),
    [],
  );
  const mapCatalogue = useApi("basemaps", getMaps);
  const maps =
    mapCatalogue.state.phase === "ready" ? mapCatalogue.state.data.items : [];
  const [mapId, setMapId] = useState(
    () => new URLSearchParams(window.location.search).get("basemap") ?? "",
  );
  const basemap = maps.find((item) => item.id === mapId);
  const [mode, setMode] = useState<"map" | "heat" | "spatial">("map");
  const [heatBounds, setHeatBounds] = useState(defaultBBox);
  const [draftType, setDraftType] = useState<PropertyType | "">("");
  const [filters, setFilters] = useState("");
  const [bbox, setBBox] = useState(defaultBBox);
  const [selection, setSelection] = useState<Props>();
  const [layerIds, setLayerIds] = useState<string[]>([]);
  const [opacity, setOpacity] = useState<Record<string, number>>({});
  const [fitLayer, setFitLayer] = useState<{ bounds: Bounds }>();
  const [layerError, setLayerError] = useState<unknown>();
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
  const catalogue =
    layers.state.phase === "ready" ? layers.state.data.items : undefined;
  const allowed = layerIds.filter((id) =>
    catalogue?.some(
      (layer) => layer.id === id && layer.permission_status === "admitted",
    ),
  );
  const overlayIds = allowed.join(",");
  const loadLayers = useCallback(
    async (signal: AbortSignal) => {
      const ids = overlayIds ? overlayIds.split(",") : [];
      const documents = await Promise.all(
        ids.map((id) =>
          request<Collection>(
            endpoint + "/layers/" + id + "/features?" + query,
            { signal },
          ),
        ),
      );
      return documents.map((shapes, index) => ({ id: ids[index]!, shapes }));
    },
    [endpoint, overlayIds, query],
  );
  const overlays = useApi(overlayIds + ":" + query, loadLayers);
  const styles =
    overlays.state.phase === "ready"
      ? overlays.state.data
          .filter((layer) => allowed.includes(layer.id))
          .map((layer) => ({ ...layer, opacity: opacity[layer.id] ?? 0.75 }))
      : noOverlays;

  function moveLayer(id: string, direction: number) {
    setLayerIds((current) => {
      const index = current.indexOf(id);
      const ordered = [...current];
      const neighbor = ordered[index + direction];
      if (!neighbor) return current;
      ordered[index + direction] = id;
      ordered[index] = neighbor;
      return ordered;
    });
  }

  async function revokeLayer(layer: Layer) {
    if (
      !window.confirm(
        "Отозвать допуск слоя «" +
          layer.name +
          "» версии " +
          layer.version +
          "?",
      )
    )
      return;
    setLayerError(undefined);
    try {
      await request(endpoint + "/layers/" + layer.id + "/revoke", {
        method: "POST",
      });
      setLayerIds((current) => current.filter((id) => id !== layer.id));
      setSelection(undefined);
      layers.retry();
    } catch (error) {
      setLayerError(error);
    }
  }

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
      <div className="gis-toolbar">
        <ActionButton
          type="button"
          className="button button--secondary"
          aria-pressed={mode === "map"}
          onClick={() => setMode("map")}
        >
          Карта и слои
        </ActionButton>
        <ActionButton
          type="button"
          className="button button--secondary"
          aria-pressed={mode === "heat"}
          onClick={() => setMode("heat")}
        >
          Heatmap Studio
        </ActionButton>
        <ActionButton
          type="button"
          className="button button--secondary"
          aria-pressed={mode === "spatial"}
          onClick={() => setMode("spatial")}
        >
          Пространственный анализ
        </ActionButton>
      </div>
      {maps.length > 0 && (
        <div className="gis-toolbar">
          <label className="field">
            Картографическая основа
            <select
              value={basemap?.id ?? ""}
              onChange={(event) => setMapId(event.currentTarget.value)}
            >
              <option value="">Координатная схема</option>
              {maps.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          {basemap && (
            <details className="expand">
              <summary>Метаданные подложки</summary>
              <p>
                {basemap.version} · {basemap.license} ·{" "}
                {number.format(basemap.bytes)} байт · z{basemap.minzoom}–
                {basemap.maxzoom}
              </p>
              <p>SHA-256 {basemap.sha256}</p>
            </details>
          )}
        </div>
      )}
      {basemap && synthetic && (
        <p className="notice">
          Учебные объявления и кадастровые контуры имеют вымышленное
          происхождение. Подложка показывает реальную географию.
        </p>
      )}
      {mode === "spatial" ? (
        <SpatialStudio
          version={version}
          endpoint={endpoint}
          available={catalogue ?? []}
          view={bbox}
          renderMap={(shape, onCoordinate) => (
            <SpatialMap
              shape={shape}
              onCoordinate={onCoordinate}
              onArea={updateArea}
              basemap={basemap}
              synthetic={synthetic}
              points={response ?? empty}
              existing={styles}
            />
          )}
        />
      ) : mode === "heat" ? (
        <HeatmapStudio
          endpoint={endpoint}
          version={version}
          bbox={heatBounds}
          renderMap={(data, alpha, select) => (
            <HeatmapMap
              data={data}
              opacity={alpha}
              onSelect={select}
              onArea={setHeatBounds}
              basemap={basemap}
              synthetic={synthetic}
            />
          )}
        />
      ) : (
        <>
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
                    <option value="MultiPoint">Мультиточка</option>
                    <option value="LineString">Линия</option>
                    <option value="MultiLineString">Мультилиния</option>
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
                <ActionButton className="button button--primary" type="submit">
                  Применить фильтры
                </ActionButton>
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
                Приблизьте область, чтобы увидеть больше объявлений. Лимит
                выдачи — 500.
              </p>
            )}
            {response && (
              <MapCanvas
                points={response}
                overlay={styles}
                onArea={updateArea}
                onSelect={choose}
                fitLayer={fitLayer}
                basemap={basemap}
                synthetic={synthetic}
                key={basemap?.id ?? "paper"}
              />
            )}
            <ul className="gis-legend" aria-label="Легенда карты">
              {Object.entries(propertyLabels).map(([key, label]) => (
                <li key={key}>
                  <span
                    className="legend-swatch"
                    style={{
                      background:
                        propertySeries[key as PropertyType] === 0
                          ? "var(--viz-axis)"
                          : "var(--viz-category-" +
                            propertySeries[key as PropertyType] +
                            ")",
                      width: propertyRadius[key as PropertyType] * 2,
                      height: propertyRadius[key as PropertyType] * 2,
                    }}
                  />
                  {label}
                </li>
              ))}
              <li>
                Число в кластере показывает объявления. Контур выделяет
                выбранную запись.
              </li>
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
          <CadastralStudio
            endpoint={endpoint}
            key={selection?.source_row ?? "manual"}
            selected={selection?.source_row ?? null}
            show={(id) => {
              const layer = catalogue?.find(
                (item) =>
                  item.id === id && item.permission_status === "admitted",
              );
              if (!layer?.bounds) return;
              setLayerIds((current) =>
                current.includes(id) ? current : [...current.slice(-2), id],
              );
              setFitLayer({ bounds: layer.bounds });
              document
                .querySelector(".gis-map")
                ?.scrollIntoView({ block: "center" });
            }}
          />
          <Panel title="Слои версии">
            {layerError !== undefined && <ErrorNotice error={layerError} />}
            <DataView result={layers}>
              {({ items }) =>
                items.length ? (
                  <div className="gis-layer-list">
                    {[...items]
                      .sort(
                        (a, b) =>
                          layerIds.indexOf(b.id) - layerIds.indexOf(a.id),
                      )
                      .map((layer) => {
                        const index = layerIds.indexOf(layer.id);
                        const admitted = layer.permission_status === "admitted";
                        return (
                          <div key={layer.id}>
                            <label className="checkbox-field">
                              <input
                                type="checkbox"
                                checked={admitted && index >= 0}
                                disabled={
                                  !admitted ||
                                  (index < 0 && allowed.length >= 3)
                                }
                                onChange={(e) =>
                                  setLayerIds(
                                    e.currentTarget.checked
                                      ? [...allowed, layer.id]
                                      : allowed.filter((id) => id !== layer.id),
                                  )
                                }
                              />
                              {layer.name} · версия {layer.version}
                            </label>
                            <p>
                              {
                                layerCategories[
                                  layer.category as keyof typeof layerCategories
                                ]
                              }{" "}
                              · {admitted ? "Допущен" : "Допуск отозван"} ·{" "}
                              {layer.object_count} объектов
                            </p>
                            <div className="gis-toolbar">
                              <ActionButton
                                className="button button--secondary"
                                type="button"
                                disabled={!layer.bounds}
                                onClick={() =>
                                  layer.bounds &&
                                  setFitLayer({ bounds: layer.bounds })
                                }
                              >
                                К границам слоя
                              </ActionButton>
                              {admitted && index >= 0 && (
                                <>
                                  <label>
                                    Прозрачность{" "}
                                    <input
                                      type="range"
                                      min="0"
                                      max="1"
                                      step="0.05"
                                      value={opacity[layer.id] ?? 0.75}
                                      onChange={(e) =>
                                        setOpacity((current) => ({
                                          ...current,
                                          [layer.id]: e.target.valueAsNumber,
                                        }))
                                      }
                                    />
                                  </label>
                                  <ActionButton
                                    className="button button--secondary"
                                    type="button"
                                    disabled={index === allowed.length - 1}
                                    onClick={() => moveLayer(layer.id, 1)}
                                  >
                                    Выше
                                  </ActionButton>
                                  <ActionButton
                                    className="button button--secondary"
                                    type="button"
                                    disabled={index === 0}
                                    onClick={() => moveLayer(layer.id, -1)}
                                  >
                                    Ниже
                                  </ActionButton>
                                </>
                              )}
                            </div>
                            <details className="expand">
                              <summary>Метаданные слоя</summary>
                              <InfoList
                                items={[
                                  {
                                    label: "Источник",
                                    value: layer.source_reference,
                                  },
                                  {
                                    label: "Основание",
                                    value: layer.license_note,
                                  },
                                  {
                                    label: "Дата наблюдения",
                                    value: layer.observed_on ?? "Не указана",
                                  },
                                  {
                                    label: "CRS и геометрии",
                                    value: [
                                      layer.crs,
                                      ...layer.geometry_types,
                                    ].join(" · "),
                                  },
                                  {
                                    label: "Легенда слоя",
                                    value:
                                      "Зелёные контуры и линии, фиолетовые точки",
                                  },
                                  {
                                    label: "Проверка",
                                    value:
                                      layer.verification_status ===
                                      "geometry_validated"
                                        ? "Геометрия проверена"
                                        : "Требуется внешняя сверка",
                                  },
                                  {
                                    label: "SHA-256",
                                    value: layer.source_sha256,
                                  },
                                ]}
                              />
                              {admitted && (
                                <ActionButton
                                  type="button"
                                  className="button button--secondary"
                                  onClick={() => void revokeLayer(layer)}
                                >
                                  Отозвать допуск
                                </ActionButton>
                              )}
                            </details>
                          </div>
                        );
                      })}
                  </div>
                ) : (
                  <p className="notice">В выбранной версии пока нет слоёв.</p>
                )
              }
            </DataView>
            <LayerImport
              endpoint={endpoint}
              onImported={layers.retry}
              synthetic={synthetic}
            />
          </Panel>
        </>
      )}
    </div>
  );
}
