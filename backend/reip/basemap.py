"""Versioned local basemap assets with bounded, single HTTP byte ranges."""

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .research import _problem
from .storage import _plain_path, _validate_ancestors

router = APIRouter(prefix="/api/v1/research/basemaps", tags=["Local basemaps"])
MAX_RANGE = 8 * 1024**2
MAX_ARCHIVE = 200_000_000
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9-]{2,60}")
BYTE_RANGE = re.compile(r"bytes=(\d{1,12})-(\d{1,12})?")
GLYPH_RANGE = re.compile(r"([0-9]{1,5})-([0-9]{1,5})\.pbf")
SPRITES = {"light.json", "light.png", "light@2x.json", "light@2x.png"}


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,60}$")
    name: str = Field(min_length=3, max_length=120)
    version: str = Field(min_length=4, max_length=60)
    reference: str = Field(min_length=5, max_length=300)
    license: Literal["ODbL-1.0"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    bytes: int = Field(gt=127, le=MAX_ARCHIVE)
    bounds: tuple[float, float, float, float]
    minzoom: int = Field(ge=0, le=22)
    maxzoom: int = Field(ge=0, le=22)
    glyphs: list[str] = Field(min_length=2, max_length=256)
    sprites: bool


def _id(value: str) -> bool:
    return bool(IDENTIFIER.fullmatch(value))


def _root(request: Request) -> Path:
    return request.app.state.settings.data_dir / "basemaps"


def _asset(path: Path, size: int) -> bool:
    try:
        _validate_ancestors(path.parent)
        return (
            _plain_path(path, directory=False, required=False)
            and 0 < path.stat().st_size <= size
        )
    except (ValueError, OSError, RuntimeError):
        return False


@lru_cache(maxsize=32)
def _archive_matches(
    archive: Path, signature: tuple[int, int, int], digest: str
) -> bool:
    # Include file identity in the cache key so replacement invalidates verification.
    if signature[0] <= 127:
        return False
    with archive.open("rb") as file:
        if file.read(8) != b"PMTiles\x03":
            return False
        file.seek(0)
        return hashlib.file_digest(file, "sha256").hexdigest() == digest


def _manifest(parent: Path) -> Manifest | None:
    meta = parent / "manifest.json"
    archive = parent / "map.pmtiles"
    if not _asset(meta, 16_384) or not _asset(archive, MAX_ARCHIVE):
        return None
    try:
        metadata = Manifest.model_validate_json(meta.read_bytes())
        west, south, east, north = metadata.bounds
        if (
            metadata.id != parent.name
            or archive.stat().st_size != metadata.bytes
            or not -180 <= west < east <= 180
            or not -85 <= south < north <= 85
            or metadata.minzoom > metadata.maxzoom
            or {"0-255.pbf", "1024-1279.pbf"} - set(metadata.glyphs)
            or any(not _glyph(name) for name in metadata.glyphs)
        ):
            return None
        info = archive.stat()
        signature = (info.st_size, info.st_mtime_ns, info.st_ino)
        if not _archive_matches(archive, signature, metadata.sha256):
            return None
        return metadata
    except (ValidationError, OSError):
        return None


def _glyph(name: str) -> bool:
    match = GLYPH_RANGE.fullmatch(name)
    if not match:
        return False
    low, high = map(int, match.groups())
    return low % 256 == 0 and high == low + 255 and high < 65_536


def _selected(request: Request, identity: str) -> tuple[Manifest, Path]:
    if _id(identity):
        parent = _root(request) / identity
        meta = _manifest(parent)
        if meta:
            return meta, parent
    raise _problem(
        404, "basemap_not_found", "The local basemap version is unavailable."
    )


@router.get("")
def catalogue(request: Request) -> dict:
    root = _root(request)
    if not root.is_dir():
        return {"items": []}
    try:
        _validate_ancestors(root)
        candidates = sorted(root.iterdir(), key=lambda p: p.name)[:16]
    except (OSError, RuntimeError):
        return {"items": []}
    return {
        "items": [
            meta for path in candidates if _id(path.name) and (meta := _manifest(path))
        ]
    }


@router.get("/{identity}/map.pmtiles")
@router.head("/{identity}/map.pmtiles", include_in_schema=False)
def archive(request: Request, identity: str) -> Response:
    meta, parent = _selected(request, identity)
    headers = {
        "Accept-Ranges": "bytes",
        "ETag": '"' + meta.sha256 + '"',
        "Cache-Control": "private, max-age=300",
    }
    if request.method == "HEAD":
        return Response(
            headers={**headers, "Content-Length": str(meta.bytes)},
            media_type="application/octet-stream",
        )
    match = BYTE_RANGE.fullmatch(request.headers.get("range", ""))
    if match:
        start = int(match[1])
        stop = min(int(match[2]) if match[2] else meta.bytes - 1, meta.bytes - 1)
        if start <= stop and stop - start + 1 <= MAX_RANGE:
            with (parent / "map.pmtiles").open("rb") as file:
                file.seek(start)
                body = file.read(stop - start + 1)
            if len(body) == stop - start + 1:
                return Response(
                    body,
                    206,
                    {**headers, "Content-Range": f"bytes {start}-{stop}/{meta.bytes}"},
                    media_type="application/octet-stream",
                )
    return Response(
        status_code=416, headers={**headers, "Content-Range": f"bytes */{meta.bytes}"}
    )


@router.get("/{identity}/glyphs/{font}/{name}")
def glyph(request: Request, identity: str, font: str, name: str) -> Response:
    meta, parent = _selected(request, identity)
    path = parent / "glyphs" / name
    if (
        font != "Noto Sans Regular"
        or name not in meta.glyphs
        or not _asset(path, 256_000)
    ):
        raise _problem(
            404, "basemap_asset_not_found", "The local glyph range is unavailable."
        )
    return FileResponse(path, media_type="application/x-protobuf")


@router.get("/{identity}/sprites/{name}")
def sprite(request: Request, identity: str, name: str) -> Response:
    meta, parent = _selected(request, identity)
    path = parent / "sprites" / name
    if not meta.sprites or name not in SPRITES or not _asset(path, 1_000_000):
        raise _problem(
            404, "basemap_asset_not_found", "The local sprite is unavailable."
        )
    mime = "image/png" if name.endswith(".png") else "application/json"
    return FileResponse(path, media_type=mime)
