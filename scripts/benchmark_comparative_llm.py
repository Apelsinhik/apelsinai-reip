"""Run the frozen PHASE 05.1B local CPU comparisons on authored synthetic inputs."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import psutil
from pydantic import ValidationError

from backend.reip.config import PROJECT_ROOT
from backend.reip.local_llm import (
    QWEN_4,
    QWEN_17,
    RESEARCH_RSS_LIMIT,
    LocalInferenceError,
    LocalLlamaProvider,
    Profile,
    approved_files,
    artifact_digest,
)
from backend.reip.storage import ArtifactStore
from scripts.benchmark_local_llm import (
    SLOT_ORDER,
    constrain_quotes,
    decoding_schema,
    prompt_text,
    scoring_response,
    write_json,
)
from scripts.evaluate_local_ai import ExtractionOutput, load_corpus
from scripts.hybrid_extraction import (
    WORDS,
    merge,
    read_slots,
    routing_reason,
    rule_output,
    sentences,
    structured_conflicts,
    text_candidates,
    validate_candidate,
)
from scripts.validate_llm_evidence import validate_response

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "ai"
FROZEN = FIXTURES / "phase_051b_freeze.json"
RESULTS = PROJECT_ROOT / "data" / "ai-benchmarks" / "phase-051b"
PROFILE = Profile(
    context=1536, timeout_seconds=90, batch=256, microbatch=128, repack=False
)
MODEL_BY_KEY = {"1.7b": QWEN_17, "4b": QWEN_4}
DEV_SMOKE = ("B-D02", "B-D04", "B-D07", "B-D08", "B-D25")
EXPERIMENTS = ("common-17", "common-4", "improved-4", "rule")


def digest(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def schema_digest(schema: dict) -> str:
    return digest(json.dumps(schema, sort_keys=True))


def checked_corpus(split: str) -> dict:
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    path = FIXTURES / f"phase_051b_{split}.json"
    corpus = load_corpus(path)
    if corpus["sha256"] != frozen["corpora"][split]:
        raise ValueError(f"The frozen {split} corpus digest differs")
    if any(item["split"] != split for item in corpus["items"]):
        raise ValueError(f"Unexpected split in {split} corpus")
    return corpus


def improved_schema(description: str) -> dict:
    allowed = set()
    for sentence in sentences(description):
        words = list(WORDS.finditer(sentence))
        if len(sentence) <= 300:
            allowed.add(sentence)
        for i, start in enumerate(words):
            for end in words[i + 1 : i + 11]:
                quote = sentence[start.start() : end.end()].strip(" .,;:!?«»")
                if 0 < len(quote) <= 300:
                    allowed.add(quote)
    fields = decoding_schema("v5")["properties"]
    for name in SLOT_ORDER:
        slot = fields[name]["anyOf"][0]
        slot["properties"].pop("quote")
        slot["properties"]["evidence"] = {
            "type": "array",
            "minItems": 1,
            "maxItems": 2,
            "items": {"type": "string", "enum": sorted(allowed)},
        }
        slot["required"] = ["value", "evidence"]
    fields.pop("conflicts")
    return {
        "type": "object",
        "properties": fields,
        "required": list(SLOT_ORDER),
        "additionalProperties": False,
    }


def pack(item, raw, filtered, raw_conflicts, filtered_conflicts, elapsed_ms, **details):
    return {
        "raw": raw,
        "filtered": filtered,
        "raw_conflicts": raw_conflicts,
        "filtered_conflicts": filtered_conflicts,
        "elapsed_ms": elapsed_ms,
        "id": item["id"],
        **details,
    }


def unpack_scoring(row, source) -> tuple[list[dict] | None, list[str]]:
    try:
        model = ExtractionOutput.model_validate_json(row["content"])
    except (ValidationError, TypeError):
        return None, []
    result = [
        {
            "attribute": attr.attribute,
            "value": attr.model_dump()["value"],
            "quotes": [attr.quote],
            "sources": [source],
        }
        for attr in model.attributes
    ]
    return result, model.conflicts


def common_case(item: dict, provider: LocalLlamaProvider, prompt: str) -> dict:
    begin = perf_counter()
    schema = constrain_quotes(decoding_schema("v5"), item["text"])
    reply = provider.extract(prompt, item["text"], item.get("structured", {}), schema)
    reply["case_schema_sha256"] = schema_digest(schema)
    adapted = scoring_response(reply, "v5")
    raw, raw_conflicts = unpack_scoring(adapted, "llm")
    checked, audit = validate_response(item, adapted)
    filtered, filtered_conflicts = unpack_scoring(checked, "llm")
    return pack(
        item,
        raw,
        filtered,
        raw_conflicts,
        filtered_conflicts,
        (perf_counter() - begin) * 1000,
        inference=reply,
        audit=audit,
        llm_calls=1,
    )


def apply_gate(text, candidates, facts, internal):
    if candidates is None:
        return None, []
    audit = [validate_candidate(text, row, facts, internal) for row in candidates]
    return [
        row for row in audit if row["status"] == "candidate_for_human_review"
    ], audit


def rules_case(item):
    begin = perf_counter()
    facts = text_candidates(item["text"])
    raw, internal = rule_output(facts)
    filtered, audit = apply_gate(item["text"], raw, facts, internal)
    elapsed = (perf_counter() - begin) * 1000
    row = pack(
        item,
        raw,
        filtered,
        structured_conflicts(raw, item.get("structured", {})),
        structured_conflicts(filtered, item.get("structured", {})),
        elapsed,
        internal_conflicts=internal,
        audit=audit,
        llm_calls=0,
    )
    return row, facts


def llm_v6_case(item, provider, prompt, facts, internal):
    begin = perf_counter()
    schema = improved_schema(item["text"])
    reply = provider.extract(prompt, item["text"], None, schema)
    reply["case_schema_sha256"] = schema_digest(schema)
    raw = read_slots(reply["content"], SLOT_ORDER)
    filtered, audit = apply_gate(item["text"], raw, facts, internal)
    return pack(
        item,
        raw,
        filtered,
        structured_conflicts(raw or [], item.get("structured", {})),
        structured_conflicts(filtered or [], item.get("structured", {})),
        (perf_counter() - begin) * 1000,
        internal_conflicts=internal,
        inference=reply,
        audit=audit,
        llm_calls=1,
    )


def hybrid_case(item, rules, routed_llm, reason, routing_ms):
    begin = perf_counter()
    llm_raw = routed_llm["raw"] if routed_llm else []
    llm_filtered = routed_llm["filtered"] if routed_llm else []
    raw, raw_disputes = merge(rules["raw"], llm_raw or [])
    filtered, filtered_disputes = merge(rules["filtered"], llm_filtered or [])
    if routed_llm and llm_raw is None:
        # Retain the rules on model output failure. The failure stays visible in the model arm.
        llm_state = "schema_error_rule_fallback"
    else:
        llm_state = "used" if routed_llm else "skipped"
    elapsed = rules["elapsed_ms"] + routing_ms + (perf_counter() - begin) * 1000
    if routed_llm:
        elapsed += routed_llm["elapsed_ms"]
    return pack(
        item,
        raw,
        filtered,
        structured_conflicts(raw, item.get("structured", {})),
        structured_conflicts(filtered, item.get("structured", {})),
        elapsed,
        routing=reason,
        llm_state=llm_state,
        llm_calls=int(routed_llm is not None),
        inference=routed_llm["inference"] if routed_llm else None,
        raw_disputes=raw_disputes,
        filtered_disputes=filtered_disputes,
        internal_conflicts=rules["internal_conflicts"],
    )


def freeze_profile(experiment: str) -> dict:
    version = "v6" if experiment in {"improved-4", "rule"} else "v5"
    files = [
        Path(__file__),
        PROJECT_ROOT / "scripts/benchmark_local_llm.py",
        PROJECT_ROOT / "scripts/evaluate_local_ai.py",
        PROJECT_ROOT / "scripts/validate_llm_evidence.py",
        PROJECT_ROOT / "scripts/hybrid_extraction.py",
        PROJECT_ROOT / "backend/reip/local_llm.py",
    ]
    return {
        "prompt": version,
        "prompt_sha256": digest(prompt_text(version)),
        "settings": {**PROFILE.settings(), "rss_limit_bytes": RESEARCH_RSS_LIMIT},
        "sources": {file.name: artifact_digest(file) for file in files},
    }


def confirm_calibration(run_id: UUID | None, experiment: str, profile: dict):
    if run_id is None:
        raise ValueError("Provide a completed dev calibration before control")
    path = RESULTS / str(run_id) / "run.json"
    run = json.loads(path.read_text(encoding="utf-8"))["run"]
    if (
        not run["complete"]
        or run["split"] != "dev"
        or run["experiment"] != experiment
        or run["freeze"] != profile
    ):
        raise ValueError("Calibration is incomplete or has a different frozen profile")


def _track(stream, arm, row):
    stream.write(
        json.dumps({"arm": arm, **row}, ensure_ascii=False, allow_nan=False) + "\n"
    )
    stream.flush()
    print(f"{arm} {row['id']} {row['elapsed_ms']:.0f} ms", flush=True)


def _rules_benchmark(items, arms, events, run):
    process = psutil.Process()
    rss = process.memory_info().rss
    ram = psutil.virtual_memory().available
    begin = perf_counter()
    cpu_start = sum(process.cpu_times()[:2])
    arms["rules"] = []
    for item in items:
        row, _ = rules_case(item)
        arms["rules"].append(row)
        rss = max(rss, process.memory_info().rss)
        ram = min(ram, psutil.virtual_memory().available)
        _track(events, "rules", row)
    duration = perf_counter() - begin
    cpu_seconds = sum(process.cpu_times()[:2]) - cpu_start
    run.update(
        load_ms=None,
        peak_rss_bytes=rss,
        min_available_ram_bytes=ram,
        mean_ai_cpu_percent=100 * cpu_seconds / duration / (psutil.cpu_count() or 1),
        measurement_scope="Python rules benchmark process; RSS and RAM sampled per listing; CPU mean of phase",
    )


def run_experiment(experiment, items, directory, bundle):
    artifact = MODEL_BY_KEY["1.7b" if experiment == "common-17" else "4b"]
    prompt = prompt_text(bundle["run"]["freeze"]["prompt"])
    arms = bundle["arms"]
    with (directory / "cases.jsonl").open("x", encoding="utf-8") as events:
        if experiment == "rule":
            _rules_benchmark(items, arms, events, bundle["run"])
            return
        executable, model = approved_files(artifact)
        provider = LocalLlamaProvider(
            executable,
            model,
            PROFILE,
            directory / "llama.log",
            artifact=artifact,
            rss_limit_bytes=RESEARCH_RSS_LIMIT,
        )
        try:
            with ArtifactStore(PROJECT_ROOT / "data")._exclusive(), provider:
                if experiment.startswith("common"):
                    arms[experiment] = []
                    for item in items:
                        row = common_case(item, provider, prompt)
                        arms[experiment].append(row)
                        _track(events, experiment, row)
                else:
                    bundle["run"]["hybrid_resources"] = _run_improved(
                        items, provider, prompt, arms, events
                    )
        finally:
            bundle["run"].update(provider.measurements())


def _run_improved(items, provider, prompt, arms, events):
    # Run exactly the calls made by Hybrid first. Complete the skipped cases in the
    # same loaded runtime for the full LLM comparator, without repeating routed calls.
    leftovers = []
    arms.update(rules=[], hybrid=[], **{"improved-4": []})
    for item in items:
        rule, facts = rules_case(item)
        arms["rules"].append(rule)
        _track(events, "rules", rule)
        begin = perf_counter()
        reason = routing_reason(
            item["text"], rule["filtered"], rule["internal_conflicts"]
        )
        routing_ms = (perf_counter() - begin) * 1000
        llm = None
        if reason:
            llm = llm_v6_case(item, provider, prompt, facts, rule["internal_conflicts"])
            arms["improved-4"].append(llm)
            _track(events, "improved-4", llm)
        else:
            leftovers.append((item, facts, rule["internal_conflicts"]))
        hybrid = hybrid_case(item, rule, llm, reason, routing_ms)
        arms["hybrid"].append(hybrid)
        _track(events, "hybrid", hybrid)
    hybrid_resources = provider.measurements()
    for item, facts, internal in leftovers:
        row = llm_v6_case(item, provider, prompt, facts, internal)
        arms["improved-4"].append(row)
        _track(events, "improved-4", row)
    return hybrid_resources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=EXPERIMENTS)
    parser.add_argument("--split", choices=("dev", "control"), required=True)
    parser.add_argument("--calibration", type=UUID)
    args = parser.parse_args()
    corpus = checked_corpus(args.split)
    profile = freeze_profile(args.experiment)
    if args.split == "control" and args.experiment != "rule":
        confirm_calibration(args.calibration, args.experiment, profile)
    items = corpus["items"]
    if args.split == "dev" and args.experiment != "rule":
        items = [item for item in items if item["id"] in DEV_SMOKE]
    directory = RESULTS / str(uuid4())
    directory.mkdir(parents=True)
    bundle = {
        "run": {
            "experiment": args.experiment,
            "split": args.split,
            "case_count": len(items),
            "corpus_sha256": corpus["sha256"],
            "freeze": profile,
            "complete": False,
            "calibration": str(args.calibration) if args.calibration else None,
        },
        "arms": {},
    }
    print(f"05.1B {args.experiment} {args.split}: {directory.name}", flush=True)
    try:
        run_experiment(args.experiment, items, directory, bundle)
        bundle["run"]["complete"] = True
    except (LocalInferenceError, OSError) as exc:
        bundle["run"]["failure"] = str(exc)
        print(f"Stopped: {exc}", flush=True)
    finally:
        write_json(directory / "run.json", bundle)
    return 0 if bundle["run"]["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
