"""Run a gated synthetic benchmark using the single approved local CPU model."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from uuid import UUID, uuid4

from backend.reip.config import PROJECT_ROOT
from backend.reip.local_llm import (
    LocalInferenceError,
    LocalLlamaProvider,
    Profile,
    approved_files,
)
from backend.reip.storage import ArtifactStore
from scripts.evaluate_local_ai import (
    ATTRIBUTES,
    CHOICES,
    ExtractionOutput,
    Transport,
    load_corpus,
    score_extraction,
)
from scripts.validate_llm_evidence import validate_response

RESULTS = PROJECT_ROOT / "data" / "ai-benchmarks" / "phase-051"
SMOKE_IDS = ("D01", "D02", "D06")
SLOT_ORDER = (
    "elevator",
    "balcony",
    "parking",
    "building_material",
    "built_year",
    "ceiling_m",
    "renovation",
    "bathroom",
    "layout",
    "transport",
)
QUOTE_SPANS = re.compile(r"[^\s]+")


def write_json(path: Path, value: dict) -> None:
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )


def prompt_text(version: str) -> str:
    if re.fullmatch(r"v[1-9][0-9]*", version) is None:
        raise ValueError("Expected a registered prompt version")
    return (
        PROJECT_ROOT
        / "docs"
        / "05_ai_ml"
        / "prompts"
        / f"reip-extraction-{version}.txt"
    ).read_text(encoding="utf-8")


def decoding_schema(version: str) -> dict:
    if version == "v1":
        return ExtractionOutput.model_json_schema()
    values = {
        name: {"type": "string", "enum": sorted(choices)}
        for name, choices in CHOICES.items()
    }
    values.update(
        built_year={"type": "integer"},
        ceiling_m={"type": "number"},
        elevator={"type": "boolean"},
        transport=Transport.model_json_schema(),
    )
    conflicts = {
        "type": "array",
        "items": {"type": "string", "enum": sorted(ATTRIBUTES)},
        "maxItems": 10,
    }
    if version in {"v4", "v5"}:
        fields = {
            name: {
                "anyOf": [
                    {
                        "type": "object",
                        "properties": {
                            "value": values[name],
                            "quote": {"type": "string"},
                        },
                        "required": ["value", "quote"],
                        "additionalProperties": False,
                    },
                    {"type": "null"},
                ]
            }
            for name in SLOT_ORDER
        }
        fields["conflicts"] = conflicts
        return {
            "type": "object",
            "properties": fields,
            "required": list(fields),
            "additionalProperties": False,
        }
    alternatives = [
        {
            "type": "object",
            "properties": {
                "attribute": {"const": name},
                "value": values[name],
                "quote": {"type": "string"},
            },
            "required": ["attribute", "value", "quote"],
            "additionalProperties": False,
        }
        for name in sorted(ATTRIBUTES)
    ]
    return {
        "type": "object",
        "properties": {
            "attributes": {
                "type": "array",
                "items": {"anyOf": alternatives},
                "maxItems": 10,
            },
            "conflicts": conflicts,
        },
        "required": ["attributes", "conflicts"],
        "additionalProperties": False,
    }


def constrain_quotes(schema: dict, description: str) -> dict:
    # Exact word spans only. This constrains spelling without deciding what the span means.
    quotes = set()
    for clause in re.split(r"[.!?;](?=\s|$)|,(?=\s)|\n", description):
        words = list(QUOTE_SPANS.finditer(clause))
        for i, first in enumerate(words):
            for last in words[i : i + 12]:
                if last.end() - first.start() <= 300:
                    quotes.add(clause[first.start() : last.end()])
    if not quotes:
        raise ValueError(
            "Expected synthetic description with at least one evidence span"
        )
    properties = dict(schema["properties"])
    for name in SLOT_ORDER:
        object_schema, null_schema = properties[name]["anyOf"]
        fields = {
            **object_schema["properties"],
            "quote": {"type": "string", "enum": sorted(quotes)},
        }
        properties[name] = {
            "anyOf": [{**object_schema, "properties": fields}, null_schema]
        }
    return {**schema, "properties": properties}


def prior_run(identity: UUID, stage: str, corpus_sha: str) -> dict:
    result = json.loads(
        (RESULTS / str(identity) / "raw.json").read_text(encoding="utf-8")
    )
    run = result["run"]
    if (
        run["stage"] != stage
        or run["corpus_sha256"] != corpus_sha
        or not run.get("complete")
    ):
        raise ValueError(
            "Prerequisite run is incomplete or belongs to another corpus or stage"
        )
    return result


def scoring_response(response: dict, version: str) -> dict:
    if version not in {"v4", "v5"}:
        return response
    try:
        values = json.loads(response["content"])
        if not isinstance(values, dict) or values.keys() != {*SLOT_ORDER, "conflicts"}:
            raise ValueError("Unexpected extraction slots")
        attributes = []
        for name in SLOT_ORDER:
            slot = values[name]
            if slot is not None:
                if not isinstance(slot, dict) or slot.keys() != {"value", "quote"}:
                    raise ValueError("Unexpected value and evidence fields")
                attributes.append({"attribute": name, **slot})
        content = json.dumps(
            {"attributes": attributes, "conflicts": values["conflicts"]},
            ensure_ascii=False,
        )
    except (TypeError, ValueError):
        content = None
    return {**response, "content": content}


def smoke_gate(responses: dict, items: list[dict], version: str) -> bool:
    from pydantic import ValidationError

    try:
        adapted = {
            identity: scoring_response(responses[identity], version)
            for identity in SMOKE_IDS
        }
        outputs = {
            item["id"]: ExtractionOutput.model_validate_json(
                validate_response(item, adapted[item["id"]])[0]["content"]
            )
            for item in items
            if item["id"] in SMOKE_IDS
        }
        raw_missing = ExtractionOutput.model_validate_json(adapted["D06"]["content"])
    except (KeyError, ValidationError, TypeError):
        return False
    positive = any(
        row.attribute == "building_material" and row.value == "brick"
        for row in outputs["D01"].attributes
    )
    negatives = {row.attribute: row.value for row in outputs["D02"].attributes}
    return (
        positive
        and negatives.get("elevator") is False
        and negatives.get("balcony") == "none"
        and negatives.get("parking") == "none"
        and not raw_missing.attributes
        and not raw_missing.conflicts
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("smoke", "calibrate", "control"))
    parser.add_argument("--threads", type=int, choices=(2, 4), default=4)
    parser.add_argument(
        "--prompt", default="v5", choices=("v1", "v2", "v3", "v4", "v5")
    )
    parser.add_argument("--smoke", type=UUID)
    parser.add_argument("--calibration", type=UUID)
    args = parser.parse_args()
    corpus = load_corpus()
    text = prompt_text(args.prompt)
    sha = hashlib.sha256(text.encode()).hexdigest()
    schema = decoding_schema(args.prompt)
    schema_record = (
        {"schema": schema, "quote_policy": "exact_clause_word_spans_v1"}
        if args.prompt == "v5"
        else schema
    )
    schema_sha = hashlib.sha256(
        json.dumps(schema_record, sort_keys=True).encode()
    ).hexdigest()
    if args.stage != "smoke":
        if not args.smoke:
            parser.error("A successful three-listing dev smoke run is required")
        smoke = prior_run(args.smoke, "smoke", corpus["sha256"])
        if (
            smoke["run"]["prompt_sha256"] != sha
            or smoke["run"]["schema_sha256"] != schema_sha
            or not smoke_gate(smoke["responses"], corpus["items"], args.prompt)
        ):
            parser.error(
                "A successful three-listing dev smoke run with this prompt and schema is required"
            )
    if args.stage == "control":
        if not args.calibration:
            parser.error(
                "A completed dev calibration run must freeze the control profile"
            )
        chosen = prior_run(args.calibration, "calibrate", corpus["sha256"])["run"]
        if (
            chosen["prompt_sha256"] != sha
            or chosen["schema_sha256"] != schema_sha
            or chosen["profile"] != Profile(threads=args.threads).settings()
        ):
            parser.error("The control profile must match its selected dev calibration")
    split = "control" if args.stage == "control" else "dev"
    subset = [
        item
        for item in corpus["items"]
        if item["split"] == split and (args.stage != "smoke" or item["id"] in SMOKE_IDS)
    ]
    executable, model = approved_files()
    target = RESULTS / str(uuid4())
    target.mkdir(parents=True)
    print(f"05.1 {args.stage}: {target.name}", flush=True)
    bundle = {
        "run": {
            "stage": args.stage,
            "prompt": args.prompt,
            "prompt_sha256": sha,
            "schema_sha256": schema_sha,
            "corpus_sha256": corpus["sha256"],
            "complete": False,
            "smoke": str(args.smoke) if args.smoke else None,
            "calibration": str(args.calibration) if args.calibration else None,
        },
        "responses": {},
    }
    try:
        with (
            ArtifactStore(PROJECT_ROOT / "data")._exclusive(),
            LocalLlamaProvider(
                executable, model, Profile(threads=args.threads), target / "llama.log"
            ) as provider,
        ):
            try:
                for item in subset:
                    case_schema = (
                        constrain_quotes(schema, item["text"])
                        if args.prompt == "v5"
                        else schema
                    )
                    result = provider.extract(
                        text, item["text"], item.get("structured", {}), case_schema
                    )
                    if args.prompt == "v5":
                        result["case_schema_sha256"] = hashlib.sha256(
                            json.dumps(case_schema, sort_keys=True).encode()
                        ).hexdigest()
                    bundle["responses"][item["id"]] = result
                    print(f"{item['id']} {result['elapsed_ms']} ms", flush=True)
            finally:
                bundle["run"].update(provider.measurements())
        bundle["run"]["complete"] = True
    except (LocalInferenceError, OSError) as exc:
        bundle["run"]["failure"] = str(exc)
        print(f"Stopped: {exc}", flush=True)
    finally:
        write_json(target / "raw.json", bundle)
    if not bundle["run"]["complete"]:
        return 1
    adapted = {
        "run": bundle["run"],
        "responses": {
            identity: scoring_response(response, args.prompt)
            for identity, response in bundle["responses"].items()
        },
    }
    validated = {"run": bundle["run"], "responses": {}}
    validation = {}
    for item in subset:
        filtered, audit = validate_response(item, adapted["responses"][item["id"]])
        validated["responses"][item["id"]] = filtered
        validation[item["id"]] = audit
    write_json(target / "validated.json", validated)
    write_json(target / "validation.json", validation)
    if args.stage == "smoke":
        passed = smoke_gate(bundle["responses"], corpus["items"], args.prompt)
        write_json(target / "smoke.json", {"passed": passed, "ids": list(SMOKE_IDS)})
        print(f"Smoke gate: {'passed' if passed else 'review required'}")
        return 0 if passed else 2
    write_json(target / "score-raw.json", score_extraction(corpus, adapted, split))
    write_json(
        target / "score-validated.json", score_extraction(corpus, validated, split)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
