import json
import os
from pathlib import Path
from uuid import uuid4

import polars as pl
import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from backend.reip import db
from backend.reip.config import PROJECT_ROOT, Settings
from backend.reip.main import create_app
from backend.reip.storage import ArtifactStore

URL_PREFIX = "/api/v1/research"


@pytest.fixture
def version_client(tmp_path: Path):
    url = os.environ.get("REIP_TEST_DATABASE_URL") or dotenv_values(
        PROJECT_ROOT / ".env", interpolate=False
    ).get("REIP_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Dedicated PostgreSQL REIP_TEST_DATABASE_URL required")
    assert conninfo_to_dict(url).get("dbname") == "reip_test"
    db.migrate(url)
    source = f"synthetic-read-{uuid4()}.csv"
    with db.connect(url) as conn:
        created = db.create_import(
            conn,
            name="Синтетика E2E чтения",
            source_name=source,
            sha256="3" * 64,
            profile={
                "columns": ["asking", "area"],
                "mapping": {"price": "asking", "area": "area"},
            },
        )
    version = created["dataset_version_id"]
    job = created["job_id"]
    client = TestClient(
        create_app(Settings(database_url=url, data_dir=tmp_path)),
        base_url="http://127.0.0.1",
    )

    def publish() -> None:
        frame = pl.DataFrame(
            {
                "source_row": [1, 2, 3, 4],
                "price": [3_000_000.0, 9_000_000.0, None, 3_000_000.0],
                "area": [30.0, 60.0, 0.0, 30.0],
                "rooms": [1, None, 2, 1],
                "category": ["flat"] * 4,
                "description": [
                    "Первая строка\nВторая строка",
                    "Синтетика",
                    None,
                    "Первая строка\nВторая строка",
                ],
                "disposition": ["accepted", "accepted", "quarantined", "excluded"],
                "issues_json": [
                    "[]",
                    "[]",
                    json.dumps(
                        [{"code": "invalid_area", "field": "area", "severity": "error"}]
                    ),
                    "[]",
                ],
                "record_kind": ["analytical_record"] * 4,
                "raw_json": ['{"columns":{"asking":"исходное значение"},"extra":[]}']
                * 4,
                "source_listing_id": pl.Series([None] * 4, dtype=pl.String),
                "latitude": pl.Series([None] * 4, dtype=pl.Float64),
                "longitude": pl.Series([None] * 4, dtype=pl.Float64),
                "published_at": pl.Series([None] * 4, dtype=pl.String),
            }
        )
        with ArtifactStore(tmp_path).writer(version) as writer:
            writer.write_frame(frame)
            artifacts = writer.promote()
            with db.connect(url) as conn:
                db.claim_import(conn, job)
                db.finish_import(
                    conn,
                    job,
                    artifacts=artifacts,
                    quality={
                        "processed": 4,
                        "accepted": 2,
                        "quarantined": 1,
                        "excluded": 1,
                        "warnings": 0,
                        "duplicates": 1,
                        "issue_counts": {"invalid_area": 1},
                    },
                )

    try:
        yield client, f"{URL_PREFIX}/datasets/{version}", publish
    finally:
        client.close()
        with db.connect(url) as conn:
            conn.execute(
                "DELETE FROM reip.audit_event WHERE dataset_version_id = %s", (version,)
            )
            conn.execute(
                "DELETE FROM reip.data_quality_result WHERE dataset_version_id = %s",
                (version,),
            )
            conn.execute(
                "DELETE FROM reip.dataset_artifact WHERE dataset_version_id = %s",
                (version,),
            )
            conn.execute("DELETE FROM reip.import_job WHERE id = %s", (job,))
            conn.execute("DELETE FROM reip.dataset_version WHERE id = %s", (version,))
            conn.execute(
                "DELETE FROM reip.dataset WHERE id = %s", (created["dataset_id"],)
            )
            conn.execute(
                "DELETE FROM reip.source_permission WHERE source_id IN (SELECT id FROM reip.data_source WHERE name = %s)",
                (source,),
            )
            conn.execute("DELETE FROM reip.data_source WHERE name = %s", (source,))


def test_read_guards_and_actual_duckdb_calculations(version_client) -> None:
    client, endpoint, publish = version_client
    assert client.get(endpoint).json()["status"] == "staging"
    assert client.get(f"{endpoint}/analytics").status_code == 409
    assert client.get(f"{endpoint}/records").status_code == 409
    publish()

    response = client.get(f"{endpoint}/analytics")
    assert response.status_code == 200, response.text
    stats = response.json()
    assert (
        stats["count"],
        stats["mean_price"],
        stats["median_price"],
        stats["mean_price_per_m2"],
    ) == (2, 6_000_000, 6_000_000, 125_000)
    assert [item["count"] for item in stats["price_distribution"]] == [0, 1, 1, 0, 0]
    assert [item["count"] for item in stats["area_distribution"]] == [0, 1, 1, 0, 0]
    assert {item["label"]: item["count"] for item in stats["rooms_distribution"]} == {
        "1": 1,
        "Не указано": 1,
    }

    results = client.get(f"{endpoint}/quality").json()
    assert (
        results["input_count"]
        == results["accepted"] + results["quarantined"] + results["excluded"]
    )
    assert results["duplicate_rows"] == 1
    summary = client.get(endpoint).json()
    assert summary["source_sha256"] == "3" * 64
    assert summary["mapping"] == {"price": "asking", "area": "area"}
    quarantined = client.get(f"{endpoint}/records?disposition=quarantined").json()
    assert quarantined["total"] == 1
    assert quarantined["items"][0]["issues"][0]["code"] == "invalid_area"

    highest = client.get(
        f"{endpoint}/records?sort=price&direction=desc&page_size=1"
    ).json()
    assert highest["items"][0]["source_row"] == 2
    assert highest["total"] == 4
    details = client.get(f"{endpoint}/records/1").json()
    assert details["raw"]["columns"]["asking"] == "исходное значение"
    assert details["provenance"]["attributes"]["price"] == "asking"
    assert details["description"] == "Первая строка\nВторая строка"
    assert details["source_listing_id"] is None
    assert client.get(f"{endpoint}/records/999").status_code == 404


def test_registry_requires_supported_query_types(version_client) -> None:
    client, endpoint, publish = version_client
    response = client.get(f"{endpoint}/records", params={"sort": "price_raw"})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    publish()
    outside = client.get(
        f"{endpoint}/records", params={"page": 1_000_000, "page_size": 100}
    )
    assert outside.status_code == 200
    assert outside.json()["items"] == [] and outside.json()["total"] == 4


def test_missing_and_changed_artifacts_fail_closed(
    version_client, tmp_path: Path
) -> None:
    client, endpoint, publish = version_client
    publish()
    artifact = next((tmp_path / "versions").glob("*/*.parquet"))
    displaced = artifact.with_suffix(".missing")
    artifact.rename(displaced)
    assert client.get(f"{endpoint}/records").status_code == 503
    displaced.rename(artifact)
    with artifact.open("ab") as output:
        output.write(b"damaged")
    assert (
        client.get(f"{endpoint}/analytics").json()["code"]
        == "analytical_storage_unavailable"
    )


def test_incorrect_manifest_count_is_rejected(version_client) -> None:
    client, endpoint, publish = version_client
    publish()
    url = os.environ.get("REIP_TEST_DATABASE_URL") or dotenv_values(
        PROJECT_ROOT / ".env", interpolate=False
    ).get("REIP_TEST_DATABASE_URL")
    with db.connect(url) as conn:
        conn.execute(
            "UPDATE reip.dataset_artifact SET row_count = row_count + 1 WHERE dataset_version_id = %s",
            (endpoint.rsplit("/", 1)[1],),
        )
    assert (
        client.get(f"{endpoint}/analytics").json()["code"]
        == "analytical_storage_unavailable"
    )
