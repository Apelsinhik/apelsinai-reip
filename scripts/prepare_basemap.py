"""Estimate and extract the bounded Saint Petersburg pilot from Protomaps v4."""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
URL = "https://latest.protomaps.com/v4.pmtiles"
ASSET_REVISION = "028c18f713baecad011301ff7a69acc39bcc2ae7"
ASSETS = "https://raw.githubusercontent.com/protomaps/basemaps-assets/" + ASSET_REVISION
BOUNDS = (30.265, 59.915, 30.365, 59.967)
MIN_ZOOM, MAX_ZOOM = 10, 15
BUDGET = 200_000_000
ASSETS_MAX = 6_000_000
INDEX_MAX = 12_000_000
GLYPHS = ("0-255.pbf", "256-511.pbf", "1024-1279.pbf", "1280-1535.pbf", "8192-8447.pbf")
SPRITES = ("light.json", "light.png", "light@2x.json", "light@2x.png")


def xy(lon, lat, zoom):
    scale = 2**zoom
    return (
        int((lon + 180) / 360 * scale),
        int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * scale),
    )


def read_exact(client, url, start, length, etag=None):
    if not 0 < length <= 8_388_608:
        raise ValueError("Range outside the extraction bounds")
    stop = start + length - 1
    headers = {"Range": f"bytes={start}-{stop}", "Accept-Encoding": "identity"}
    if etag:
        headers["If-Match"] = etag
    with client.stream("GET", url, headers=headers) as response:
        span = re.fullmatch(
            r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", "")
        )
        found = response.headers.get("ETag")
        if (
            response.status_code != 206
            or not span
            or (int(span[1]), int(span[2])) != (start, stop)
        ):
            raise RuntimeError(
                f"Official archive did not return the selected range ({response.status_code})"
            )
        if not found or etag and found != etag:
            raise RuntimeError("The upstream archive changed during extraction")
        content = bytearray()
        for chunk in response.iter_raw():
            content.extend(chunk)
            if len(content) > length:
                raise RuntimeError("Range response exceeded byte count")
        if len(content) != length:
            raise RuntimeError("Incomplete archive range")
        return (
            bytes(content),
            found,
            response.headers.get("Last-Modified"),
            int(span[3]),
        )


def resource(client, url, limit):
    result = bytearray()
    with client.stream("GET", url) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            result.extend(chunk)
            if len(result) > limit:
                raise RuntimeError("Resource exceeds planned size")
    return bytes(result)


def prepare(client, estimate_only):
    sys.path.insert(0, str(ROOT / "data/basemap-tools"))
    from pmtiles.reader import Reader
    from pmtiles.tile import (
        deserialize_directory,
        deserialize_header,
        find_tile,
        zxy_to_tileid,
    )
    from pmtiles.writer import write

    prefix, token, modified, total = read_exact(client, URL, 0, 127)
    if not modified:
        raise RuntimeError("The official snapshot date is unavailable")
    header = deserialize_header(prefix)
    index_bytes = len(prefix)

    def direct(offset, length):
        return read_exact(client, URL, offset, length, token)[0]

    @lru_cache(maxsize=256)
    def index(offset, length):
        nonlocal index_bytes
        if index_bytes + length > INDEX_MAX:
            raise RuntimeError("The metadata preflight exceeded its budget")
        data = direct(offset, length)
        index_bytes += len(data)
        return data

    def resolve(tile):
        offset, length = header["root_offset"], header["root_length"]
        for _ in range(4):
            entry = find_tile(deserialize_directory(index(offset, length)), tile)
            if not entry:
                return None
            if entry.run_length:
                return header["tile_data_offset"] + entry.offset, entry.length
            offset, length = (
                header["leaf_directory_offset"] + entry.offset,
                entry.length,
            )
        raise RuntimeError("Invalid PMTiles directory nesting")

    entries = {}
    for z in range(MIN_ZOOM, MAX_ZOOM + 1):
        left, bottom = xy(BOUNDS[0], BOUNDS[1], z)
        right, top = xy(BOUNDS[2], BOUNDS[3], z)
        for y in range(top, bottom + 1):
            for x in range(left, right + 1):
                key = zxy_to_tileid(z, x, y)
                if entry := resolve(key):
                    entries[key] = entry
    if not entries:
        raise RuntimeError("No tiles intersect the pilot")
    unique = sorted(set(entries.values()))
    batches = []
    for offset, length in unique:
        if (
            batches
            and 0 <= offset - batches[-1][1] <= 24_576
            and offset + length - batches[-1][0] <= 1_048_576
        ):
            batches[-1][1] = offset + length
        else:
            batches.append([offset, offset + length])
    metadata = Reader(
        lambda off, length: prefix if (off, length) == (0, 127) else index(off, length)
    ).metadata()
    files_max = sum(stop - start for start, stop in batches) + index_bytes + ASSETS_MAX
    print(
        json.dumps(
            {
                "snapshot": modified,
                "etag": token,
                "archive_bytes": total,
                "bounds": BOUNDS,
                "candidate_tiles": len(entries),
                "range_batches": len(batches),
                "index_bytes": index_bytes,
                "estimated_transfer_ceiling": files_max,
                "layers": [item["id"] for item in metadata.get("vector_layers", [])],
            }
        ),
        flush=True,
    )
    if files_max > BUDGET:
        raise RuntimeError("The map acquisition exceeds the approved budget")
    if estimate_only:
        return
    identity = "spb-v4-" + token.strip('"').split("-")[0][:12]
    parent = ROOT / "data/basemaps" / identity
    parent.mkdir(parents=True, exist_ok=False)
    (parent / "glyphs").mkdir()
    (parent / "sprites").mkdir()

    def download(batch):
        start, stop = batch
        return start, direct(start, stop - start)

    with ThreadPoolExecutor(max_workers=5) as workers:
        loaded = dict(workers.map(download, batches))
    ranges = iter(batches)
    start, stop = next(ranges)
    tiles = {}
    for offset, length in unique:
        while offset >= stop:
            start, stop = next(ranges)
        tiles[(offset, length)] = loaded[start][
            offset - start : offset - start + length
        ]
    new = {
        **header,
        **dict(
            zip(
                ("min_lon_e7", "min_lat_e7", "max_lon_e7", "max_lat_e7"),
                [round(value * 10**7) for value in BOUNDS],
                strict=True,
            )
        ),
        "center_lon_e7": round((BOUNDS[0] + BOUNDS[2]) * 5 * 10**6),
        "center_lat_e7": round((BOUNDS[1] + BOUNDS[3]) * 5 * 10**6),
        "center_zoom": 13,
    }
    archive = parent / "map.pmtiles"
    with write(archive) as writer:
        for tile, span in sorted(entries.items()):
            writer.write_tile(tile, tiles[span])
        writer.finalize(new, metadata)

    assets_size = 0
    for name in GLYPHS:
        payload = resource(
            client, ASSETS + "/fonts/Noto%20Sans%20Regular/" + name, 256_000
        )
        (parent / "glyphs" / name).write_bytes(payload)
        assets_size += len(payload)
    for name in SPRITES:
        payload = resource(client, ASSETS + "/sprites/v4/" + name, 1_000_000)
        (parent / "sprites" / name).write_bytes(payload)
        assets_size += len(payload)

    with archive.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    manifest = {
        "id": identity,
        "name": "Санкт-Петербург · OpenStreetMap",
        "version": "Protomaps v4 — " + modified,
        "reference": URL,
        "license": "ODbL-1.0",
        "sha256": digest,
        "bytes": archive.stat().st_size,
        "bounds": BOUNDS,
        "minzoom": MIN_ZOOM,
        "maxzoom": MAX_ZOOM,
        "glyphs": GLYPHS,
        "sprites": True,
    }
    transfer = index_bytes + sum(len(chunk) for chunk in loaded.values()) + assets_size
    assert transfer <= files_max and archive.stat().st_size + assets_size < BUDGET
    report = {
        "manifest": manifest,
        "upstream_etag": token,
        "origin_asset_revision": ASSET_REVISION,
        "upstream_bytes_received": transfer,
        "asset_bytes": assets_size,
        "tile_count": len(entries),
    }
    (parent / "download-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    staged = parent / "manifest.tmp"
    staged.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(staged, parent / "manifest.json")
    print(json.dumps(report, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--estimate", action="store_true")
    args = parser.parse_args()
    with httpx.Client(timeout=25, trust_env=False, follow_redirects=False) as client:
        prepare(client, args.estimate)


if __name__ == "__main__":
    main()
