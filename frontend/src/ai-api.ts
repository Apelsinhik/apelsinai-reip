import { request } from "./research";

export type Mode = "rules" | "enhanced";
export type RunStatus =
  "queued" | "running" | "stop_requested" | "completed" | "stopped" | "failed";
export type Decision = "accept" | "correct" | "reject" | "defer" | "verify";
export type ExternalSource = {
  reference: string;
  checked_on: string;
  evidence: string;
};
export type Value = string | number | boolean | Record<string, unknown>;
export type Span = { start: number; end: number; quote: string };

export type Candidate = {
  id: string;
  attribute: string;
  extracted_value: Value;
  normalized_value: Value;
  mechanisms: string[];
  validation_status: "reviewable" | "conflict" | "rejected";
  reason: string | null;
  conflict_reasons: string[];
  evidence_state:
    "extracted_candidate" | "evidence_validated" | "conflicting" | "rejected";
  review_state: string | null;
  evidence: Span[];
  reviews: {
    id: string;
    decision: Decision;
    reviewed_value: Value | null;
    note: string | null;
    external_source: ExternalSource | null;
    created_at: string;
  }[];
};

export type Target = {
  source_row: number;
  property_type: import("./research").PropertyType;
  description: string | null;
  original_values: Record<string, { raw: string; normalized: Value }>;
  status: "pending" | "processed" | "skipped" | "stopped" | "failed";
  error_code: string | null;
  missing_attributes: string[];
  llm_attempted: boolean;
  measurements: Record<string, number | null>;
  candidates: Candidate[];
};

export type History = {
  id: string;
  mode: Mode;
  status: RunStatus;
  created_at: string;
};

export type Run = History & {
  targets: Target[];
  error_code: string | null;
  llm_calls: number;
  finished_at: string | null;
};

const runPath = (id: string) => "/ai/runs/" + encodeURIComponent(id);

export const ai = {
  model(signal?: AbortSignal) {
    return request<{ model: string; status: "configured" | "missing" }>(
      "/ai/model",
      { signal },
    );
  },
  start(version: string, rows: number[], mode: Mode, key: string) {
    return request<{ id: string }>("/ai/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dataset_version_id: version,
        source_rows: rows,
        mode,
        request_key: key,
      }),
    });
  },
  run(id: string, signal?: AbortSignal) {
    return request<Run>(runPath(id), { signal });
  },
  stop(id: string) {
    return request(runPath(id) + "/stop", { method: "POST" });
  },
  history(version: string, row: number, signal?: AbortSignal) {
    return request<{ items: History[] }>(
      "/datasets/" +
        encodeURIComponent(version) +
        "/records/" +
        row +
        "/ai-runs",
      { signal },
    );
  },
  review(
    id: string,
    candidate: string,
    decision: Decision,
    note: string,
    value?: Value,
    source?: ExternalSource,
  ) {
    return request(
      runPath(id) + "/candidates/" + encodeURIComponent(candidate) + "/reviews",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          note: note || null,
          value,
          external_source: source,
        }),
      },
    );
  },
};
