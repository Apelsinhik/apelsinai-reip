import csv
import io
import os
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from pydantic import SecretStr

from backend.reip import db, semantic
from backend.reip.config import PROJECT_ROOT, Settings
from backend.reip.embeddings import DIMENSIONS, E5Provider, EmbeddingError, model_health
from backend.reip.main import create_app
from scripts.benchmark_semantic import lexical_vectors
from scripts.evaluate_local_ai import load_corpus, score_embeddings

PREFIX = "/api/v1/research"


def vector(axis=0):
    values = [0.0] * DIMENSIONS
    values[axis] = 1.0
    return values


def test_embedding_contract_and_missing_model(tmp_path):
    provider = E5Provider(tmp_path, tmp_path)
    assert model_health(tmp_path)["status"] == "missing_artifacts"
    for bad in ([], [" "], ["a"] * 201, ["x" * 12_001]):
        with pytest.raises(EmbeddingError, match="embedding_invalid_input"):
            provider.encode(bad, "query")
    with pytest.raises(EmbeddingError, match="embedding_unavailable"):
        provider.encode(["Синтетический запрос"], "query")
    assert semantic.cosine(vector(), vector()) == 1
    assert semantic.cosine(vector(), vector(1)) == 0


def test_evaluation_uses_eight_frozen_cases():
    corpus = load_corpus()
    documents = {
        row["id"]: row["text"] for row in corpus["items"] if row["split"] == "control"
    }
    queries = {row["id"]: row["text"] for row in corpus["queries"] if "text" in row}
    result = score_embeddings(corpus, lexical_vectors(documents | queries))
    assert len(result["queries"]) == 8
    assert {"precision@3", "recall@3", "mrr", "hard_negative@3"} <= result["tasks"][
        "semantic_search"
    ].keys()


@pytest.fixture
def workspace(tmp_path: Path):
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
        text = io.StringIO()
        writer = csv.writer(text)
        writer.writerow(["price", "area", "rooms", "category", "description", "region"])
        writer.writerows(
            [
                (
                    5_000_000,
                    49,
                    2,
                    "квартира",
                    "До метро пешком семь минут.",
                    "Синтетический Север",
                ),
                (
                    6_000_000,
                    50,
                    2,
                    "квартира",
                    "Пеший путь к метро занимает семь минут.",
                    "Синтетический Север",
                ),
                (
                    8_000_000,
                    77,
                    3,
                    "квартира",
                    "До метро семь минут на машине.",
                    "Синтетический Юг",
                ),
                (4_000_000, 43, 2, "квартира", "", ""),
            ]
        )
        preview = client.post(
            PREFIX + "/uploads/preview",
            data={"synthetic": "true"},
            files={
                "file": (
                    f"semantic-synthetic-{uuid4()}.csv",
                    text.getvalue().encode(),
                    "text/csv",
                )
            },
        ).json()
        job = client.post(
            PREFIX + "/imports",
            json={
                "upload_id": preview["upload_id"],
                "name": "Synthetic semantic QA",
                "mapping": preview["suggested_mapping"],
            },
        ).json()
        deadline = monotonic() + 10
        while monotonic() < deadline:
            if (
                client.get(PREFIX + "/imports/" + job["job_id"]).json()["status"]
                == "committed"
            ):
                break
            sleep(0.05)
        else:
            pytest.fail("Seed import did not commit")
        yield client, SecretStr(url), job["dataset_version_id"]


def test_index_retrieval_filters_staleness_and_permissions(workspace, monkeypatch):
    client, url, version = workspace
    path = f"{PREFIX}/datasets/{version}/semantic"
    assert client.get(path + "/index").json()["status"] == "missing"
    missing = client.post(path + "/index")
    assert (
        missing.status_code == 503 and missing.json()["code"] == "embedding_unavailable"
    )
    calls = []

    def provider(request, texts, prefix):
        calls.append((prefix, len(texts)))
        return {
            "vectors": [vector(int("машине" in text)) for text in texts],
            "load_ms": 0.1,
        }

    monkeypatch.setattr(semantic, "_encode", provider)
    built = client.post(path + "/index")
    assert built.status_code == 200, built.text
    assert built.json()["status"] == "ready" and built.json()["records"] == 3
    assert built.json()["measurements"]["vector_bytes"] == 3 * 384 * 4
    assert calls == [("passage", 3)]
    count = client.post(path + "/index").json()["measurements"]
    assert count["encoded"] == 0 and count["reused"] == 3
    saved = client.post(
        path + "/search",
        json={
            "query": "метро",
            "filters": {
                "max_price": 5_500_000,
                "rooms": 2,
                "region": "синтетический север",
                "min_area": 45,
                "category": "apartment",
            },
        },
    ).json()
    assert [row["source_row"] for row in saved["items"]] == [1]
    assert calls[-1] == ("query", 1)
    assert (
        client.post(
            path + "/search",
            json={"query": "метро", "filters": {"min_price": 5, "max_price": 1}},
        ).status_code
        == 422
    )
    assert (
        client.post(
            path + "/search", json={"query": "метро", "filters": {"rooms": 0}}
        ).json()["items"]
        == []
    )
    assert calls == [("passage", 3), ("query", 1)]
    similar = client.post(
        path + "/search", json={"mode": "similar", "source_row": 1}
    ).json()
    analogs = client.post(
        path + "/search", json={"mode": "analogs", "source_row": 1}
    ).json()
    assert [row["source_row"] for row in similar["items"]] == [2, 3]
    assert [row["source_row"] for row in analogs["items"]] == [2]
    assert calls[-1] == ("query", 1)
    assert (
        client.post(
            path + "/search", json={"mode": "similar", "source_row": 4}
        ).status_code
        == 404
    )
    with db.connect(url.get_secret_value()) as conn:
        conn.execute(
            "UPDATE reip.semantic_vector SET text_sha256=%s WHERE dataset_version_id=%s AND source_row=2",
            ("0" * 64, version),
        )
    changed = client.post(
        path + "/search", json={"mode": "similar", "source_row": 1}
    ).json()
    assert changed["stale_excluded"] == 1 and [
        row["source_row"] for row in changed["items"]
    ] == [3]
    reindexed = client.post(path + "/index").json()["measurements"]
    assert reindexed["encoded"] == 1 and reindexed["reused"] == 2
    assert calls[-1] == ("passage", 1)
    with db.connect(url.get_secret_value()) as conn:
        conn.execute(
            "UPDATE reip.source_permission SET revoked_at=now() WHERE id=(SELECT permission_id FROM reip.dataset_version WHERE id=%s)",
            (version,),
        )
    assert client.get(path + "/index").status_code == 403
    assert (
        client.post(
            path + "/search", json={"mode": "similar", "source_row": 1}
        ).status_code
        == 403
    )
