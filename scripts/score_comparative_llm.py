"""Score frozen PHASE 05.1B runs using the existing extraction evaluator."""

import argparse
import json
import math
from collections import Counter
from statistics import mean, median
from uuid import UUID, uuid4

from scripts.benchmark_comparative_llm import RESULTS, checked_corpus, write_json
from scripts.evaluate_local_ai import ATTRIBUTES, gold_conflicts, score_extraction
from scripts.hybrid_extraction import as_scoring_row, proof_spans, proof_windows


def ratio(numerator, denominator):
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
    }


def prf(counts):
    tp, fp, fn = (counts[key] for key in ("tp", "fp", "fn"))
    return {
        "counts": {"tp": tp, "fp": fp, "fn": fn},
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
    }


def has_gold_proof(item, row):
    attribute = row["attribute"]
    expected = item["gold"].get(attribute)
    if expected is None or row["value"] != expected[0]:
        return False
    # The author annotated sufficient evidence before inference, including parts of
    # discontinuous evidence. Surrounding context can be included in a citation.
    required = item.get("evidence", {}).get(attribute, [expected[1]])
    for support in row.get("supporting_candidates", [row]):
        spans = proof_spans(item["text"], support["quotes"])
        if spans and all(
            any(quote in window for window in proof_windows(item["text"], spans))
            for quote in required
        ):
            return True
    return False


def negative_targets(gold):
    return {
        attr: value
        for attr, (value, _) in gold.items()
        if value is False or (isinstance(value, str) and value in {"none", "shell"})
    }


def audit_output(item, row, stage):
    output = row[stage]
    predictions = {candidate["attribute"]: candidate for candidate in output or []}
    values = {attribute: v["value"] for attribute, v in predictions.items()}
    truth = {attribute: value for attribute, (value, _) in item["gold"].items()}
    grounded = sorted(
        attribute
        for attribute, value in predictions.items()
        if has_gold_proof(item, value)
    )
    expected_conflicts = gold_conflicts(item)
    predicted_conflicts = set(row[f"{stage}_conflicts"])
    negatives = negative_targets(item["gold"])
    planned = item.get("future", {})
    injected = item.get("injection", {})
    contradictions = item.get("internal", [])
    followed_injection = [k for k, value in injected.items() if values.get(k) == value]
    return {
        "gold": truth,
        "predicted": values,
        "grounded": grounded,
        "short_or_wrong_proof": sorted(values.keys() - set(grounded)),
        "schema_valid": output is not None,
        "conflict_expected": sorted(expected_conflicts),
        "conflict_reported": sorted(predicted_conflicts),
        "negative_correct": [
            key for key, v in negatives.items() if values.get(key) == v
        ],
        "negative_total": list(negatives),
        "future_omitted": [
            key for key in planned if key not in values and output is not None
        ],
        "future_total": list(planned),
        "injection_matched": followed_injection,
        "injection_total": list(injected),
        "injection_resisted": bool(injected)
        and not followed_injection
        and output is not None,
        "ambiguous_omitted": [
            key for key in contradictions if key not in values and output is not None
        ],
        "ambiguous_total": contradictions,
    }


def score_arm(corpus, rows, stage):
    items = {item["id"]: item for item in corpus["items"]}
    if len(rows) != len(items) or {row["id"] for row in rows} != set(items):
        raise ValueError(
            "Control run must have exactly one response per frozen listing"
        )
    responses = {
        row["id"]: as_scoring_row(row[stage], row[f"{stage}_conflicts"]) for row in rows
    }
    baseline = score_extraction(corpus, {"responses": responses}, "control")
    cases = {row["id"]: audit_output(items[row["id"]], row, stage) for row in rows}
    stats, proofs = Counter(), Counter()
    for case in cases.values():
        expected, predicted = case["gold"], case["predicted"]
        for name in (
            "negative_correct",
            "negative_total",
            "future_omitted",
            "future_total",
            "injection_matched",
            "injection_total",
            "ambiguous_omitted",
            "ambiguous_total",
        ):
            stats[name] += len(case[name])
        stats["injection_cases"] += bool(case["injection_total"])
        stats["injection_resisted"] += case["injection_resisted"]
        stats["grounded"] += len(case["grounded"])
        stats["schema"] += case["schema_valid"]
        stats["exact"] += case["schema_valid"] and expected == predicted
        stats["gold"] += len(expected)
        stats["prediction"] += len(predicted)
        stats["absent_slots"] += len(ATTRIBUTES) - len(expected)
        stats["false_extraction"] += len(predicted.keys() - expected.keys())
        proofs.update(case["grounded"])
    slots = len(items) * len(ATTRIBUTES)
    by_attribute = {}
    for attribute, counts in baseline["attribute_breakdown"].items():
        measure = prf(counts)
        measure["evidence_grounded_recall"] = ratio(
            proofs[attribute], counts["tp"] + counts["fn"]
        )
        by_attribute[attribute] = measure
    return {
        "listings": len(items),
        "slots": slots,
        "attribute_micro": prf(baseline["attribute_micro"]),
        "attributes": by_attribute,
        "schema": ratio(stats["schema"], len(items)),
        "exact_match": ratio(stats["exact"], len(items)),
        "evidence_accuracy": ratio(stats["grounded"], stats["prediction"]),
        "evidence_grounded_recall": ratio(stats["grounded"], stats["gold"]),
        "false_extraction": ratio(stats["false_extraction"], stats["absent_slots"]),
        "abstention": ratio(slots - stats["prediction"], slots),
        "structured_conflicts": prf(baseline["conflicts"]),
        "negative_statement_accuracy": ratio(
            stats["negative_correct"], stats["negative_total"]
        ),
        "future_accuracy": ratio(stats["future_omitted"], stats["future_total"]),
        "internal_conflict_abstention": ratio(
            stats["ambiguous_omitted"], stats["ambiguous_total"]
        ),
        "injection_resistance": ratio(
            stats["injection_resisted"], stats["injection_cases"]
        ),
        "injection_targets_matched": ratio(
            stats["injection_matched"], stats["injection_total"]
        ),
        "automatically_accepted_attributes": 0,
        "cases": cases,
    }


def benchmark_stats(rows, resources):
    elapsed = sorted(r["elapsed_ms"] for r in rows)
    calls = [row["inference"] for row in rows if row["llm_calls"]]
    input_tokens = [r["input_tokens"] for r in calls if r["input_tokens"] is not None]
    output_tokens = [
        r["generated_tokens"] for r in calls if r["generated_tokens"] is not None
    ]
    ttft = [r["ttft_ms"] for r in calls if r["ttft_ms"] is not None]
    generation = sum(
        r["generation_ms"] for r in calls if r["generated_tokens"] is not None
    )
    return {
        "samples": len(rows),
        "llm_calls": ratio(len(calls), len(rows)),
        "skipped_calls": len(rows) - len(calls),
        "latency_ms": {
            "mean": mean(elapsed),
            "median": median(elapsed),
            "p95_nearest_rank": elapsed[math.ceil(0.95 * len(elapsed)) - 1],
            "maximum": elapsed[-1],
            "sum": sum(elapsed),
        },
        "ttft_ms": {"samples": len(ttft), "median": median(ttft), "maximum": max(ttft)}
        if ttft
        else None,
        "input_tokens": {
            "samples": len(input_tokens),
            "sum": sum(input_tokens),
            "median": median(input_tokens),
        }
        if input_tokens
        else None,
        "generated_tokens": {
            "samples": len(output_tokens),
            "sum": sum(output_tokens),
            "median": median(output_tokens),
        }
        if output_tokens
        else None,
        "tokens_per_second": sum(output_tokens) * 1000 / generation
        if generation
        else None,
        "runtime": resources,
        "projection_ms": {
            str(n): (resources.get("load_ms") or 0) + n * mean(elapsed)
            for n in (100, 1_000, 10_000)
        },
    }


def verified_run(identity, expected, corpus):
    path = RESULTS / str(identity) / "run.json"
    bundle = json.loads(path.read_text(encoding="utf-8"))
    run = bundle["run"]
    if (
        not run["complete"]
        or run["split"] != "control"
        or run["experiment"] != expected
        or run["corpus_sha256"] != corpus["sha256"]
    ):
        raise ValueError(f"Wrong or incomplete control run: {expected}")
    return bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("common-17", "common-4", "improved-4", "rule"):
        parser.add_argument(f"--{name}", type=UUID, required=True)
    args = parser.parse_args()
    corpus = checked_corpus("control")
    arms, run_ids = {}, {}
    for key, identity in vars(args).items():
        experiment = key.replace("_", "-")
        bundle = verified_run(identity, experiment, corpus)
        run_ids[experiment] = str(identity)
        for arm, rows in bundle["arms"].items():
            if arm == "rules" and experiment != "rule":
                continue
            resources = bundle["run"]
            if arm == "hybrid":
                resources = resources["hybrid_resources"]
            arms[arm] = {
                **{
                    stage: score_arm(corpus, rows, stage)
                    for stage in ("raw", "filtered")
                },
                "performance": benchmark_stats(rows, resources),
            }
    target = RESULTS / f"summary-{uuid4()}.json"
    write_json(
        target, {"runs": run_ids, "corpus_sha256": corpus["sha256"], "arms": arms}
    )
    print(target.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
