import { request, type PropertyType } from "./research";

export type Segment = Exclude<PropertyType, "unknown">;
export type Datum = string | number | boolean | null;
export type Definition = {
  id: string;
  version: number;
  name: string;
  unit: string | null;
  category: string;
  description: string;
  data_type: "number" | "text" | "boolean";
  property_types: Segment[];
  purpose: "predictor" | "description" | "target";
  expression?: string;
};
export type FeatureIndex = {
  id: string;
  property_type: Segment;
  dataset_version_id: string;
  name: string;
  rows: string;
};
type ColumnProfile = {
  valid: number;
  missing: number;
  unique: number;
  constant: boolean;
  min?: number;
  max?: number;
  mean?: number;
  median?: number;
  q1?: number;
  q3?: number;
  distribution?: { from?: number; to?: number; value?: Datum; count: number }[];
};
export type Quality = {
  rows: number;
  features: Record<string, ColumnProfile>;
  correlations: { left: string; right: string; pairs: number; r: number }[];
  duplicates: string[][];
  warnings: Record<string, number>;
  excluded: Record<string, number>;
  spatial_coverage: Record<string, number>;
};
export type Matrix = { items: Record<string, Datum>[]; quality: Quality };
export type Dataset = Matrix & {
  id: string;
  offset: number;
  recipe_sha256: string;
  export_allowed: boolean;
  manifest: { definitions: Definition[]; source_class: string };
};
export type Score = {
  mae: number;
  rmse: number;
  r2: number | null;
  medae: number;
  mape_pct: number | null;
};
export type Report = {
  rows: number;
  currency?: string;
  inertia?: number;
  silhouette?: number;
  split_id?: string;
  split_counts?: Record<string, number>;
  metrics?: Record<string, { model: Score; dummy: Score }>;
  points?: { x: number; y: number; cluster: number }[];
  predictions?: {
    row: number;
    partition: string;
    actual: number;
    prediction: number;
    residual: number;
  }[];
  profiles?: {
    cluster: number;
    count: number;
    features: Record<string, { mean?: number; mode?: string; valid: number }>;
  }[];
};
export type Job = {
  id: string;
  status: "queued" | "running" | "completed" | "failed" | "stopped";
  progress: number;
  error_code?: string;
  command: {
    algorithm: string;
    features: string[];
    seed: number;
    split: string;
  };
  result?: Report;
  test_metrics?: { model: Score; dummy: Score };
  split_id?: string;
  artifact_manifest?: { sha256: string };
  resource_usage?: { seconds: number; peak_rss_bytes: number; threads: number };
};

export const listFeatures = (signal: AbortSignal) =>
  request<{ items: FeatureIndex[] }>("/features/datasets", { signal });
export const loadCatalogue = (signal: AbortSignal) =>
  request<{ builtins: Definition[]; formulas: Definition[] }>(
    "/features/catalogue",
    { signal },
  );
export const datasetPath = (id: string) =>
  "/features/datasets/" + encodeURIComponent(id);
export const requestDataset = (id: string, offset = 0, save = false) =>
  request<Dataset>(
    datasetPath(id) +
      "?" +
      new URLSearchParams({ offset: String(offset), export: String(save) }),
  );
export const mlPath = "/ml/experiments";
export function send<T>(path: string, body?: object) {
  return request<T>(path, {
    method: "POST",
    ...(body
      ? {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {}),
  });
}
