"""T-07-001…004: geometry admission, real PostGIS, spatial API and revocation."""

import csv
import io
import json
import os
from copy import deepcopy
from datetime import date
from time import monotonic, sleep
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from backend.reip import db
from backend.reip.config import PROJECT_ROOT, Settings
from backend.reip.gis_geometry import (
    GeometryError,
    coordinate_status,
    validate_feature_collection,
)
from backend.reip.main import create_app

FIXTURES = PROJECT_ROOT / "tests/fixtures/synthetic"
API = "/api/v1/research"
GIS = API + "/gis/v1"


def test_coordinate_diagnostics_and_geojson_shape():
    assert coordinate_status(59, 30, "59", "30") == "listing_reported"
    assert coordinate_status(None, 60, "120", "60") == "suspected_swap"
    assert coordinate_status(30, 59, "30", "59", order="lon_lat") == "suspected_swap"
    assert coordinate_status(59, 30, "59", "30", crs="EPSG:3395") == "unknown_crs"
    assert coordinate_status(None, 30, "", "30") == "missing"
    assert coordinate_status(None, 200, "59", "200") == "invalid"
    valid = json.loads(
        (FIXTURES / "phase07_overlay.geojson").read_text(encoding="utf-8")
    )
    assert [item["kind"] for item in validate_feature_collection(valid)] == [
        "Polygon",
        "MultiPolygon",
        "Point",
    ]
    with pytest.raises(GeometryError, match="unknown_crs"):
        validate_feature_collection({**valid, "crs": {"type": "name"}})
    broken = deepcopy(valid)
    broken["features"][0]["geometry"]["coordinates"][0].pop()
    with pytest.raises(GeometryError, match="invalid_ring"):
        validate_feature_collection(broken)
    broken = deepcopy(valid)
    broken["features"][0]["geometry"] = None
    with pytest.raises(GeometryError, match="empty_geometry"):
        validate_feature_collection(broken)


def test_gis_schema_is_optional_for_ordinary_research(tmp_path):
    with TestClient(
        create_app(Settings(data_dir=tmp_path)), base_url="http://127.0.0.1:8000"
    ) as client:
        assert client.get(GIS + "/status").status_code == 503
        spec = client.get("/openapi.json").raise_for_status().json()
        assert GIS + "/datasets/{version_id}/features" in spec["paths"]


@pytest.fixture
def spatial(tmp_path):
    configured = os.environ.get("REIP_TEST_DATABASE_URL") or dotenv_values(
        PROJECT_ROOT / "data/gis-runtime/active.env", interpolate=False
    ).get("REIP_TEST_DATABASE_URL")
    if not configured or conninfo_to_dict(configured).get("dbname") != "reip_test":
        pytest.skip("Dedicated PostGIS test database unavailable")
    with db.connect(configured) as conn:
        if (
            conn.execute(
                "SELECT 1 FROM pg_extension WHERE extname='postgis'"
            ).fetchone()
            is None
        ):
            pytest.skip("PostGIS extension is unavailable")
    db.migrate(configured)
    assert db.migrate(configured) == []
    with TestClient(
        create_app(Settings(database_url=configured, data_dir=tmp_path)),
        base_url="http://127.0.0.1:8000",
    ) as client:
        yield client


def read_version(client, admission=None, *, content=None, accepted=6):
    file = FIXTURES / "phase07_map.csv"
    with file.open(encoding="utf-8") as source:
        header, *rows = csv.reader(source, delimiter=";")
        assert all(len(row) == len(header) for row in rows)
    form = {"synthetic": "false" if admission else "true"}
    if admission:
        form["admission"] = json.dumps(admission)
    preview = (
        client.post(
            API + "/uploads/preview",
            data=form,
            files={
                "file": (
                    f"gis-synthetic-{uuid4()}.csv",
                    (file.read_bytes() if content is None else content),
                    "text/csv",
                )
            },
        )
        .raise_for_status()
        .json()
    )
    command = {
        "upload_id": preview["upload_id"],
        "name": "GIS verification fixture",
        "mapping": preview["suggested_mapping"],
        "property_profile": {},
    }
    job = client.post(API + "/imports", json=command).raise_for_status().json()
    deadline = monotonic() + 10
    while monotonic() < deadline:
        state = client.get(API + "/imports/" + job["job_id"]).raise_for_status().json()
        if state["status"] == "committed":
            assert state["accepted"] == accepted
            return job["dataset_version_id"]
        if state["status"] == "failed":
            pytest.fail(state["error_code"])
        sleep(0.05)
    pytest.fail("Synthetic import timed out")


def test_feature_dataset_parquet_round_trip(spatial):
    identity = read_version(spatial)
    url = API + "/features"
    command = {
        "dataset_version_id": identity,
        "property_type": "apartment",
        "feature_ids": ["area_m2", "rooms", "offer_price_per_m2"],
    }
    preview = spatial.post(url + "/preview", json=command).raise_for_status().json()
    first = spatial.post(url + "/datasets", json=command).raise_for_status().json()
    again = spatial.post(url + "/datasets", json=command).raise_for_status().json()
    result = (
        spatial.get(url + "/datasets/" + first["id"], params={"export": True})
        .raise_for_status()
        .json()
    )
    assert first["id"] == again["id"] and again["reused"]
    assert first["manifest_sha256"] == result["recipe_sha256"]
    assert result["items"] == preview["items"]
    assert len(result["items"]) == first["artifact"]["row_count"]
    assert spatial.get(url + "/catalogue").raise_for_status().json()["builtins"]


def _math_control(spatial, *, admission=None):
    fixture = (FIXTURES / "phase07_map.csv").read_text(encoding="utf-8")
    identity = read_version(
        spatial, admission, content=fixture.replace("GIS-", uuid4().hex + "-").encode()
    )
    entry = (
        spatial.post(
            API + "/features/datasets",
            json={
                "dataset_version_id": identity,
                "property_type": "apartment",
                "feature_ids": ["area_m2", "offer_price"],
            },
        )
        .raise_for_status()
        .json()
    )
    return identity, {
        "name": "Контрольная формула",
        "model_type": "formula",
        "feature_dataset_id": entry["id"],
        "property_type": "apartment",
        "features": ["area_m2"],
        "expression": "area_m2 * factor",
        "output_unit": "m²",
        "parameters": {"factor": {"value": 2.0, "minimum": 1, "maximum": 4}},
    }


def _wait_math(client, identity):
    url = f"{API}/math/executions/{identity}"
    deadline = monotonic() + 25
    while monotonic() < deadline:
        job = client.get(url).raise_for_status().json()
        if job["status"] in {"completed", "failed", "stopped"}:
            assert job["status"] == "completed", job["error_code"]
            return job
        sleep(0.08)
    pytest.fail("Math calculation timed out")


def test_math_registry_idempotence_version_and_comparison(spatial):
    from backend.reip.storage import ArtifactStore

    _, model = _math_control(spatial)
    root = API + "/math"
    invalid = spatial.post(
        root + "/definitions/preview", json={**model, "output_unit": "m"}
    )
    assert invalid.json()["code"] == "math_output_unit_mismatch"
    leaking = spatial.post(
        root + "/definitions",
        json={
            "definition": {
                **model,
                "features": ["offer_price"],
                "purpose": "predictive",
                "expression": "offer_price",
                "currency": "RUB",
                "output_unit": "RUB",
            }
        },
    )
    assert leaking.json()["code"] == "ml_feature_leakage"
    first = (
        spatial.post(root + "/definitions", json={"definition": model, "draft": True})
        .raise_for_status()
        .json()
    )
    request = {"definition_id": first["id"], "source_rows": [1]}
    assert spatial.post(root + "/executions", json=request).status_code == 409
    decision = {
        "status": "validated",
        "author": "Tester",
        "note": "Independent example",
    }
    assert (
        spatial.post(root + "/definitions/" + first["id"] + "/status", json=decision)
        .raise_for_status()
        .json()["status"]
        == "validated"
    )
    second = (
        spatial.post(
            root + "/definitions/" + first["model_id"] + "/versions",
            json={"definition": {**model, "expression": "area_m2 * 3"}},
        )
        .raise_for_status()
        .json()
    )
    assert second["version"] == 2 and second["id"] != first["id"]
    assert (
        spatial.get(root + "/definitions/" + first["id"]).json()["definition_sha256"]
        == first["definition_sha256"]
    )
    with ArtifactStore(spatial.app.state.settings.data_dir).inference_slot():
        queued = (
            spatial.post(root + "/executions", json=request).raise_for_status().json()
        )
        assert queued["status"] == "queued"
        assert (
            spatial.post(root + "/executions/" + queued["id"] + "/stop").json()[
                "status"
            ]
            == "stopped"
        )
    main = spatial.post(root + "/executions", json=request).raise_for_status().json()
    result = _wait_math(spatial, main["id"])
    assert result["result"]["report"]["mean"] == 108.0
    replay = spatial.post(root + "/executions", json=request).raise_for_status().json()
    assert replay["reused"] and replay["id"] == main["id"]
    assert (
        "108.0"
        in spatial.get(root + "/executions/" + main["id"] + "/rows?export=csv").text
    )
    options = []
    for scenario in (
        {"name": "Base", "kind": "baseline"},
        {"name": "Raised", "kind": "alternative", "parameters": {"factor": 3.0}},
    ):
        options.append(
            spatial.post(
                root + "/scenarios",
                json={"definition_id": first["id"], "scenario": scenario},
            )
            .raise_for_status()
            .json()
        )
    contrast = (
        spatial.post(
            root + "/executions",
            json={
                **request,
                "scenario_id": options[0]["id"],
                "alternative_id": options[1]["id"],
            },
        )
        .raise_for_status()
        .json()
    )
    difference = _wait_math(spatial, contrast["id"])["result"]["report"]["comparison"]
    assert (
        difference["mean_delta"] == 54
        and difference["examples"][0]["relative_pct"] == 50
    )
    sensitivity = (
        spatial.post(
            root + "/executions",
            json={
                **request,
                "sweeps": [
                    {
                        "field": "parameters",
                        "key": "factor",
                        "minimum": 1,
                        "maximum": 3,
                        "step": 1,
                    }
                ],
            },
        )
        .raise_for_status()
        .json()
    )
    effects = _wait_math(spatial, sensitivity["id"])["result"]["report"]["sensitivity"][
        0
    ]
    assert [item["absolute"] for item in effects["points"]] == [-54, 0, 54]
    assert (
        spatial.post(
            root + "/definitions/" + first["id"] + "/status",
            json={**decision, "status": "reviewed"},
        ).json()["status"]
        == "reviewed"
    )


def test_math_read_execute_and_export_lose_source_permission(spatial):
    admission = {
        "source_name": "Synthetic math fixture",
        "acquired_on": date.today().isoformat(),
        "provenance": "Independent authored synthetic records",
        "usage_basis": "Local authority test",
        "attest_local": True,
    }
    source, model = _math_control(spatial, admission=admission)
    root = API + "/math"
    definition = (
        spatial.post(root + "/definitions", json={"definition": model})
        .raise_for_status()
        .json()
    )
    command = {"definition_id": definition["id"], "source_rows": [1]}
    job = spatial.post(root + "/executions", json=command).raise_for_status().json()
    completed = _wait_math(spatial, job["id"])
    assert completed["export_allowed"] is False
    assert (
        spatial.get(root + "/executions/" + job["id"] + "/rows?export=json").status_code
        == 403
    )
    spatial.post(f"{API}/datasets/{source}/revoke-local-admission").raise_for_status()
    assert spatial.get(root + "/executions/" + job["id"]).status_code == 403
    assert spatial.get(root + "/executions/" + job["id"] + "/rows").status_code == 403
    assert spatial.post(root + "/executions", json=command).status_code == 403


def test_spatial_projection_bounds_filters_and_ordinary_registry(spatial):
    identifier = read_version(spatial)
    assert spatial.get(GIS + "/status").json()["status"] == "ready"
    prefix = f"{GIS}/datasets/{identifier}"
    small = (
        spatial.get(prefix + "/features", params={"limit": 2}).raise_for_status().json()
    )
    assert [
        small[k]
        for k in ("matching", "in_view", "displayed", "unmapped", "next_after_row")
    ] == [6, 3, 2, 3, 2]
    assert small["validation"] == {
        "listing_reported": 3,
        "unknown_crs": 1,
        "suspected_swap": 1,
        "missing": 1,
    }
    assert small["features"][0]["geometry"]["coordinates"] == [30.2004, 59.2001]
    tail = (
        spatial.get(prefix + "/features", params={"after_row": 2})
        .raise_for_status()
        .json()
    )
    assert [x["properties"]["source_row"] for x in tail["features"]] == [3]
    local = (
        spatial.get(
            prefix + "/features",
            params={
                "bbox": "30.201,59.2002,30.202,59.2005",
                "property_type": "land_parcel",
                "min_land_area": 700,
                "max_price": 3e6,
            },
        )
        .raise_for_status()
        .json()
    )
    assert local["in_view"] == 1 and local["displayed"] == 1
    assert (
        spatial.get(prefix + "/features", params={"bbox": "30,91,31,92"}).status_code
        == 422
    )
    assert (
        spatial.get(
            prefix + "/features", params={"min_price": 100, "max_price": 50}
        ).status_code
        == 422
    )
    assert (
        spatial.get(f"{API}/datasets/{identifier}/records")
        .raise_for_status()
        .json()["total"]
        == 6
    )


def layer_body(document):
    return {
        "name": "Synthetic overlay",
        "source_reference": "Authored test geometry",
        "license_note": "Local synthetic fixture",
        "accuracy": "declared",
        "synthetic": True,
        "allow_local": True,
        "document": document,
    }


def test_real_topology_layer_versions_and_geodesic_area(spatial):
    identifier = read_version(spatial)
    prefix = f"{GIS}/datasets/{identifier}/layers"
    content = json.loads(
        (FIXTURES / "phase07_overlay.geojson").read_text(encoding="utf-8")
    )
    result = spatial.post(prefix, json=layer_body(content)).raise_for_status().json()
    assert result["version"] == 1 and result["count"] == 3
    assert (
        spatial.post(prefix, json=layer_body(content))
        .raise_for_status()
        .json()["reused"]
    )
    resultset = (
        spatial.get(
            prefix + f"/{result['id']}/features", params={"geometry_type": "Polygon"}
        )
        .raise_for_status()
        .json()
    )
    feature = resultset["features"][0]
    assert feature["properties"]["property_type"] == "land_parcel"
    assert 500 < feature["properties"]["geometry_area_m2"] < 5000
    duplicate = {"type": "FeatureCollection", "features": [content["features"][0]] * 2}
    assert (
        spatial.post(prefix, json=layer_body(duplicate)).json()["code"]
        == "gis_duplicate_geometry"
    )
    bad = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[30, 59], [31, 60], [31, 59], [30, 60], [30, 59]]],
                },
                "properties": {},
            }
        ],
    }
    assert (
        spatial.post(prefix, json=layer_body(bad)).json()["code"]
        == "gis_invalid_topology"
    )
    changed = deepcopy(content)
    changed["features"][2]["properties"]["label"] = "Revised synthetic reference"
    assert (
        spatial.post(prefix, json=layer_body(changed))
        .raise_for_status()
        .json()["version"]
        == 2
    )
    assert len(spatial.get(prefix).raise_for_status().json()["items"]) == 2


def test_revoked_dataset_and_layer_admission(spatial):
    identifier = read_version(
        spatial,
        {
            "source_name": "Synthetic test passport",
            "acquired_on": date.today().isoformat(),
            "provenance": "Authored synthetic input fixture",
            "usage_basis": "Local verification only",
            "attest_local": True,
        },
    )
    prefix = f"{GIS}/datasets/{identifier}"
    assert spatial.get(prefix + "/features").raise_for_status().json()["displayed"] == 3
    content = json.loads(
        (FIXTURES / "phase07_overlay.geojson").read_text(encoding="utf-8")
    )
    assert spatial.post(prefix + "/layers", json=layer_body(content)).status_code == 403
    assert (
        spatial.post(f"{API}/datasets/{identifier}/revoke-local-admission").status_code
        == 200
    )
    assert spatial.get(prefix + "/features").status_code == 403
    assert spatial.get(prefix + "/layers").status_code == 403


def test_layer_catalogue_new_geometry_types_and_revocation(spatial):
    version = read_version(spatial)
    path = f"{GIS}/datasets/{version}/layers"
    document = json.loads(
        (FIXTURES / "phase074_base.geojson").read_text(encoding="utf-8")
    )
    body = {**layer_body(document), "category": "base"}
    created = spatial.post(path, json=body).raise_for_status().json()
    layer = spatial.get(path).raise_for_status().json()["items"][0]
    assert (
        layer["permission_status"],
        layer["category"],
        layer["crs"],
        layer["object_count"],
    ) == ("admitted", "base", "EPSG:4326", 4)
    assert sorted(layer["geometry_types"]) == [
        "LineString",
        "MultiLineString",
        "MultiPoint",
        "Polygon",
    ]
    assert layer["bounds"][0] < layer["bounds"][2] and len(layer["source_sha256"]) == 64
    endpoint = path + "/" + created["id"]
    lines = (
        spatial.get(endpoint + "/features", params={"geometry_type": "LineString"})
        .raise_for_status()
        .json()
    )
    assert (
        len(lines["features"]) == 1
        and lines["features"][0]["properties"]["geometry_area_m2"] is None
    )
    broken = deepcopy(body)
    broken["document"]["features"][1]["geometry"]["coordinates"] = [[30, 59], [30, 59]]
    assert spatial.post(path, json=broken).json()["code"] == "invalid_line"
    spatial.post(endpoint + "/revoke").raise_for_status()
    assert spatial.get(endpoint + "/features").status_code == 404
    assert spatial.get(path).json()["items"][0]["permission_status"] == "revoked"
    assert spatial.post(path, json=body).status_code == 409


def test_cadastral_competing_candidates_review_and_building_land(spatial):
    version = read_version(spatial)
    endpoint = f"{GIS}/datasets/{version}"
    document = json.loads(
        (FIXTURES / "phase074_cadastral.geojson").read_text(encoding="utf-8")
    )
    data = {
        **layer_body(document),
        "category": "cadastral",
        "observed_on": "2026-12-02",
    }
    dup = deepcopy(data)
    dup["document"]["features"][2]["properties"]["cadastral"]["number"] = (
        "00:99:0123456:11"
    )
    assert spatial.post(endpoint + "/layers", json=dup).status_code == 422
    layer = (
        spatial.post(endpoint + "/layers", json=data).raise_for_status().json()["id"]
    )
    path = endpoint + "/cadastral/2"
    result = spatial.get(path).raise_for_status().json()
    assert result["candidate_count"] == 3 and result["reviews"] == []
    assert result["candidates"][0]["signals"]["address_match"]
    assert result["candidates"][0]["signals"]["point_covered"]
    assert result["candidates"][0]["signals"]["type_match"]
    assert result["candidates"][0]["signals"]["boundary_distance_m"] > 0
    land = spatial.get(endpoint + "/cadastral/3").raise_for_status().json()
    assert land["candidates"][0]["signals"]["number_match"]
    assert "00:99:0123456:8" in {
        item["cadastral_number"] for item in land["references"]
    }
    evidence = {
        "checked_on": "2026-12-02",
        "source_reference": "Учебный источник",
        "evidence": "Доказательство из учебного файла",
    }
    target = {**evidence, "layer_id": layer, "ordinal": 1}
    assert (
        spatial.post(
            path + "/reviews", json={**target, "status": "operator_confirmed"}
        ).status_code
        == 409
    )
    spatial.post(
        path + "/reviews", json={**target, "status": "externally_checked"}
    ).raise_for_status()
    spatial.post(
        path + "/reviews", json={**target, "status": "operator_confirmed"}
    ).raise_for_status()
    spatial.post(
        path + "/reviews", json={**target, "ordinal": 3, "status": "conflict"}
    ).raise_for_status()
    spatial.post(
        path + "/reviews", json={**target, "ordinal": 2, "status": "rejected"}
    ).raise_for_status()
    link = {
        **evidence,
        "building_layer_id": layer,
        "building_ordinal": 1,
        "parcel_layer_id": layer,
        "parcel_ordinal": 2,
        "status": "operator_confirmed",
    }
    spatial.post(path + "/relationships", json=link).raise_for_status()
    assert (
        spatial.post(
            path + "/relationships", json={**link, "parcel_ordinal": 1}
        ).status_code
        == 409
    )
    decided = spatial.get(path).raise_for_status().json()
    assert decided["relationships"][0]["parcel_number"] == "00:99:0123456:8"
    assert {item["status"] for item in decided["reviews"]} == {
        "externally_checked",
        "operator_confirmed",
        "conflict",
        "rejected",
    }
    spatial.post(endpoint + "/layers/" + layer + "/revoke").raise_for_status()
    revoked = spatial.get(path).raise_for_status().json()
    assert not revoked["candidates"] and all(
        item["source_revoked"] for item in revoked["reviews"]
    )


def test_full_heatmap_typed_price_threshold_and_grid_boundary(spatial):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        [
            "source_listing_id",
            "price",
            "area",
            "property_type",
            "currency",
            "latitude",
            "longitude",
            "observed_at",
        ]
    )
    # EPSG:6933 has its exact x=0 boundary at lon=0. Small +/- values exercise
    # the negative and non-negative half-open cells with the same y coordinate.
    for i in range(501):
        writer.writerow(
            [
                f"SYN-{i}",
                1000000 + i * 1000,
                50,
                "apartment",
                "RUB",
                0.0001,
                0,
                "2026-12-01",
            ]
        )
    writer.writerow(
        ["SYN-West", 2000000, 100, "apartment", "RUB", 0.0001, "-0.00001", "2026-12-01"]
    )
    version = read_version(spatial, content=output.getvalue().encode(), accepted=502)
    prefix = f"{GIS}/datasets/{version}"
    assert (
        spatial.get(prefix + "/features").raise_for_status().json()["displayed"] == 500
    )
    heat = (
        spatial.get(
            prefix + "/heatmap",
            params={
                "mode": "price",
                "metric": "apartment_m2",
                "property_type": "apartment",
                "currency": "RUB",
                "cell_m": 100,
                "min_sample": 5,
                "from_date": "2026-12-01",
                "to_date": "2026-12-01",
            },
        )
        .raise_for_status()
        .json()
    )
    assert heat["summary"]["mapped"] == 502
    west, east = sorted(
        (x["properties"] for x in heat["features"]), key=lambda item: item["x"]
    )
    assert (west["x"], west["observations"], west["median"], west["sample_status"]) == (
        -1,
        1,
        None,
        "insufficient",
    )
    assert (
        east["x"],
        east["observations"],
        east["median"],
        east["mean"],
        east["area_m2"],
    ) == (0, 501, 25000, 25000, 10000)
    assert (east["q1"], east["q3"], east["minimum"], east["maximum"]) == (
        22500,
        27500,
        20000,
        30000,
    )
    density = (
        spatial.get(prefix + "/heatmap", params={"cell_m": 100})
        .raise_for_status()
        .json()
    )
    assert sum(row["properties"]["observations"] for row in density["features"]) == 502
    assert all(row["properties"]["median"] is None for row in density["features"])
    assert (
        spatial.get(
            prefix + "/heatmap", params={"mode": "price", "currency": "RUB"}
        ).status_code
        == 422
    )
    assert (
        spatial.get(
            prefix + "/heatmap",
            params={
                "mode": "price",
                "metric": "land_sotka",
                "currency": "RUB",
                "property_type": "apartment",
            },
        ).status_code
        == 422
    )
    more = (
        spatial.get(
            prefix + "/heatmap", params={"cell_m": 100, "cell_x": 0, "cell_y": 0}
        )
        .raise_for_status()
        .json()
    )
    assert (
        more["total"] == 501
        and len(more["items"]) == 100
        and more["next_after_row"] == 100
    )
    assert (
        spatial.get(prefix + "/heatmap", params={"from_date": "2026-12-03"})
        .raise_for_status()
        .json()["summary"]["mapped"]
        == 0
    )


def test_house_and_parcel_price_denominators(spatial):
    records = (
        b"source_listing_id,price,house_area,land_area,land_area_unit,property_type,currency,latitude,longitude\n"
        b"H1,9000000,90,6,sotka,residential_house,RUB,59.2,30.2\n"
        b"H2,12000000,100,6,sotka,residential_house,RUB,59.2,30.2\n"
        b"L1,1800000,,6,sotka,land_parcel,RUB,59.2,30.2\n"
        b"L2,3200000,,8,sotka,land_parcel,RUB,59.2,30.2\n"
    )
    version = read_version(spatial, content=records, accepted=4)
    path = f"{GIS}/datasets/{version}/heatmap"
    for segment, metric, expected in (
        ("residential_house", "building_m2", 110_000),
        ("land_parcel", "land_sotka", 350_000),
    ):
        params = {
            "mode": "price",
            "currency": "RUB",
            "property_type": segment,
            "metric": metric,
            "min_sample": 2,
        }
        data = spatial.get(path, params=params).raise_for_status().json()
        assert data["summary"]["mapped"] == 2
        assert data["features"][0]["properties"]["median"] == expected
        hidden = (
            spatial.get(path, params={**params, "min_sample": 5})
            .raise_for_status()
            .json()
        )
        assert hidden["features"][0]["properties"]["median"] is None


def test_basemap_catalogue_integrity_range_and_resource_allowlist(tmp_path):
    from hashlib import sha256

    archive = b"PMTiles" + bytes([3]) + bytes(range(256)) * 100
    tag = sha256(archive).hexdigest()
    directory = tmp_path / "basemaps" / "local-pilot"
    glyphs = directory / "glyphs"
    glyphs.mkdir(parents=True)
    (directory / "map.pmtiles").write_bytes(archive)
    (glyphs / "1024-1279.pbf").write_bytes(b"glyph-wire-test")
    manifest = {
        "id": "local-pilot",
        "name": "Controlled PMTiles response",
        "version": "fixture-1",
        "reference": "Local synthetic bytes",
        "license": "ODbL-1.0",
        "sha256": tag,
        "bytes": len(archive),
        "bounds": [29, 59, 30, 61],
        "minzoom": 10,
        "maxzoom": 15,
        "glyphs": ["0-255.pbf", "1024-1279.pbf"],
        "sprites": False,
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    prefix = API + "/basemaps"
    with TestClient(
        create_app(Settings(data_dir=tmp_path)), base_url="http://127.0.0.1:8000"
    ) as client:
        assert len(client.get(prefix).raise_for_status().json()["items"]) == 1
        path = prefix + "/local-pilot/map.pmtiles"
        checked = client.get(path, headers={"Range": "bytes=16-47"})
        assert checked.status_code == 206 and checked.content == archive[16:48]
        assert checked.headers["content-range"] == f"bytes 16-47/{len(archive)}"
        assert checked.headers["etag"] == chr(34) + tag + chr(34)
        assert client.head(path).headers["content-length"] == str(len(archive))
        assert (
            client.get(path).status_code == 416
            and client.get(path, headers={"Range": "bytes=0-3,8-11"}).status_code == 416
        )
        assert (
            client.get(
                prefix + "/local-pilot/glyphs/Noto%20Sans%20Regular/1024-1279.pbf"
            ).status_code
            == 200
        )
        assert (
            client.get(
                prefix + "/local-pilot/glyphs/another-font/1024-1279.pbf"
            ).status_code
            == 404
        )
        assert (
            client.get(
                prefix + "/missing/map.pmtiles", headers={"Range": "bytes=0-127"}
            ).status_code
            == 404
        )
        (directory / "map.pmtiles").write_bytes(archive[:-1] + b"x")
        assert client.get(path, headers={"Range": "bytes=0-127"}).status_code == 404


def test_spatial_boundaries_geodesic_buffer_and_full_segments(spatial):
    data = b"""source_listing_id,price,area,property_type,currency,latitude,longitude
A,1000000,50,apartment,RUB,0,0
B,2000000,50,apartment,RUB,0,0.002
C,3000000,50,apartment,RUB,0,0.003
D,4000000,50,apartment,RUB,0,0.004
"""
    version = read_version(spatial, content=data, accepted=4)
    endpoint = f"{GIS}/datasets/{version}/spatial/selection"
    short = (
        spatial.post(
            endpoint, json={"mode": "circle", "center": [0, 0], "radius_m": 250}
        )
        .raise_for_status()
        .json()
    )
    assert short["method"] == "geography-spheroid" and short["counts"]["selected"] == 2
    assert short["geometry"]["type"] == "Polygon"
    big = (
        spatial.post(
            endpoint, json={"mode": "circle", "source_row": 1, "radius_m": 500}
        )
        .raise_for_status()
        .json()
    )
    assert (
        big["counts"]["selected"] == 4
        and big["segments"][0]["price"]["median"] == 2500000
    )
    rect = (
        spatial.post(
            endpoint, json={"mode": "rectangle", "bbox": "0,-0.001,0.002,0.001"}
        )
        .raise_for_status()
        .json()
    )
    assert [x["source_row"] for x in rect["items"]] == [1, 2]
    polygon = {
        "mode": "polygon",
        "rings": [
            [[-0.001, -0.001], [0.003, -0.001], [0.003, 0.001], [-0.001, -0.001]]
        ],
    }
    assert (
        spatial.post(endpoint, json=polygon)
        .raise_for_status()
        .json()["counts"]["selected"]
        == 2
    )
    assert (
        spatial.post(
            endpoint, json={"mode": "circle", "center": [0, 0], "radius_m": 10001}
        ).status_code
        == 422
    )


def test_spatial_infrastructure_features_coverage_history_and_revocation(spatial):
    version = read_version(spatial)
    base = f"{GIS}/datasets/{version}"
    body = layer_body(
        json.loads(
            (FIXTURES / "phase075_infrastructure.geojson").read_text(encoding="utf-8")
        )
    )
    body.update(
        category="transport",
        coverage_bounds=[30.27, 59.916, 30.36, 59.965],
        complete_coverage=True,
        infrastructure_types=["rail"],
        observed_on="2026-12-02",
    )
    layer = spatial.post(base + "/layers", json=body).raise_for_status().json()["id"]
    admin_doc = json.loads(
        (FIXTURES / "phase075_administrative.geojson").read_text(encoding="utf-8")
    )
    admin = (
        spatial.post(
            base + "/layers",
            json={
                **layer_body(admin_doc),
                "name": "Admin fixture",
                "category": "administrative",
            },
        )
        .raise_for_status()
        .json()["id"]
    )
    selection = (
        spatial.post(
            base + "/spatial/selection",
            json={
                "mode": "administrative",
                "admin_layer_id": admin,
                "admin_ordinal": 1,
                "layer_ids": [layer],
            },
        )
        .raise_for_status()
        .json()
    )
    assert (
        selection["infrastructure_intersections"]
        and selection["counts"]["selected"] == 0
    )
    request = {
        "center": [30.313, 59.937],
        "layer_ids": [layer, admin],
        "radius_m": 1000,
    }
    data = (
        spatial.post(base + "/spatial/features", json=request).raise_for_status().json()
    )
    run = data["run_id"]
    assert (
        spatial.get(base + "/spatial/features/" + run)
        .raise_for_status()
        .json()["method_version"]
        == "spatial-v1"
    )
    features = {item["name"]: item for item in data["features"]}
    assert data["infrastructure"]["rail"]["count"] == 0
    assert data["infrastructure"]["metro"]["count"] == 1
    assert features["distance_to_metro_m"]["value"] == pytest.approx(55.85, abs=0.25)
    assert features["schools_within_1000m"]["value"] == 2
    assert features["administrative_area"]["value"] == "Вымышленный испытательный округ"
    assert features["local_median_offer_price"]["value"] is None
    assert features["distance_to_school_m"]["sources"][0]["id"] == layer
    missing = (
        spatial.post(base + "/spatial/features", json={"source_row": 4})
        .raise_for_status()
        .json()
    )
    assert all(item["value"] is None for item in missing["features"])
    spatial.post(base + "/layers/" + layer + "/revoke").raise_for_status()
    assert spatial.get(base + "/spatial/features/" + run).status_code == 403
    assert spatial.post(base + "/spatial/features", json=request).status_code == 403
