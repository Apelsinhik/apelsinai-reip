export type PrintValue =
  | string
  | number
  | boolean
  | null
  | PrintValue[]
  | { [key: string]: PrintValue };
export type PrintObject = { [key: string]: PrintValue };

export interface PrintSection {
  key: string;
  title: string;
  status: string;
  data: PrintValue;
}

export interface PrintSource {
  id: string;
  definition_id: string;
  version: number;
  created_at: string;
  sha256: string;
  document: {
    title: string;
    kind: string;
    as_of: string;
    identity?: PrintObject;
    sections: PrintSection[];
    parameters: PrintObject;
    limitations: string[];
  };
  manifest: PrintValue;
}

export type PassportProfile = "executive" | "full" | "custom";
export type Presentation = { profile: PassportProfile; sections: string[] };

export const profileTitles: Record<PassportProfile, string> = {
  executive: "Краткий паспорт",
  full: "Полный аналитический паспорт",
  custom: "Пользовательский паспорт",
};

const essentials = new Set([
  "profile",
  "quality",
  "ai",
  "cadastral",
  "gis",
  "market_history",
  "ml",
  "math",
  "limitations",
]);

export function presentationSections(
  source: PrintSource,
  { profile, sections }: Presentation,
) {
  const canonical = source.document.sections;
  if (source.document.kind !== "passport" || profile === "full")
    return canonical;
  if (profile === "executive")
    return canonical.filter((part) => essentials.has(part.key));
  return canonical.filter(
    (part) => part.key === "limitations" || sections.includes(part.key),
  );
}

export function record(value: PrintValue | undefined): PrintObject {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value
    : {};
}

export function list(value: PrintValue | undefined): PrintValue[] {
  return Array.isArray(value) ? value : [];
}

function pluck(input: PrintValue | undefined, keys: string[]): PrintObject {
  const from = record(input);
  return Object.fromEntries(
    keys.flatMap((key) =>
      Object.hasOwn(from, key) && from[key] !== undefined
        ? [[key, from[key]]]
        : [],
    ),
  );
}

export function executiveData(part: PrintSection): PrintValue {
  const { data } = part;
  if (data === null) return null;
  const body = record(data);
  switch (part.key) {
    case "profile":
      return {
        ...pluck(data, [
          "type",
          "regions",
          "region",
          "locality",
          "address",
          "rooms",
          "area_m2",
          "offer_price",
          "currency",
          "offer_per_m2",
          "offer_per_sotka",
          "offer_scope",
        ]),
        attributes: Object.fromEntries(
          Object.entries(record(body.attributes)).map(([key, value]) => [
            key,
            pluck(value, ["value", "unit", "raw_unit"]),
          ]),
        ),
      };
    case "quality":
      return pluck(data, [
        "admission",
        "disposition",
        "observed_at",
        "published_at",
        "issues",
      ]);
    case "ai": {
      const candidates = list(data).flatMap((run) =>
        list(record(run).candidates),
      );
      const selected = candidates.filter((value) =>
        ["operator_selected", "externally_verified"].includes(
          String(record(value).review_state),
        ),
      );
      return {
        candidate_count: candidates.length,
        samples: (selected.length ? selected : candidates)
          .slice(0, 3)
          .map((candidate) => ({
            ...pluck(candidate, [
              "attribute",
              "mechanisms",
              "normalized_value",
              "evidence_state",
              "review_state",
              "validation_status",
            ]),
            evidence: list(record(candidate).evidence).slice(0, 1),
            conflicts: list(record(candidate).conflict_reasons),
          })),
      };
    }
    case "gis":
      return {
        ...pluck(data, ["coordinates", "accuracy", "spatial_status"]),
        saved_runs: list(body.saved_runs)
          .slice(0, 2)
          .map((run) => pluck(run, ["run_id", "method_version", "radius_m"])),
      };
    case "market_history":
      return {
        ...pluck(data, ["status", "duration_days", "method"]),
        observation_count: list(body.observations).length,
        price_history: list(body.price_history).map((row) =>
          pluck(row, [
            "currency",
            "first",
            "last",
            "changes",
            "absolute_change",
            "relative_change",
          ]),
        ),
      };
    case "ml":
      return list(data)
        .slice(0, 2)
        .map((run) => {
          const test = record(record(record(run).metrics).test);
          return {
            ...pluck(run, ["id", "market_validation", "listing_prediction"]),
            algorithm: record(record(run).parameters).algorithm ?? null,
            model_metrics: pluck(test.model, ["mae", "r2"]),
            baseline_metrics: pluck(test.dummy, ["mae", "r2"]),
          };
        });
    case "math":
      return list(data)
        .slice(0, 2)
        .map((run) => ({
          ...pluck(run, ["id"]),
          items: list(record(run).items)
            .slice(0, 2)
            .map((row) =>
              pluck(row, [
                "source_row",
                "baseline",
                "value",
                "absolute",
                "relative_pct",
                "coverage",
                "issues",
              ]),
            ),
        }));
    default:
      return data;
  }
}
