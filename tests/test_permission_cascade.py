"""T-N16: one synthetic source with persisted downstream analyses."""

import csv
import io
import json
from time import monotonic, sleep
from uuid import uuid4

from psycopg.conninfo import conninfo_to_dict
from test_gis import FIXTURES, GIS, layer_body, read_version
from test_gis import spatial as spatial_fixture
from test_semantic import vector

from backend.reip import db, semantic

API = "/api/v1/research"
spatial = spatial_fixture


def _await_completed(client, path):
    deadline = monotonic() + 30
    while monotonic() < deadline:
        job = client.get(path).raise_for_status().json()
        if job["status"] in {"completed", "failed", "stopped"}:
            assert job["status"] == "completed", job.get("error_code")
            return job
        sleep(0.08)
    raise AssertionError("The isolated calculation timed out")


def _corpus():
    content = io.StringIO()
    writer = csv.writer(content)
    writer.writerow(
        [
            "source_listing_id",
            "price",
            "area",
            "rooms",
            "property_type",
            "currency",
            "latitude",
            "longitude",
            "observed_at",
            "description",
        ]
    )
    for i in range(48):
        writer.writerow(
            [
                f"CASCADE-{i}",
                3_000_000 + 90_000 * i,
                40 + i,
                1 + i % 3,
                "apartment",
                "RUB",
                59.937 + i * 0.0001,
                30.313,
                "2026-12-01",
                "Высота потолков 2,75 м. До метро 7 минут пешком.",
            ]
        )
    return content.getvalue().encode()


def _revoke_qa_permission(client, version):
    # Synthetic sources cannot be revoked through the user admission API.
    # Only change the permission attached to this newly imported fixture.
    dsn = client.app.state.settings.database_url.get_secret_value()
    address = conninfo_to_dict(dsn)
    assert address["host"] == "127.0.0.1" and address["dbname"] == "reip_test"
    with db.connect(dsn) as conn:
        rows = conn.execute(
            """
            UPDATE reip.source_permission p SET revoked_at=now()
            FROM reip.dataset_version v JOIN reip.dataset d ON v.dataset_id=d.id
            WHERE v.id=%s AND p.id=v.permission_id AND d.dataset_class='synthetic'
              AND p.revoked_at IS NULL
            RETURNING p.id
            """,
            (version,),
        ).fetchall()
        assert len(rows) == 1


def test_permission_cascade_for_saved_synthetic_analyses(spatial, monkeypatch):
    client = spatial
    version = read_version(client, content=_corpus(), accepted=48)
    dataset = f"{API}/datasets/{version}"
    gis = f"{GIS}/datasets/{version}"
    feature = API + "/features"
    ml = API + "/ml/experiments"
    math = API + "/math"
    reports = API + "/reports"

    def post(path, values=None):
        result = client.post(path, json=values)
        assert result.is_success, (path, result.status_code, result.json().get("code"))
        return result.json()

    ai_command = {
        "dataset_version_id": version,
        "request_key": str(uuid4()),
        "mode": "rules",
        "source_rows": [1],
    }
    ai_run = post(API + "/ai/runs", ai_command)["id"]
    ai_path = f"{API}/ai/runs/{ai_run}"
    ai = _await_completed(client, ai_path)
    assert any(c["evidence"] for c in ai["targets"][0]["candidates"])

    def controlled_vectors(request, texts, prefix):
        return {"vectors": [vector() for _ in texts], "load_ms": 0.0}

    monkeypatch.setattr(semantic, "_encode", controlled_vectors)
    index = dataset + "/semantic/index"
    search = dataset + "/semantic/search"
    query = {"mode": "similar", "source_row": 1}
    assert post(index)["records"] == 48
    assert post(search, query)["items"]

    layer = post(
        gis + "/layers",
        {
            **layer_body(
                json.loads(
                    (FIXTURES / "phase075_infrastructure.geojson").read_text(
                        encoding="utf-8"
                    )
                )
            ),
            "category": "transport",
            "observed_on": "2026-11-30",
        },
    )["id"]
    spatial_command = {"source_row": 1, "radius_m": 1000, "layer_ids": [layer]}
    real_run = post(gis + "/spatial/features", spatial_command)["run_id"]

    feature_command = {
        "dataset_version_id": version,
        "property_type": "apartment",
        "feature_ids": ["area_m2", "rooms", "distance_to_metro_m"],
        "spatial_run_ids": [real_run],
    }
    features = post(feature + "/datasets", feature_command)
    feature_path = feature + "/datasets/" + features["id"]
    assert client.get(feature_path).raise_for_status().json()["items"]
    experiment_command = {
        "feature_dataset_id": features["id"],
        "features": ["area_m2", "rooms"],
        "algorithm": "ridge",
        "target": "offer_price",
    }
    experiment = post(ml, experiment_command)["id"]
    experiment_path = f"{ml}/{experiment}"
    assert _await_completed(client, experiment_path)["artifact_manifest"]
    model_body = {
        "name": "Synthetic source permission calculation",
        "model_type": "formula",
        "feature_dataset_id": features["id"],
        "property_type": "apartment",
        "features": ["area_m2"],
        "expression": "area_m2 * 2",
        "output_unit": "m²",
    }
    definition = post(math + "/definitions", {"definition": model_body})["id"]
    compute = {"definition_id": definition, "source_rows": [1]}
    execution = post(math + "/executions", compute)["id"]
    execution_path = f"{math}/executions/{execution}"
    assert _await_completed(client, execution_path)["result"]

    report_body = {
        "kind": "ml",
        "title": "Synthetic source permission report",
        "dataset_version_id": version,
        "ml_experiment_id": experiment,
    }
    passport_body = {
        **report_body,
        "kind": "passport",
        "title": "Synthetic source permission passport",
        "source_row": 1,
        "ai_run_id": ai_run,
        "spatial_run_id": real_run,
        "math_execution_id": execution,
        "sections": ["profile", "ai", "gis", "ml", "math"],
    }
    report_doc = post(reports, report_body)
    passport_doc = post(reports, passport_body)
    assert report_doc["manifest"]["datasets"][0]["dataset_version"] == version
    assert passport_doc["manifest"]["gis_layers"][0]["id"] == layer
    present = {
        section["key"]
        for section in passport_doc["document"]["sections"]
        if section["status"] == "available"
    }
    assert {"ai", "gis", "ml", "math"} <= present

    saved_report = reports + "/versions/" + report_doc["id"]
    saved_passport = reports + "/versions/" + passport_doc["id"]
    protected_reads = {
        "records": dataset + "/records",
        "AI result": ai_path,
        "AI history": dataset + "/records/1/ai-runs",
        "semantic index": index,
        "GIS run": gis + "/spatial/features/" + real_run,
        "GIS layer": gis + f"/layers/{layer}/features",
        "Feature Dataset": feature_path,
        "feature export": feature_path + "?export=true",
        "ML result": experiment_path,
        "ML history": ml + "?feature_dataset_id=" + features["id"],
        "Math result": execution_path,
        "Math rows": execution_path + "/rows",
        "Math export": execution_path + "/rows?export=json",
        "report": saved_report,
        "passport": saved_passport,
        **{
            f"{kind} {format}": path + "/export/" + format
            for kind, path in (("report", saved_report), ("passport", saved_passport))
            for format in ("json", "csv", "html")
        },
    }
    protected_writes = {
        "AI repeat": (API + "/ai/runs", ai_command),
        "semantic search": (search, query),
        "GIS selection": (
            gis + "/spatial/selection",
            {**spatial_command, "mode": "circle"},
        ),
        "GIS recalculation": (gis + "/spatial/features", spatial_command),
        "feature preview": (feature + "/preview", feature_command),
        "feature recalculation": (feature + "/datasets", feature_command),
        "ML submission": (ml, experiment_command),
        "Math preview": (math + "/definitions/preview", model_body),
        "Math recalculation": (math + "/executions", compute),
        "report preview": (reports + "/preview", report_body),
        "passport preview": (reports + "/preview", passport_body),
    }
    for name, path in protected_reads.items():
        assert client.get(path).status_code == 200, name
    catalogues = [
        (feature + "/datasets", features["id"]),
        (
            reports + "?kind=report&family=" + report_doc["definition_id"],
            report_doc["id"],
        ),
        (
            reports + "?kind=passport&family=" + passport_doc["definition_id"],
            passport_doc["id"],
        ),
    ]
    for path, identity in catalogues:
        assert identity in {
            item["id"] for item in client.get(path).raise_for_status().json()["items"]
        }

    _revoke_qa_permission(client, version)
    metadata = client.get(dataset).raise_for_status().json()
    assert metadata["dataset_version_id"] == version
    assert metadata["quality"] is None
    assert metadata["source_admission"] is None
    for name, path in protected_reads.items():
        result = client.get(path)
        assert result.status_code in {403, 404}, (name, result.status_code)
    for name, (path, values) in protected_writes.items():
        result = client.post(path, json=values)
        assert result.status_code in {403, 404}, (name, result.status_code)
    assert client.post(index).status_code in {403, 404}
    for path, identity in catalogues:
        assert identity not in {
            item["id"] for item in client.get(path).raise_for_status().json()["items"]
        }
