import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.reip import config, main
from backend.reip.config import Settings

API_ORIGIN = "http://127.0.0.1:8000"
FRONTEND_ORIGIN = "http://localhost:5173"


def test_environment_overrides_local_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("REIP_DATA_DIR", raising=False)
    monkeypatch.delenv("REIP_FRONTEND_ORIGINS", raising=False)
    monkeypatch.setenv("REIP_DATABASE_URL", "postgresql://user:private@127.0.0.1/reip")
    (tmp_path / ".env").write_text(
        "REIP_DATA_DIR=local_data\n"
        "REIP_DATABASE_URL=postgresql://from-file\n"
        "REIP_FRONTEND_ORIGINS=http://127.0.0.1:5173,http://localhost:5173\n",
        encoding="utf-8",
    )
    settings = Settings.from_env()

    assert settings.data_dir == tmp_path / "local_data"
    assert settings.frontend_origins == config.DEFAULT_FRONTEND_ORIGINS
    assert settings.database_url is not None
    assert (
        settings.database_url.get_secret_value()
        == "postgresql://user:private@127.0.0.1/reip"
    )
    assert "private" not in str(settings)


@pytest.mark.parametrize(
    "origin", ["*", "https://example.com", "http://localhost:5173/path"]
)
def test_frontend_origins_must_be_loopback(origin: str):
    with pytest.raises(ValidationError):
        Settings(frontend_origins=(origin,))


@pytest.mark.parametrize(
    ("configured", "database_ok", "storage_ok", "database_status", "http_status"),
    [
        (False, False, True, "unconfigured", 503),
        (True, False, True, "unavailable", 503),
        (True, True, False, "ok", 503),
        (True, True, True, "ok", 200),
    ],
)
def test_readiness_requires_storage_and_database(
    configured: bool,
    database_ok: bool,
    storage_ok: bool,
    database_status: str,
    http_status: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    database_url = "postgresql://local-test"
    checked_urls = []

    def check_database(url: str) -> bool:
        checked_urls.append(url)
        return database_ok

    monkeypatch.setattr(main, "check_database", check_database)
    monkeypatch.setattr(
        main, "check_storage", lambda path: path == tmp_path and storage_ok
    )
    monkeypatch.setattr(main.ImportWorker, "start", lambda worker: None)
    app = main.create_app(
        Settings(database_url=database_url if configured else None, data_dir=tmp_path)
    )
    with TestClient(app, base_url=API_ORIGIN) as client:
        health = client.get("/healthz")
        readiness = client.get("/readyz")

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert readiness.status_code == http_status
    assert readiness.json() == {
        "status": "ready" if http_status == 200 else "not_ready",
        "checks": {
            "database": database_status,
            "storage": "ok" if storage_ok else "unavailable",
        },
    }
    assert readiness.headers["Cache-Control"] == "no-store"
    assert checked_urls == ([database_url] if configured else [])


def test_research_contract_and_openapi():
    with TestClient(main.create_app(Settings()), base_url=API_ORIGIN) as client:
        status = client.get("/api/v1/research/status")
        assert status.json() == {"edition": "research", "version": main.API_VERSION}
        assert client.get("/api/v1/public/status").status_code == 404
        documentation = client.get("/docs")
        assert documentation.status_code == 200
        assert '<a href="/openapi.json">' in documentation.text
        schema = client.get("/openapi.json").json()

    assert schema["openapi"].startswith("3.")
    assert {"/healthz", "/readyz", "/api/v1/research/status"} <= set(schema["paths"])
    assert not any(path.startswith("/api/v1/public") for path in schema["paths"])
    assert "503" in schema["paths"]["/readyz"]["get"]["responses"]


def test_local_requests_and_cors():
    app = main.create_app(Settings())
    writes = []

    @app.post("/write")
    def write():
        writes.append(True)
        return {"status": "ok"}

    with TestClient(app, base_url=API_ORIGIN) as client:
        allowed = client.get("/healthz", headers={"Origin": FRONTEND_ORIGIN})
        foreign = client.get("/healthz", headers={"Origin": "https://example.com"})
        denied_host = client.get("/healthz", headers={"Host": "example.com"})
        preflight = client.options(
            "/write",
            headers={
                "Origin": FRONTEND_ORIGIN,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        denied_write = client.post("/write", headers={"Origin": "https://example.com"})
        allowed_write = client.post("/write", headers={"Origin": FRONTEND_ORIGIN})

    assert allowed.headers["Access-Control-Allow-Origin"] == FRONTEND_ORIGIN
    assert foreign.status_code == 200
    assert "Access-Control-Allow-Origin" not in foreign.headers
    assert denied_host.status_code == 400
    assert denied_host.json()["code"] == "invalid_host"
    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == FRONTEND_ORIGIN
    assert denied_write.status_code == 403
    assert denied_write.json()["code"] == "invalid_origin"
    assert allowed_write.status_code == 200
    assert writes == [True]


def test_errors_omit_request_inputs_and_internal_error_details(
    capsys: pytest.CaptureFixture[str],
):
    app = main.create_app(Settings())

    @app.get("/validate")
    def validate(value: int) -> int:
        return value

    @app.get("/raise")
    def unexpected_error():
        raise RuntimeError("internal-secret")

    @app.get("/handled")
    def handled_error():
        raise HTTPException(
            409, detail={"code": "conflict", "message": "Object already exists."}
        )

    with TestClient(app, base_url=API_ORIGIN) as client:
        responses = [
            (client.get("/validate?value=internal-secret"), 422, "validation_error"),
            (client.get("/raise"), 500, "internal_error"),
            (client.get("/handled"), 409, "conflict"),
            (client.get("/internal-secret"), 404, "http_404"),
        ]

    for response, status, code in responses:
        assert response.headers["Content-Type"] == "application/problem+json"
        assert response.status_code == status
        assert "internal-secret" not in response.text
        error = response.json()
        assert error["status"] == status
        assert error["code"] == code
        assert error["title"]
        assert error["request_id"] == response.headers["X-Request-ID"]

    stderr = capsys.readouterr().err
    assert "internal-secret" not in stderr
    logs = [json.loads(line) for line in stderr.splitlines()]
    assert {item["event"] for item in logs} == {"http_request", "request_error"}
    assert {item["request_id"] for item in logs} == {
        response.headers["X-Request-ID"] for response, _, _ in responses
    }
