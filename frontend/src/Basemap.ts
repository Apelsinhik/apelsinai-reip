import { analyticalColors } from "./analytic-theme";
import {
  addProtocol,
  setWorkerUrl,
  type StyleSpecification,
  type Map as LibreMap,
} from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { Protocol } from "pmtiles";

const protocol = new Protocol();
setWorkerUrl(workerUrl);
addProtocol("pmtiles", protocol.tile);
export type Basemap = {
  id: string;
  name: string;
  version: string;
  reference: string;
  license: string;
  sha256: string;
  bytes: number;
  bounds: [number, number, number, number];
  minzoom: number;
  maxzoom: number;
  sprites: boolean;
};

function tint(background: string, foreground: string, weight: number) {
  const rgb = (value: string) => {
    const hex = value.slice(1);
    return [0, 1, 2].map((i) =>
      parseInt(
        hex.length === 3 ? hex[i]!.repeat(2) : hex.slice(i * 2, i * 2 + 2),
        16,
      ),
    );
  };
  const base = rgb(background);
  const mixed = rgb(foreground).map((value, i) =>
    Math.round(base[i]! * (1 - weight) + value * weight),
  );
  return "rgb(" + mixed.join(",") + ")";
}

export function mapStyle(map?: Basemap): StyleSpecification {
  const theme = analyticalColors();
  const canvas = {
    id: "paper",
    type: "background",
    paint: { "background-color": theme.canvas },
  } as const;
  const textPaint = {
    "text-color": theme.legend,
    "text-halo-color": theme.canvas,
    "text-halo-width": 1.3,
  };
  if (!map) return { version: 8, sources: {}, layers: [canvas] };
  const path =
    window.location.origin +
    "/api/v1/research/basemaps/" +
    encodeURIComponent(map.id);
  const style: StyleSpecification = {
    version: 8,
    glyphs: path + "/glyphs/{fontstack}/{range}.pbf",
    sources: {
      osm: {
        type: "vector",
        url: "pmtiles://" + path + "/map.pmtiles",
        bounds: map.bounds,
        attribution:
          '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a> · <a href="https://protomaps.com" target="_blank" rel="noopener noreferrer">Protomaps</a>',
      },
    },
    layers: [
      canvas,
      {
        id: "osm-cover",
        type: "fill",
        source: "osm",
        "source-layer": "landcover",
        paint: { "fill-color": tint(theme.canvas, theme.positive, 0.18) },
      },
      {
        id: "osm-land",
        type: "fill",
        source: "osm",
        "source-layer": "landuse",
        paint: {
          "fill-color": tint(theme.canvas, theme.positive, 0.22),
          "fill-opacity": 0.8,
        },
      },
      {
        id: "osm-water",
        type: "fill",
        source: "osm",
        "source-layer": "water",
        filter: ["==", ["geometry-type"], "Polygon"],
        paint: { "fill-color": tint(theme.canvas, theme.comparison, 0.42) },
      },
      {
        id: "osm-water-lines",
        type: "line",
        source: "osm",
        "source-layer": "water",
        filter: ["==", ["geometry-type"], "LineString"],
        paint: {
          "line-color": tint(theme.canvas, theme.comparison, 0.42),
          "line-width": 1,
        },
      },
      {
        id: "osm-buildings",
        type: "fill",
        source: "osm",
        "source-layer": "buildings",
        minzoom: 13,
        paint: { "fill-color": theme.raised, "fill-outline-color": theme.grid },
      },
      {
        id: "osm-roads-edge",
        type: "line",
        source: "osm",
        "source-layer": "roads",
        minzoom: 10,
        paint: {
          "line-color": theme.grid,
          "line-width": [
            "interpolate",
            ["linear"],
            ["zoom"],
            10,
            1,
            15,
            4,
            18,
            10,
          ],
        },
      },
      {
        id: "osm-roads",
        type: "line",
        source: "osm",
        "source-layer": "roads",
        minzoom: 10,
        paint: {
          "line-color": tint(theme.surface, theme.axis, 0.12),
          "line-width": [
            "interpolate",
            ["linear"],
            ["zoom"],
            10,
            0.5,
            15,
            2.8,
            18,
            8,
          ],
        },
      },
      {
        id: "osm-streets",
        type: "symbol",
        source: "osm",
        "source-layer": "roads",
        minzoom: 13,
        layout: {
          "text-field": ["coalesce", ["get", "name:ru"], ["get", "name"]],
          "text-font": ["Noto Sans Regular"],
          "text-size": 11,
          "symbol-placement": "line",
          "text-max-angle": 40,
        },
        paint: textPaint,
      },
      {
        id: "osm-places",
        type: "symbol",
        source: "osm",
        "source-layer": "places",
        minzoom: 10,
        layout: {
          "text-field": ["coalesce", ["get", "name:ru"], ["get", "name"]],
          "text-font": ["Noto Sans Regular"],
          "text-size": ["interpolate", ["linear"], ["zoom"], 10, 12, 15, 16],
          "text-padding": 4,
        },
        paint: textPaint,
      },
    ],
  };
  if (map.sprites) style.sprite = path + "/sprites/light";
  return style;
}

export function applyBasemapTheme(view: LibreMap, basemap?: Basemap) {
  for (const layer of mapStyle(basemap).layers) {
    if ("paint" in layer && layer.paint && view.getLayer(layer.id)) {
      for (const [name, value] of Object.entries(layer.paint)) {
        view.setPaintProperty(
          layer.id,
          name as Parameters<LibreMap["setPaintProperty"]>[1],
          value,
        );
      }
    }
  }
}
