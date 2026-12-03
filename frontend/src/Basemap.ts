import {
  addProtocol,
  setWorkerUrl,
  type StyleSpecification,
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

const canvas = {
  id: "paper",
  type: "background",
  paint: { "background-color": "#ebece4" },
} as const;
const textPaint = {
  "text-color": "#34434a",
  "text-halo-color": "#fffde8",
  "text-halo-width": 1.3,
};

export function mapStyle(map?: Basemap): StyleSpecification {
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
        paint: { "fill-color": "#d6e3c9" },
      },
      {
        id: "osm-land",
        type: "fill",
        source: "osm",
        "source-layer": "landuse",
        paint: { "fill-color": "#d5e3c8", "fill-opacity": 0.8 },
      },
      {
        id: "osm-water",
        type: "fill",
        source: "osm",
        "source-layer": "water",
        filter: ["==", ["geometry-type"], "Polygon"],
        paint: { "fill-color": "#a8cddd" },
      },
      {
        id: "osm-water-lines",
        type: "line",
        source: "osm",
        "source-layer": "water",
        filter: ["==", ["geometry-type"], "LineString"],
        paint: { "line-color": "#a8cddd", "line-width": 1 },
      },
      {
        id: "osm-buildings",
        type: "fill",
        source: "osm",
        "source-layer": "buildings",
        minzoom: 13,
        paint: { "fill-color": "#d2c5b2", "fill-outline-color": "#c4b6a1" },
      },
      {
        id: "osm-roads-edge",
        type: "line",
        source: "osm",
        "source-layer": "roads",
        minzoom: 10,
        paint: {
          "line-color": "#cec8b9",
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
          "line-color": "#fffdf6",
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
