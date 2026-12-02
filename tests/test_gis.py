"""T-07-001…004: geometry admission, real PostGIS, spatial API and revocation."""

import csv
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


def read_version(client, admission=None):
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
                "file": (f"gis-synthetic-{uuid4()}.csv", file.read_bytes(), "text/csv")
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
            assert state["accepted"] == 6
            return job["dataset_version_id"]
        if state["status"] == "failed":
            pytest.fail(state["error_code"])
        sleep(0.05)
    pytest.fail("Synthetic import timed out")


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
