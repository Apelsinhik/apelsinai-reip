"""Export synthetic inputs and score local-model results without network access."""

import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "tests" / "fixtures" / "ai" / "synthetic_listings.json"
Attribute = Literal[
    "building_material",
    "built_year",
    "ceiling_m",
    "renovation",
    "balcony",
    "elevator",
    "parking",
    "bathroom",
    "layout",
    "transport",
]
ATTRIBUTES = set(Attribute.__args__)
CHOICES = {
    "building_material": {"brick", "panel", "monolithic", "block", "wood"},
    "renovation": {"cosmetic", "capital", "designer", "none", "shell"},
    "balcony": {"balcony", "loggia", "none"},
    "parking": {"underground", "surface", "none"},
    "bathroom": {"separate", "combined"},
    "layout": {"studio", "separate_rooms", "adjacent_rooms", "kitchen_living_room"},
}


class Transport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    target: Literal["metro", "rail_station", "bus_stop"]
    minutes: int = Field(ge=1, le=180)
    mode: Literal["walk", "car", "bus"]


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    attribute: Attribute
    value: str | bool | int | float | Transport
    quote: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def consistent_value(self):
        value = self.value
        if self.attribute in CHOICES:
            valid = isinstance(value, str) and value in CHOICES[self.attribute]
        elif self.attribute == "built_year":
            valid = type(value) is int and 1700 <= value <= 2100
        elif self.attribute == "ceiling_m":
            valid = type(value) in (int, float) and 1.5 <= value <= 8
        elif self.attribute == "elevator":
            valid = type(value) is bool
        else:
            valid = isinstance(value, Transport)
        if not valid:
            raise ValueError("Value does not match the attribute")
        return self


class ExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    attributes: list[Extraction] = Field(max_length=10)
    conflicts: list[Attribute] = Field(max_length=10)

    @model_validator(mode="after")
    def unique_fields(self):
        names = {value.attribute for value in self.attributes}
        if (
            len(names) != len(self.attributes)
            or len(set(self.conflicts)) != len(self.conflicts)
            or set(self.conflicts) - names
        ):
            raise ValueError("Duplicate attributes or an unsupported conflict")
        return self


def load_corpus(path: Path = CORPUS) -> dict:
    data = path.read_bytes()
    corpus = json.loads(data)
    items = corpus["items"]
    identities = {item["id"]: item for item in items}
    groups = {
        split: {item["group"] for item in items if item["split"] == split}
        for split in ("dev", "control")
    }
    if len(identities) != len(items) or groups["dev"] & groups["control"]:
        raise ValueError("Duplicate item identifier or split leakage")
    for item in items:
        labels = []
        for attribute, (value, quote) in item["gold"].items():
            if item["text"].count(quote) != 1:
                raise ValueError(f"Non-unique evidence in {item['id']}")
            start = item["text"].index(quote)
            labels.append(
                {
                    "attribute": attribute,
                    "value": value,
                    "quote": quote,
                    "start": start,
                    "end": start + len(quote),
                }
            )
        output = {
            "attributes": [
                {k: row[k] for k in ("attribute", "value", "quote")} for row in labels
            ],
            "conflicts": sorted(gold_conflicts(item)),
        }
        ExtractionOutput.model_validate_json(json.dumps(output))
        item["spans"] = labels
    query_ids = [query["id"] for query in corpus["queries"]]
    if len(query_ids) != len(set(query_ids)) or set(query_ids) & identities.keys():
        raise ValueError("Duplicate query identifier")
    for query in corpus["queries"]:
        ids = set(query["relevant"]) | set(query["hard_negatives"])
        if (
            not query["relevant"]
            or set(query["relevant"]) & set(query["hard_negatives"])
            or any(identities[item]["split"] != "control" for item in ids)
        ):
            raise ValueError("Invalid retrieval labels")
        if query["task"] == "duplicate_candidates":
            anchor = identities[query["anchor"]]
            if (
                query["anchor"] in ids
                or anchor["split"] != "control"
                or any(
                    identities[key]["group"] != anchor["group"]
                    for key in query["relevant"]
                )
            ):
                raise ValueError("Invalid duplicate candidate labels")
    corpus["sha256"] = hashlib.sha256(data).hexdigest()
    return corpus


def gold_conflicts(item: dict) -> set[str]:
    structured = item.get("structured", {})
    return {
        key
        for key, (value, _) in item["gold"].items()
        if key in structured and structured[key] != value
    }


def fraction(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def prf(tp: int, fp: int, fn: int) -> dict:
    return {
        "precision": fraction(tp, tp + fp),
        "recall": fraction(tp, tp + fn),
        "f1": fraction(2 * tp, 2 * tp + fp + fn),
        "tp": tp,
        "fp": fp,
        "fn": fn,
    }


def runtime_summary(bundle: dict, rows: list[dict], *, embedding: bool = False) -> dict:
    run = bundle.get("run", {})
    elapsed = [row["elapsed_ms"] for row in rows if row.get("elapsed_ms") is not None]
    generated = [
        row
        for row in rows
        if row.get("generated_tokens") is not None and row.get("generation_ms", 0) > 0
    ]
    duration = sum(row["generation_ms"] for row in generated)
    return {
        "model": run.get("model"),
        "revision": run.get("revision"),
        "provider": run.get("provider"),
        "profile": run.get("profile"),
        "load_ms": run.get("load_ms"),
        "peak_rss_bytes": run.get("peak_rss_bytes"),
        "peak_vram_bytes": run.get("peak_vram_bytes"),
        "measurement_scope": run.get("measurement_scope"),
        "latency_median_ms": median(elapsed) if elapsed else None,
        "timed_samples": len(elapsed),
        "generated_tokens_per_second": sum(row["generated_tokens"] for row in generated)
        * 1000
        / duration
        if duration
        else None,
        "vectors_per_second": len(elapsed) * 1000 / sum(elapsed)
        if embedding and sum(elapsed)
        else None,
    }


def score_extraction(corpus: dict, bundle: dict, split: str) -> dict:
    items = [item for item in corpus["items"] if item["split"] == split]
    responses = bundle["responses"]
    if set(responses) - {item["id"] for item in items}:
        raise ValueError("Response bundle contains items outside the selected split")
    totals = Counter()
    counts = {attribute: Counter() for attribute in sorted(ATTRIBUTES)}
    for item in items:
        raw = responses.get(item["id"], {}).get("content")
        try:
            output = (
                ExtractionOutput.model_validate_json(raw)
                if isinstance(raw, str)
                else None
            )
        except ValidationError:
            output = None
        gold = {row["attribute"]: row for row in item["spans"]}
        expected_conflicts = gold_conflicts(item)
        predicted = (
            {row.attribute: row.model_dump() for row in output.attributes}
            if output
            else {}
        )
        predicted_conflicts = set(output.conflicts) if output else set()
        totals["schema"] += output is not None
        totals["predicted"] += len(predicted)
        totals["omitted"] += len(ATTRIBUTES) - len(predicted)
        totals["unknown"] += len(ATTRIBUTES) - len(gold)
        totals["false_extraction"] += len(predicted.keys() - gold.keys())
        expected_values = {key: row["value"] for key, row in gold.items()}
        totals["exact"] += (
            output is not None
            and {key: row["value"] for key, row in predicted.items()} == expected_values
        )
        totals["conflict_tp"] += len(expected_conflicts & predicted_conflicts)
        totals["conflict_fp"] += len(predicted_conflicts - expected_conflicts)
        totals["conflict_fn"] += len(expected_conflicts - predicted_conflicts)
        for key in gold.keys() | predicted.keys():
            correct = (
                key in gold
                and key in predicted
                and predicted[key]["value"] == gold[key]["value"]
            )
            counts[key]["tp"] += correct
            counts[key]["fp"] += key in predicted and not correct
            counts[key]["fn"] += key in gold and not correct
            if correct:
                quote = predicted[key]["quote"]
                totals["evidence"] += (
                    quote == gold[key]["quote"]
                    and item["text"][gold[key]["start"] : gold[key]["end"]] == quote
                )
    combined = sum(counts.values(), Counter())
    size = len(items)
    return {
        "split": split,
        "listings": size,
        "responses": len(responses),
        "corpus_sha256": corpus["sha256"],
        "attribute_micro": prf(combined["tp"], combined["fp"], combined["fn"]),
        "attribute_breakdown": {
            key: prf(value["tp"], value["fp"], value["fn"])
            for key, value in counts.items()
        },
        "exact_match": fraction(totals["exact"], size),
        "evidence_accuracy": fraction(totals["evidence"], totals["predicted"]),
        "schema_compliance": fraction(totals["schema"], size),
        "false_extraction_rate": fraction(
            totals["false_extraction"], totals["unknown"]
        ),
        "abstention_rate": fraction(totals["omitted"], size * len(ATTRIBUTES)),
        "conflicts": prf(
            totals["conflict_tp"], totals["conflict_fp"], totals["conflict_fn"]
        ),
        "runtime": runtime_summary(bundle, list(responses.values())),
    }


def normalize_vector(values: list[float], dimensions: int) -> tuple[float, ...]:
    if len(values) != dimensions or not all(
        type(value) in (float, int) and math.isfinite(value) for value in values
    ):
        raise ValueError("Non-finite vector or invalid embedding dimension")
    norm = math.hypot(*values)
    if not math.isfinite(norm) or norm == 0:
        raise ValueError("Invalid embedding norm")
    return tuple(value / norm for value in values)


def score_embeddings(corpus: dict, bundle: dict) -> dict:
    document_ids = {
        item["id"] for item in corpus["items"] if item["split"] == "control"
    }
    queries = corpus["queries"]
    expected = document_ids | {
        query["id"] for query in queries if "anchor" not in query
    }
    data = bundle["vectors"]
    if data.keys() != expected or not 1 <= bundle["dimension"] <= 4096:
        raise ValueError(
            "The fixed control corpus requires every document and natural language query vector"
        )
    vectors = {
        key: normalize_vector(row["values"], bundle["dimension"])
        for key, row in data.items()
    }
    results = []
    start = perf_counter()
    for query in queries:
        anchor = query.get("anchor")
        source = vectors[anchor or query["id"]]
        scores = {
            key: math.fsum(x * y for x, y in zip(source, vectors[key], strict=True))
            for key in document_ids
            if key != anchor
        }
        ranked = sorted(scores, key=lambda key: (-scores[key], key))
        relevant = set(query["relevant"])
        rank = next((i for i, item in enumerate(ranked, 1) if item in relevant), None)
        metrics = {"mrr": 1 / rank if rank else 0.0}
        for k in (1, 3, 5):
            hits = len(relevant.intersection(ranked[:k]))
            metrics[f"precision@{k}"] = hits / k
            metrics[f"recall@{k}"] = hits / len(relevant)
        metrics["hard_negative@3"] = float(
            bool(set(query["hard_negatives"]) & set(ranked[:3]))
        )
        results.append(
            {
                "task": query["task"],
                "query": query["id"],
                "ranking": ranked,
                "metrics": metrics,
            }
        )
    elapsed = perf_counter() - start
    grouped = {}
    for task in sorted({row["task"] for row in results}):
        group = [row["metrics"] for row in results if row["task"] == task]
        grouped[task] = {
            "queries": len(group),
            **{key: sum(row[key] for row in group) / len(group) for key in group[0]},
        }
    return {
        "corpus_sha256": corpus["sha256"],
        "dimension": bundle["dimension"],
        "tasks": grouped,
        "queries": results,
        "exact_search_ms": round(elapsed * 1000, 3),
        "runtime": runtime_summary(bundle, list(data.values()), embedding=True),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "validate-corpus",
            "schema",
            "extraction-inputs",
            "embedding-inputs",
            "score-extraction",
            "score-embeddings",
        ),
    )
    parser.add_argument("--split", choices=("dev", "control"), default="control")
    parser.add_argument("--results", type=Path)
    args = parser.parse_args()
    corpus = load_corpus()
    if args.action == "schema":
        result = {
            "json_schema": ExtractionOutput.model_json_schema(),
            "value_enums": {name: sorted(values) for name, values in CHOICES.items()},
        }
    elif args.action == "validate-corpus":
        result = {
            "sha256": corpus["sha256"],
            "splits": dict(Counter(item["split"] for item in corpus["items"])),
            "queries": len(corpus["queries"]),
        }
    elif args.action == "extraction-inputs":
        result = [
            {
                "id": row["id"],
                "text": row["text"],
                "structured": row.get("structured", {}),
            }
            for row in corpus["items"]
            if row["split"] == args.split
        ]
    elif args.action == "embedding-inputs":
        result = {
            "documents": {
                row["id"]: row["text"]
                for row in corpus["items"]
                if row["split"] == "control"
            },
            "queries": {
                row["id"]: row["text"] for row in corpus["queries"] if "text" in row
            },
        }
    else:
        if args.results is None:
            parser.error("A local --results file is required for scoring")
        bundle = json.loads(args.results.read_text(encoding="utf-8-sig"))
        result = (
            score_extraction(corpus, bundle, args.split)
            if args.action == "score-extraction"
            else score_embeddings(corpus, bundle)
        )
    print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
