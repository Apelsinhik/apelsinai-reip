import { request } from "./research";
import type { Datum, Segment } from "./feature-api";

export const mathPath = "/math";
export type ModelKind =
  | "formula"
  | "weighted_index"
  | "scoring"
  | "adjustment"
  | "scenario"
  | "comparative";
export type Parameter = {
  value: Datum;
  unit?: string | null;
  minimum?: number | null;
  maximum?: number | null;
};
export type Factor = {
  input: string;
  weight: number;
  direction: "benefit" | "cost";
  method: string;
  enabled: boolean;
  lower: number;
  upper: number;
  threshold: number;
  scale: number;
  steps: [number, number][];
  out_of_range: "clip" | "unknown";
};
export type Draft = {
  name: string;
  description: string;
  author: string;
  property_type: Segment;
  feature_dataset_id: string;
  model_type: ModelKind;
  purpose: string;
  result_type: string;
  output_unit: string | null;
  currency: string | null;
  missing: string;
  features: string[];
  expression: string | null;
  equal_weights: boolean;
  factors: Record<string, Factor>;
  parameters: Record<string, Parameter>;
  coefficients: Record<string, Parameter>;
  coefficient_order: string[];
  dependencies: Record<string, string>;
  constraints: Record<string, [number, number]>;
  imputation: Record<string, Datum>;
  categories: [number, string][];
  restrictions: string;
  training_experiment_id: string | null;
};
type ModelStatus =
  "draft" | "validated" | "calculated" | "reviewed" | "archived";
export type ModelIndex = {
  id: string;
  model_id: string;
  feature_dataset_id: string;
  version: number;
  created_at: string;
  status: ModelStatus;
  name: string;
  description: string;
  model_type: ModelKind;
  purpose: string;
  property_type: Segment;
};
export type ModelRecord = Omit<
  ModelIndex,
  "name" | "description" | "model_type" | "purpose" | "property_type"
> & {
  definition_sha256: string;
  definition: {
    node: { definition: Draft; basis: Record<string, unknown> };
    source_class: string;
    source_version: string;
    feature_versions: Record<string, number>;
    spatial_runs: { id: string }[];
    review_ids: unknown[];
  };
  events: {
    status: ModelStatus;
    author: string;
    note: string | null;
    created_at: string;
  }[];
};
export const overrideFields = [
  "parameters",
  "coefficients",
  "weights",
  "thresholds",
  "inputs",
  "normalised",
] as const;
export type Override = (typeof overrideFields)[number];
export type Changes = Record<Override, Record<string, Datum>>;
export type Scenario = {
  id: string;
  scenario_id: string;
  version: number;
  command: Changes & {
    name: string;
    description: string;
    kind: string;
    assumptions: string;
    limitations: string;
  };
  executions?: {
    id: string;
    status: Job["status"];
    calculated_at: string | null;
  }[];
};
export type Sweep = {
  field: Override;
  key: string;
  minimum: number;
  maximum: number;
  step: number;
};
export type Row = {
  source_row: number;
  value: Datum;
  coverage: number;
  contributions: Datum[][];
  issues: string[];
  baseline?: Datum;
  absolute?: number | null;
  relative_pct?: number | null;
  baseline_contributions?: Datum[][];
};
export type Stats = {
  rows: number;
  valid: number;
  missing: number;
  coverage: number;
  minimum: number | null;
  maximum: number | null;
  mean: number | null;
  median: number | null;
  distribution: { label: string; count: number }[];
  quality: Record<string, number>;
  example_contributions?: Datum[][];
};
export type Report = Stats & {
  alternative?: Stats;
  comparison?: {
    matched: number;
    changed: number;
    mean_delta: number | null;
    examples: Row[];
  };
  sensitivity?: {
    field: Override;
    key: string;
    minimum_delta: number | null;
    maximum_delta: number | null;
    effect: number | null;
    points: {
      input: number;
      value: number | null;
      absolute: number | null;
      relative_pct: number | null;
      matched: number;
    }[];
  }[];
};
export type Job = {
  id: string;
  status: "queued" | "running" | "completed" | "failed" | "stopped";
  progress: number;
  error_code?: string;
  export_allowed?: boolean;
  created_at?: string;
  command?: { alternative_id?: string; scenario_id?: string; sweeps?: Sweep[] };
  result?: {
    report: Report;
    manifest: { rows_sha256: string; feature_dataset_sha256: string };
  };
  resource_usage?: {
    seconds: number;
    peak_rss_bytes: number;
    child_cpu_seconds: number;
    input_and_compute_seconds: number;
  };
};
export type Preview = {
  items: Row[];
  quality: Stats;
  validation_ms: number;
  lineage: ModelRecord["definition"];
};

export const mathModels = (signal: AbortSignal) =>
  request<{ items: ModelIndex[] }>(mathPath + "/definitions", { signal });
export const modelPath = (id: string) =>
  mathPath + "/definitions/" + encodeURIComponent(id);
export const jobPath = (id: string) =>
  mathPath + "/executions/" + encodeURIComponent(id);
