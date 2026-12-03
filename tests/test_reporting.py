from uuid import uuid4

from test_gis import read_version
from test_gis import spatial as spatial_fixture

API = "/api/v1/research"
spatial = spatial_fixture


def test_saved_version_anchor_immutability_and_escaping(spatial):
    version = read_version(spatial)
    title = "<script>Паспорт контрольной записи</script>"
    params = {
        "kind": "passport",
        "title": title,
        "dataset_version_id": version,
        "source_row": 1,
    }
    first = spatial.post(API + "/reports", json=params).raise_for_status().json()
    again = (
        spatial.post(API + f"/reports/{first['definition_id']}/versions", json=params)
        .raise_for_status()
        .json()
    )
    changed = (
        spatial.post(
            API + f"/reports/{first['definition_id']}/versions",
            json={**params, "title": "Паспорт · новая версия"},
        )
        .raise_for_status()
        .json()
    )
    assert again["reused"] and again["id"] == first["id"]
    assert changed["version"] == 2 and changed["sha256"] != first["sha256"]
    route = API + f"/reports/versions/{first['id']}"
    assert spatial.get(route).raise_for_status().json()["document"]["title"] == title
    html = spatial.get(route + "/export/html").raise_for_status()
    assert "&lt;script&gt;" in html.text and "<script>" not in html.text
    assert "выписку ЕГРН" in html.text
    assert (
        spatial.post(
            API + f"/reports/{first['definition_id']}/versions",
            json={**params, "source_row": 2},
        ).status_code
        == 409
    )


def test_export_permission_and_revocation(spatial):
    admission = {
        "source_name": "Авторский набор проверки прав " + str(uuid4()),
        "acquired_on": "2025-01-01",
        "provenance": "Авторские тестовые строки GIS.",
        "usage_basis": "Локальная проверка приложения.",
        "attest_local": True,
        "external_ai": "restricted",
        "public_distribution": "restricted",
    }
    version = read_version(spatial, admission)
    saved = (
        spatial.post(
            API + "/reports",
            json={
                "kind": "quality",
                "title": "Проверка прав локальных данных",
                "dataset_version_id": version,
            },
        )
        .raise_for_status()
        .json()
    )
    route = API + f"/reports/versions/{saved['id']}"
    assert spatial.get(route).status_code == 200
    assert spatial.get(route + "/export/json").status_code == 403
    assert (
        spatial.post(API + f"/datasets/{version}/revoke-local-admission").status_code
        == 200
    )
    assert spatial.get(route).status_code == 403
    assert spatial.get(route + "/export/html").status_code == 403
    items = spatial.get(API + "/reports").raise_for_status().json()["items"]
    assert saved["id"] not in {entry["id"] for entry in items}
