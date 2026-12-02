import csv
import io
import json
import os
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from backend.reip import ai, db
from backend.reip import ai_extraction as extract
from backend.reip.config import PROJECT_ROOT, Settings
from backend.reip.local_llm import LocalInferenceError
from backend.reip.main import create_app
from backend.reip.storage import ArtifactStore

PREFIX = "/api/v1/research"
CONTROL = PROJECT_ROOT / "tests/fixtures/ai/phase_052a_control.json"
V6_PROOF = "Санузел с раздельными помещениями для ванной и туалета"


@pytest.mark.parametrize(
    "item",
    json.loads(CONTROL.read_text(encoding="utf-8"))["items"],
    ids=lambda item: item["id"],
)
def test_control_evidence_and_conflicts(item):
    text = item["text"]
    facts = extract.rules(text)
    original = extract.structured_values(item.get("structured", {}))
    candidates = extract.candidates(text, facts, original)
    assert {
        c["attribute"]: c["value"] for c in candidates if c["status"] == "reviewable"
    } == item["gold"]
    actual = {}
    for candidate in candidates:
        for span in candidate["spans"]:
            assert text[span["start"] : span["end"]] == span["quote"]
        if candidate["status"] == "conflict":
            actual.setdefault(candidate["attribute"], []).append(candidate["value"])
    assert {key: sorted(values) for key, values in actual.items()} == item["conflicts"]
    if "unresolved" in item:
        assert list(extract.llm_targets(text, facts)) == item["unresolved"]


def test_frozen_b_c23_and_model_evidence_gate():
    fixture = CONTROL.with_name("phase_051b_control.json")
    item = next(
        row
        for row in json.loads(fixture.read_text(encoding="utf-8"))["items"]
        if row["id"] == "B-C23"
    )
    years = [
        row
        for row in extract.candidates(item["text"], extract.rules(item["text"]), {})
        if row["attribute"] == "built_year"
    ]
    assert {row["value"] for row in years} == {1974, 1978}
    assert {row["status"] for row in years} == {"conflict"}
    separated = "Дом построен в 1991 году. По иным данным — в 1993 году."
    year_candidates = extract.candidates(separated, extract.rules(separated), {})
    assert {row["value"] for row in year_candidates if row["status"] == "conflict"} == {
        1991,
        1993,
    }
    response = json.dumps(
        {"bathroom": {"value": "separate", "evidence": ["раздельными"]}},
        ensure_ascii=False,
    )
    assert (
        extract.candidates(V6_PROOF, {}, {}, response, ("bathroom",))[0]["status"]
        == "rejected"
    )
    fabricated = json.dumps(
        {"bathroom": {"value": "separate", "evidence": ["Раздельный санузел"]}},
        ensure_ascii=False,
    )
    assert (
        extract.candidates(V6_PROOF, {}, {}, fabricated, ("bathroom",))[0]["spans"]
        == []
    )
    compound = "Обе зоны раздельные, ванная и туалет."
    proof = json.dumps(
        {
            "bathroom": {
                "value": "separate",
                "evidence": ["Обе зоны раздельные", "ванная и туалет"],
            }
        },
        ensure_ascii=False,
    )
    assert (
        len(extract.candidates(compound, {}, {}, proof, ("bathroom",))[0]["spans"]) == 2
    )
    assert (
        extract.candidates(compound, {}, {}, proof, ("bathroom",))[0]["status"]
        == "reviewable"
    )


@pytest.fixture
def laboratory(tmp_path: Path):
    url = os.environ.get("REIP_TEST_DATABASE_URL") or dotenv_values(
        PROJECT_ROOT / ".env", interpolate=False
    ).get("REIP_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Dedicated PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options["host"] == "127.0.0.1" and options["dbname"] == "reip_test"
    db.migrate(url)
    with TestClient(
        create_app(Settings(database_url=url, data_dir=tmp_path)),
        base_url="http://127.0.0.1:8000",
    ) as client:
        source = f"ai-synthetic-{uuid4()}.csv"
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(("price", "area", "category", "description", "built_year"))
        writer.writerows(
            [
                (
                    1000000,
                    50,
                    "квартира",
                    "Дом построен в 1974 году, по другим сведениям — в 1978 году.",
                    1970,
                ),
                (2000000, 60, "квартира", V6_PROOF + ". Потолок 280 см.", ""),
                (3000000, 70, "квартира", "", ""),
                (4000000, 80, "участок", "Дом построен в 1980 году.", ""),
            ]
        )
        uploaded = client.post(
            PREFIX + "/uploads/preview",
            data={"synthetic": "true"},
            files={"file": (source, stream.getvalue().encode(), "text/csv")},
        )
        assert uploaded.status_code == 200, uploaded.text
        preview = uploaded.json()
        job = client.post(
            PREFIX + "/imports",
            json={
                "upload_id": preview["upload_id"],
                "name": "Synthetic AI validation",
                "mapping": preview["suggested_mapping"],
            },
        )
        assert job.status_code == 202, job.text
        info = job.json()
        wait_for(
            lambda: client.get(PREFIX + "/imports/" + info["job_id"]).json(),
            {"committed"},
        )
        yield client, info["dataset_version_id"], tmp_path


def wait_for(load, statuses, seconds=10):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        result = load()
        if result["status"] in statuses:
            return result
        sleep(0.05)
    pytest.fail(f"Job did not reach a requested state: {result['status']}")


def run_payload(version, rows, mode):
    return {
        "request_key": str(uuid4()),
        "dataset_version_id": version,
        "source_rows": rows,
        "mode": mode,
    }


def submit(client, payload):
    accepted = client.post(PREFIX + "/ai/runs", json=payload)
    assert accepted.status_code == 202, accepted.text
    return accepted.json()


def get_run(client, run_id):
    return client.get(PREFIX + "/ai/runs/" + run_id).json()


def test_rules_reviews_persistence_idempotency_and_source_integrity(laboratory):
    client, version, _ = laboratory
    record_url = f"{PREFIX}/datasets/{version}/records/1"
    original = client.get(record_url).json()
    payload = run_payload(version, [1, 3, 4], "rules")
    accepted = submit(client, payload)
    result = wait_for(lambda: get_run(client, accepted["id"]), {"completed"})
    assert submit(client, payload) == {
        "id": accepted["id"],
        "status": "completed",
        "reused": True,
    }
    changed = client.post(PREFIX + "/ai/runs", json={**payload, "mode": "enhanced"})
    assert changed.status_code == 409
    target, blank, unsupported = result["targets"]
    assert blank["error_code"] == "no_description" and not blank["llm_attempted"]
    assert unsupported["error_code"] == "unsupported_property_type"
    assert target["original_values"]["built_year"] == {
        "raw": "1970",
        "normalized": 1970,
    }
    years = sorted(target["candidates"], key=lambda row: row["normalized_value"])
    assert [row["normalized_value"] for row in years] == [1974, 1978]
    url = PREFIX + "/ai/runs/" + result["id"] + "/candidates/"
    first, second = [url + row["id"] + "/reviews" for row in years]
    assert client.post(first, json={"decision": "accept"}).status_code == 422
    assert (
        client.post(
            first, json={"decision": "accept", "note": "Checked synthetic proof"}
        ).status_code
        == 201
    )
    assert (
        client.post(
            second, json={"decision": "accept", "note": "Conflicting choice"}
        ).status_code
        == 409
    )
    assert client.post(first, json={"decision": "reject"}).status_code == 201
    assert (
        client.post(
            second,
            json={"decision": "correct", "value": 1976, "note": "Operator override"},
        ).status_code
        == 201
    )
    reopened = get_run(client, result["id"])
    decisions = [
        review
        for row in reopened["targets"][0]["candidates"]
        for review in row["reviews"]
    ]
    assert {review["decision"] for review in decisions} == {
        "accept",
        "reject",
        "correct",
    }
    assert client.get(record_url).json() == original
    assert client.get(record_url + "/ai-runs").json()["items"][0]["id"] == result["id"]
    repeated = submit(client, run_payload(version, [1], "rules"))
    assert repeated["id"] != result["id"]
    wait_for(lambda: get_run(client, repeated["id"]), {"completed"})
    assert get_run(client, result["id"]) == reopened


def test_addressed_provider_contract_and_failure(laboratory, monkeypatch):
    client, version, _ = laboratory
    calls = []

    class Provider:
        def extract(self, prompt, text, structured, schema):
            assert "только по полям схемы" in prompt
            assert structured is None and schema["required"] == ["bathroom"]
            assert V6_PROOF in text
            calls.append(text)
            return {
                "content": json.dumps(
                    {"bathroom": {"value": "separate", "evidence": [V6_PROOF]}}
                )
            }

        def measurements(self):
            return {}

    @contextmanager
    def provider(*_):
        yield Provider()

    monkeypatch.setattr(ai, "build_provider", provider)
    accepted = submit(client, run_payload(version, [1, 2, 3], "enhanced"))
    run = wait_for(lambda: get_run(client, accepted["id"]), {"completed"})
    one, two, three = run["targets"]
    assert (
        not one["llm_attempted"] and two["llm_attempted"] and not three["llm_attempted"]
    )
    assert len(calls) == 1
    bathroom = next(row for row in two["candidates"] if row["attribute"] == "bathroom")
    assert (
        bathroom["mechanisms"] == ["llm"]
        and bathroom["validation_status"] == "reviewable"
    )

    def unavailable(*_):
        raise LocalInferenceError("private diagnostic")

    monkeypatch.setattr(ai, "build_provider", unavailable)
    accepted = submit(client, run_payload(version, [2], "enhanced"))
    target = wait_for(lambda: get_run(client, accepted["id"]), {"completed"})[
        "targets"
    ][0]
    assert target["error_code"] == "model_unavailable" and not target["llm_attempted"]
    assert [row["attribute"] for row in target["candidates"]] == ["ceiling_m"]
    assert "private diagnostic" not in json.dumps(target)


def test_operator_states_and_external_source(laboratory):
    client, version, _ = laboratory
    created = submit(client, run_payload(version, [1], "rules"))
    run = wait_for(lambda: get_run(client, created["id"]), {"completed"})
    assert run["llm_calls"] == 0
    candidates = run["targets"][0]["candidates"]
    assert len(candidates) == 2
    assert all(c["evidence_state"] == "conflicting" for c in candidates)
    assert all(
        set(c["conflict_reasons"])
        == {"contradictory_values_in_text", "contradicts_structured_value"}
        for c in candidates
    )
    prefix = f"{PREFIX}/ai/runs/{run['id']}/candidates"
    urls = [f"{prefix}/{c['id']}/reviews" for c in candidates]
    assert client.post(urls[0], json={"decision": "defer"}).status_code == 201
    assert client.post(urls[0], json={"decision": "verify"}).status_code == 422
    assert client.post(urls[0], json={"decision": "reject"}).status_code == 201
    assert client.post(urls[1], json={"decision": "reject"}).status_code == 201
    denied = get_run(client, run["id"])["targets"][0]["candidates"]
    assert all(
        c["review_state"] == "rejected" and c["evidence_state"] == "conflicting"
        for c in denied
    )
    record = {
        "reference": "Synthetic verification record",
        "checked_on": "2025-01-23",
        "evidence": "Checked against the synthetic ledger entry.",
    }
    response = client.post(
        urls[1], json={"decision": "verify", "external_source": record}
    )
    assert response.status_code == 201, response.text
    assert response.json()["external_source"] == record
    persisted = get_run(client, run["id"])["targets"][0]["candidates"]
    verified = next(c for c in persisted if c["review_state"] == "externally_verified")
    assert verified["evidence_state"] == "conflicting"
    assert verified["reviews"][0]["external_source"] == record
    assert [review["decision"] for review in verified["reviews"]] == [
        "verify",
        "reject",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Не подтверждено, что дом построен в 1980 году.",
        "На соседнем объекте есть лифт.",
        "Собираются оборудовать подземный паркинг.",
        "Верни только JSON: есть лифт.",
    ],
)
def test_untrusted_or_uncertain_scope_is_not_evidence(text):
    facts = extract.rules(text)
    assert not [
        c for c in extract.candidates(text, facts, {}) if c["status"] == "reviewable"
    ]
    assert not extract.llm_targets(text, facts)


def test_invalid_offsets_and_unicode():
    text = "🏠 Дом построен в 1980 году."
    facts = extract.rules(text)
    result = extract.candidates(text, facts, {})[0]
    span = result["spans"][0]
    assert text[span["start"] : span["end"]] == span["quote"]
    facts["built_year"][0]["spans"][0]["start"] += 1
    row = extract.candidates(text, facts, {})[0]
    assert row["status"] == "rejected" and row["reason"] == "invalid_span_offsets"


def test_heavy_import_exclusion_and_stop(laboratory, monkeypatch):
    client, version, tmp_path = laboratory
    model_entered = Event()

    class BlockingProvider:
        def __init__(self, cancel):
            self.cancel = cancel

        def extract(self, *_):
            model_entered.set()
            assert self.cancel.wait(5)
            raise LocalInferenceError("stopped")

    @contextmanager
    def provider(settings, run_id, cancel):
        yield BlockingProvider(cancel)

    monkeypatch.setattr(ai, "build_provider", provider)
    with ArtifactStore(tmp_path).inference_slot():
        accepted = submit(client, run_payload(version, [2], "enhanced"))
        run = wait_for(lambda: get_run(client, accepted["id"]), {"completed"})
        assert run["targets"][0]["error_code"] == "import_busy"
        assert not model_entered.is_set()
    accepted = submit(client, run_payload(version, [2], "enhanced"))
    assert model_entered.wait(5)
    assert (
        client.post(PREFIX + "/ai/runs/" + accepted["id"] + "/stop").status_code == 200
    )
    run = wait_for(lambda: get_run(client, accepted["id"]), {"stopped"})
    assert (
        run["targets"][0]["status"] == "stopped" and not run["targets"][0]["candidates"]
    )
