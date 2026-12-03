"""FastAPI application for the local Research edition."""

import json
import logging
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import gis_cadastral, gis_heatmap, gis_spatial
from .ai import AIWorker
from .ai import router as ai_router
from .basemap import router as basemap_router
from .config import Settings, is_local_authority
from .db import check_database
from .feature_data import router as feature_router
from .gis import router as gis_router
from .imports import ImportWorker
from .imports import router as import_router
from .market_monitoring import router as monitoring_router
from .math_registry import router as math_router
from .ml_registry import MLWorker
from .ml_registry import router as ml_router
from .reporting import router as reporting_router
from .research import router as research_router
from .semantic import router as semantic_router
from .storage import check_storage

API_VERSION = "0.1.0"
RESEARCH_PREFIX = "/api/v1/research"
HTTP_LOGGER = logging.getLogger("reip.http")


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class DependencyChecks(BaseModel):
    database: Literal["ok", "unconfigured", "unavailable"]
    storage: Literal["ok", "unavailable"]


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: DependencyChecks


class ResearchStatus(BaseModel):
    edition: Literal["research"] = "research"
    version: str = API_VERSION


@contextmanager
def _http_logging() -> Iterator[None]:
    if HTTP_LOGGER.handlers:
        yield
        return
    handler = logging.StreamHandler()
    level, propagate = HTTP_LOGGER.level, HTTP_LOGGER.propagate
    HTTP_LOGGER.addHandler(handler)
    HTTP_LOGGER.setLevel(logging.INFO)
    HTTP_LOGGER.propagate = False
    try:
        yield
    finally:
        HTTP_LOGGER.removeHandler(handler)
        HTTP_LOGGER.setLevel(level)
        HTTP_LOGGER.propagate = propagate


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    worker = ImportWorker(app.state.settings)
    ai_worker = AIWorker(app.state.settings)
    ml_worker = MLWorker(app.state.settings)
    app.state.import_worker = worker
    app.state.ai_worker = ai_worker
    with _http_logging():
        worker.start()
        ai_worker.start()
        ml_worker.start()
        try:
            yield
        finally:
            await run_in_threadpool(ml_worker.close)
            await run_in_threadpool(ai_worker.close)
            await run_in_threadpool(worker.close)


def _problem(
    request: Request,
    status: int,
    code: str,
    title: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        {
            "type": "about:blank",
            "title": title,
            "status": status,
            "code": code,
            "request_id": request.state.request_id,
        },
        status_code=status,
        headers=headers,
        media_type="application/problem+json",
    )


class _LocalRequestsMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.frontend_origins = frozenset(settings.frontend_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        request_id = uuid4().hex
        request.state.request_id = request_id
        status = 500
        started = False
        start = perf_counter()

        async def send_with_request_id(message: Message) -> None:
            nonlocal status, started
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
                started = True
            await send(message)

        try:
            headers = Headers(scope=scope)
            hosts = headers.getlist("host")
            origins = headers.getlist("origin")
            if len(hosts) != 1 or not is_local_authority(hosts[0]):
                response = _problem(
                    request, 400, "invalid_host", "Use a loopback host."
                )
                await response(scope, receive, send_with_request_id)
                return

            server_origin = f"{scope['scheme']}://{hosts[0].lower()}"
            if (
                request.method not in {"GET", "HEAD", "OPTIONS"}
                and origins
                and (
                    len(origins) != 1
                    or (
                        origins[0] != server_origin
                        and origins[0] not in self.frontend_origins
                    )
                )
            ):
                response = _problem(
                    request, 403, "invalid_origin", "Origin is not allowed."
                )
                await response(scope, receive, send_with_request_id)
                return

            await self.app(scope, receive, send_with_request_id)
        except Exception as exc:  # noqa: BLE001 - Sanitize errors at the ASGI boundary.
            HTTP_LOGGER.error(
                json.dumps(
                    {
                        "event": "request_error",
                        "request_id": request_id,
                        "error_type": type(exc).__name__,
                    }
                )
            )
            if started:
                raise RuntimeError("Application response interrupted") from None
            response = _problem(
                request, 500, "internal_error", "An internal error occurred."
            )
            await response(scope, receive, send_with_request_id)
        finally:
            route = scope.get("route")
            HTTP_LOGGER.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": request_id,
                        "method": request.method,
                        "route": getattr(route, "path", "unmatched"),
                        "status": status,
                        "duration_ms": round(1000 * (perf_counter() - start), 2),
                    }
                )
            )


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings.from_env()
    app = FastAPI(
        title="REIP Research API",
        version=API_VERSION,
        docs_url=None,
        redoc_url=None,
        lifespan=_lifespan,
    )
    app.state.settings = config
    app.add_middleware(_LocalRequestsMiddleware, settings=config)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.frontend_origins),
        allow_methods=["GET", "HEAD", "POST"],
        allow_headers=["Accept", "Content-Type", "Idempotency-Key", "If-Match"],
        expose_headers=["X-Request-ID"],
    )

    @app.exception_handler(RequestValidationError)
    async def validation_error(
        request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        return _problem(request, 422, "validation_error", "Request validation failed.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        code = f"http_{exc.status_code}"
        title = "Resource not found." if exc.status_code == 404 else "Request failed."
        if isinstance(detail, dict):
            # Route handlers may provide a preapproved public message and error code.
            code = detail.get("code", code)
            title = detail.get("message", title)
        return _problem(request, exc.status_code, code, title, exc.headers)

    @app.get("/healthz", tags=["Operations"])
    def health(response: Response) -> Health:
        response.headers["Cache-Control"] = "no-store"
        return Health()

    @app.get(
        "/readyz",
        tags=["Operations"],
        responses={
            503: {
                "model": Readiness,
                "description": "A required dependency is unavailable.",
            }
        },
    )
    def readiness(response: Response) -> Readiness:
        response.headers["Cache-Control"] = "no-store"
        database_url = (
            config.database_url.get_secret_value() if config.database_url else ""
        )
        database: Literal["ok", "unconfigured", "unavailable"] = "unconfigured"
        if database_url:
            database = "ok" if check_database(database_url) else "unavailable"
        storage = "ok" if check_storage(config.data_dir) else "unavailable"
        ready = database == "ok" and storage == "ok"
        if not ready:
            response.status_code = 503
        return Readiness(
            status="ready" if ready else "not_ready",
            checks=DependencyChecks(
                database=database,
                storage=storage,
            ),
        )

    @app.get(f"{RESEARCH_PREFIX}/status", tags=["Research"])
    def research_status() -> ResearchStatus:
        return ResearchStatus()

    @app.get("/docs", include_in_schema=False, response_class=HTMLResponse)
    def api_docs() -> str:
        return """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>REIP Research API</title>
<h1>REIP Research API</h1>
<p><a href="/openapi.json">OpenAPI specification (JSON)</a></p>
</html>"""

    app.include_router(import_router)
    app.include_router(research_router)
    app.include_router(monitoring_router)
    app.include_router(reporting_router)
    app.include_router(ai_router)
    app.include_router(semantic_router)
    app.include_router(basemap_router)
    app.include_router(gis_router)
    app.include_router(gis_cadastral.router)
    app.include_router(gis_heatmap.router)
    app.include_router(gis_spatial.router)
    app.include_router(feature_router)
    app.include_router(ml_router)
    app.include_router(math_router)
    return app


app = create_app()
