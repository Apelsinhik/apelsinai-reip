"""T-06-001 to T-06-004: classification, typed ingestion, governance and AI evidence."""

import csv
import json
import os
from datetime import date
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from pydantic import SecretStr

from backend.reip import db, property_ai
from backend.reip.config import PROJECT_ROOT, Settings
from backend.reip.csv_ingest import Quality, normalize_batches, preview
from backend.reip.main import create_app
from backend.reip.property_catalogue import cadastral_mentions, definitions
from backend.reip.property_model import classify, normalize_unit

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"
PREFIX = "/api/v1/research"


def check_file(name, profile):
    path = FIXTURES / f"phase06_{name}.csv"
    detected = preview(path)
    quality = Quality()
    table = next(
        normalize_batches(
            path,
            {**detected, "property_profile": profile},
            detected["suggested_mapping"],
            quality=quality,
        )
    )
    return table, quality.as_dict()


def test_catalogue_and_classification():
    assert classify("дом", {"default_type": "apartment"}, None) == (
        "residential_house",
        "structured",
    )
    assert classify(None, {"default_type": "residential_house"}, None) == (
        "residential_house",
        "profile",
    )
    assert classify(None, {}, "Продам земельный участок.") == ("land_parcel", "rule")
    assert classify("Иное", {"default_type": "apartment"}, "Продам квартиру.") == (
        "unknown",
        "unknown",
    )
    assert normalize_unit("СОТОК") == "sotka" and normalize_unit("ведро") is None
    catalogue = definitions(("built_year",))
    assert len({entry["id"] for entry in catalogue}) == len(catalogue)
    assert {entry["property_type"] for entry in catalogue} == {
        "apartment",
        "residential_house",
        "land_parcel",
    }


def test_house_area_and_scoped_evidence():
    table, quality = check_file("houses", {"default_type": "residential_house"})
    assert table["area"].to_list() == [120, 90, 150] and quality["accepted"] == 3
    documents = [json.loads(cell) for cell in table["property_json"]]
    assert [row["attributes"]["land_area"]["value"] for row in documents] == [
        800,
        600,
        1100,
    ]
    text = table["description"][0]
    facts = property_ai.rules(text, "residential_house")
    assert facts["electricity"][0][0] == "connected"
    assert facts["land_electricity"][0][0] == "boundary"
    assert property_ai.llm_targets(text, facts, "residential_house") == ("access_road",)
    results = property_ai.candidates(
        text,
        facts,
        {"house_area": {"normalized": 121}},
        "residential_house",
        json.dumps({"access_road": {"value": "gravel", "quote": "доехать по гравию"}}),
        ("access_road",),
    )
    assert any(
        row["attribute"] == "house_area" and row["status"] == "conflict"
        for row in results
    )
    assert any(
        row["attribute"] == "access_road"
        and row["mechanisms"] == ["llm"]
        and row["status"] == "reviewable"
        for row in results
    )
    assert all(
        text[span["start"] : span["end"]] == span["quote"]
        for row in results
        for span in row["spans"]
    )
    for quote in ("гравию.", "Круглый год до ворот можно доехать по гравию."):
        proposal = json.dumps({"access_road": {"value": "gravel", "quote": quote}})
        result = property_ai.candidates(
            text, {}, {}, "residential_house", proposal, ("access_road",)
        )
        assert result[0]["status"] == "reviewable"
        assert "доехать по гравию" in result[0]["spans"][0]["quote"]
    unsafe = "По гравию можно доехать до соседнего участка."
    result = property_ai.candidates(
        unsafe,
        {},
        {},
        "land_parcel",
        json.dumps({"access_road": {"value": "gravel", "quote": "По гравию"}}),
        ("access_road",),
    )
    assert result[0]["status"] == "rejected"
    second = property_ai.rules(table["description"][1], "residential_house")
    assert (second["electricity"][0][0], second["gas"][0][0]) == ("absent", "planned")


def test_parcels_units_cadastral_quality():
    parcels, land_quality = check_file("parcels", {"default_type": "land_parcel"})
    assert (
        parcels["area"].to_list() == [800, 1200, 500] and land_quality["accepted"] == 3
    )
    document = json.loads(parcels["property_json"][0])
    assert document["attributes"]["land_area"]["raw_unit"] == "соток"
    assert document["attributes"]["use_claim"]["value"] == "ИЖС"
    assert document["attributes"]["permitted_use"]["value"] == "Учебный ВРИ A"
    table, quality = check_file("quality", {})
    assert (
        quality["processed"],
        quality["accepted"],
        quality["quarantined"],
        quality["excluded"],
    ) == (6, 2, 3, 1)
    assert quality["issue_counts"]["invalid_coordinate"] == 2
    references = json.loads(table["property_json"][2])["cadastral"]
    assert len(references) == 2 and all(
        row["status"] == "review_required" for row in references
    )
    assert (
        cadastral_mentions(
            "Кадастровый номер дома 0:9:0123456:0007.", "residential_house"
        )[0]["number"]
        == "00:09:0123456:7"
    )


@pytest.fixture
def client(tmp_path):
    url = os.environ.get("REIP_TEST_DATABASE_URL") or dotenv_values(
        PROJECT_ROOT / ".env", interpolate=False
    ).get("REIP_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Dedicated PostgreSQL test database is unavailable")
    assert conninfo_to_dict(url)["dbname"] == "reip_test"
    db.migrate(url)
    assert db.migrate(url) == []
    with TestClient(
        create_app(Settings(database_url=url, data_dir=tmp_path)),
        base_url="http://127.0.0.1:8000",
    ) as app:
        yield app, SecretStr(url)


def wait_for(read, finished):
    deadline = monotonic() + 20
    while monotonic() < deadline:
        value = read().raise_for_status().json()
        if value["status"] in finished:
            return value
        sleep(0.08)
    pytest.fail("Local job did not complete")


def import_fixture(app, name, profile, admission=None):
    data = {"synthetic": "false" if admission else "true"}
    if admission:
        data["admission"] = json.dumps(admission)
    payload = (FIXTURES / f"phase06_{name}.csv").read_bytes()
    source = {"file": (f"phase06-{uuid4()}.csv", payload, "text/csv")}
    uploaded = (
        app.post(PREFIX + "/uploads/preview", data=data, files=source)
        .raise_for_status()
        .json()
    )
    command = {
        "upload_id": uploaded["upload_id"],
        "name": f"Phase06 synthetic {name}",
        "mapping": uploaded["suggested_mapping"],
        "property_profile": profile,
    }
    job = app.post(PREFIX + "/imports", json=command).raise_for_status().json()
    result = wait_for(
        lambda: app.get(PREFIX + "/imports/" + job["job_id"]), {"committed", "failed"}
    )
    assert result["status"] == "committed", result
    return job, command, source


def test_house_registry_market_and_ai(client):
    app, _ = client
    job, _, _ = import_fixture(app, "houses", {"default_type": "residential_house"})
    path = PREFIX + "/datasets/" + job["dataset_version_id"]
    result = (
        app.get(path + "/analytics?property_type=residential_house")
        .raise_for_status()
        .json()
    )
    assert result["count"] == 3 and result["median_price"] == 11_000_000
    assert sum(x["count"] for x in result["attributes"]["floors"]) == 3
    details = app.get(path + "/records/1").raise_for_status().json()
    assert details["property_data"]["attributes"]["house_area"]["value"] == 120
    run = (
        app.post(
            PREFIX + "/ai/runs",
            json={
                "dataset_version_id": job["dataset_version_id"],
                "source_rows": [1],
                "mode": "rules",
                "request_key": str(uuid4()),
            },
        )
        .raise_for_status()
        .json()
    )
    result = wait_for(
        lambda: app.get(PREFIX + "/ai/runs/" + run["id"]), {"completed", "failed"}
    )
    assert result["status"] == "completed", result
    values = {
        row["attribute"]: row["normalized_value"]
        for row in result["targets"][0]["candidates"]
    }
    assert (
        values["electricity"] == "connected"
        and values["land_electricity"] == "boundary"
    )


def test_mixed_governance_relationship_and_segments(client):
    app, url = client
    path = FIXTURES / "phase06_mixed.csv"
    with path.open(encoding="utf-8") as source:
        width, *rows = csv.reader(source, delimiter=";")
        assert all(len(row) == len(width) for row in rows)
    admission = {
        "source_name": "Synthetic rights fixture",
        "acquired_on": date.today().isoformat(),
        "provenance": "Artificial test observations",
        "usage_basis": "Authored fixtures for local verification",
        "attest_local": True,
    }
    job, command, source = import_fixture(app, "mixed", {}, admission)
    version = PREFIX + "/datasets/" + job["dataset_version_id"]
    assert (
        app.post(
            PREFIX + "/uploads/preview", data={"synthetic": "false"}, files=source
        ).status_code
        == 422
    )
    assert app.post(PREFIX + "/imports", json=command).json()["reused"]
    scoped = app.get(version + "/analytics").raise_for_status().json()
    assert scoped["property_counts"] == {
        "apartment": 1,
        "residential_house": 1,
        "land_parcel": 2,
        "unknown": 1,
    }
    assert scoped["mean_price"] is None
    land = (
        app.get(version + "/analytics?property_type=land_parcel")
        .raise_for_status()
        .json()
    )
    assert land["mean_price_per_sotka"] == land["median_price_per_sotka"] == 300_000
    house = app.get(version + "/records/2").raise_for_status().json()
    plot = app.get(version + "/records/3").raise_for_status().json()
    assert house["listing_id"] != plot["listing_id"] and house["relationships"] == []
    review = {
        "number": "00:99:0123456:8",
        "object_type": "land_parcel",
        "source_reference": "Учебная выписка",
        "evidence": "Номер указан в синтетическом документе.",
        "checked_on": date.today().isoformat(),
    }
    route = version + "/records/3/cadastral-reviews"
    assert (
        app.post(route, json={**review, "status": "object_matched"}).status_code == 409
    )
    assert (
        app.post(route, json={**review, "status": "externally_verified"}).status_code
        == 201
    )
    assert (
        app.post(route, json={**review, "status": "object_matched"}).status_code == 201
    )
    assert {
        row["status"]
        for row in app.get(version + "/records/3").json()["cadastral_reviews"]
    } == {"externally_verified", "object_matched"}
    assert app.get(version).json()["source_admission"]["external_ai"] == "restricted"
    assert house["property_data"]["spatial"]["geometry"]["coordinates"] == [30.2, 59.2]
    payload = {
        "building_row": 2,
        "parcel_row": 3,
        "reference": "Synthetic check fixture",
        "evidence": "Explicit demonstration document for the linked pair.",
        "status": "externally_verified",
    }
    assert (
        app.post(version + "/property-relationships", json=payload).status_code == 422
    )
    payload["checked_on"] = date.today().isoformat()
    assert (
        app.post(
            version + "/property-relationships", json={**payload, "parcel_row": 1}
        ).status_code
        == 422
    )
    assert (
        app.post(version + "/property-relationships", json=payload).status_code == 201
    )
    assert (
        app.get(version + "/records/2").json()["relationships"][0]["status"]
        == "externally_verified"
    )
    with db.connect(url.get_secret_value()) as conn:
        admission = conn.execute(
            """SELECT a.external_ai,a.public_distribution,p.allow_export FROM reip.source_admission a JOIN reip.source_permission p ON p.id=a.id JOIN reip.dataset_version v ON v.permission_id=p.id WHERE v.id=%s""",
            (job["dataset_version_id"],),
        ).fetchone()
        assert admission == {
            "external_ai": "restricted",
            "public_distribution": "restricted",
            "allow_export": False,
        }
    assert app.post(version + "/revoke-local-admission").json()["status"] == "revoked"
    assert app.get(version + "/records").status_code == 403
    assert app.post(version + "/semantic/index").status_code == 403
    assert app.post(PREFIX + "/imports", json=command).status_code == 403
