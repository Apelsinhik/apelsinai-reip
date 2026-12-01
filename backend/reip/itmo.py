"""Controlled, streaming ITMO-schema import and synthetic scale rehearsal."""

import argparse
import csv
import hashlib
import json
import re
import shutil
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import date, timedelta
from itertools import islice
from pathlib import Path
from threading import Event, Thread
from time import perf_counter
from uuid import UUID, uuid4

import polars as pl
import psutil
import psycopg
from psycopg.conninfo import make_conninfo

from . import db
from .config import PROJECT_ROOT
from .credentials import _settings
from .csv_ingest import (
    _SCHEMA,
    CsvError,
    Quality,
    _clean,
    _decimal,
    _issue,
    _json,
    _normalize,
    _rows,
)
from .storage import (
    ArtifactStore,
    StorageError,
    _fingerprint,
    _plain_path,
    _validate_ancestors,
)

COLUMNS = (
    "date",
    "price",
    "level",
    "levels",
    "rooms",
    "area",
    "kitchen_area",
    "geo_lat",
    "geo_lon",
    "building_type",
    "object_type",
    "postal_code",
    "street_id",
    "id_region",
    "house_id",
)
MAPPING = {
    "price": "price",
    "area": "area",
    "rooms": "rooms",
    "latitude": "geo_lat",
    "longitude": "geo_lon",
    "category": "object_type",
}
ATTRIBUTES = {
    "observed_on": "date",
    "floor": "level",
    "floors": "levels",
    "kitchen_area": "kitchen_area",
    "building_type": "building_type",
    "postal_code": "postal_code",
    "street_code": "street_id",
    "region_code": "id_region",
    "building_code": "house_id",
}
BUILDINGS = {
    "1": "other",
    "2": "panel",
    "3": "monolithic",
    "4": "brick",
    "5": "block",
    "6": "wood",
}
SCHEMA = {**_SCHEMA, "historical_json": pl.String}
ORIGINAL = PROJECT_ROOT.parent / "!_2023-ITMO-AD" / "input_data.csv"
ORIGINAL_SHA = "05af41f48aae7a8121d26a4ac3e4158cdb6f95d5cb03fecef45cf335ca6928f1"
SOURCE_NAME = "ITMO-2021 input_data.csv"
DATA = PROJECT_ROOT / "data"
MAX_SAMPLE = 10_000
MAX_SYNTHETIC = 1_000_000
BATCH_SIZE = 2_500
DISK_RESERVE = 5 * 1024**3
RSS_LIMIT = 512 * 1024**2
RAM_RESERVE = 2 * 1024**3


class GovernanceBlocked(RuntimeError):
    """Read permission for the exact source and requested use is absent."""


def _approval(url: str, rows: int) -> str:
    file = DATA / "historical-sample-approval.json"
    if (
        not _plain_path(file, directory=False, required=False)
        or file.stat().st_size > 8192
    ):
        raise GovernanceBlocked("Local historical sample approval is absent")
    value = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise GovernanceBlocked("Historical approval has an invalid structure")
    evidence = value.get("decision_ref")
    if (
        not isinstance(evidence, str)
        or not evidence.strip()
        or len(evidence) > 256
        or value.get("source_sha256") != ORIGINAL_SHA
        or value.get("purpose") != "local_research_sample"
        or type(value.get("max_rows")) is not int
        or not rows <= value["max_rows"] <= MAX_SAMPLE
    ):
        raise GovernanceBlocked("Historical approval does not cover this use")
    with db.connect(url) as conn:
        allowed = conn.execute(
            """
            SELECT EXISTS (SELECT 1 FROM reip.source_permission p JOIN reip.data_source s ON s.id = p.source_id
              WHERE s.source_type = 'local_csv_historical' AND s.name = %s AND p.allow_import AND p.allow_analytics
                AND NOT p.allow_export AND p.revoked_at IS NULL AND p.granted_at <= now()
                AND (p.expires_at IS NULL OR p.expires_at > now())) AS allowed
        """,
            (SOURCE_NAME,),
        ).fetchone()["allowed"]
    if not allowed:
        raise GovernanceBlocked("An active local-only PostgreSQL grant is required")
    return evidence.strip()


def _required_resource_check(root: Path) -> int:
    rss = psutil.Process().memory_info().rss
    if (
        rss >= RSS_LIMIT
        or psutil.virtual_memory().available < RAM_RESERVE
        or shutil.disk_usage(root).free < DISK_RESERVE
    ):
        raise StorageError("The historical import resource guard was reached")
    return rss


def _attributes(raw: dict, values: dict, issues: list) -> dict:
    def integer(name: str, maximum: int) -> int | None:
        value = _clean(raw[name])
        if (
            value
            and value.isascii()
            and value.isdigit()
            and len(value) <= len(str(maximum))
            and 1 <= int(value) <= maximum
        ):
            return int(value)
        if value is not None:
            issues.append(_issue("unknown_or_invalid_code", name, "warning"))
        return None

    def code(name: str, width: int = 18) -> str | None:
        value = _clean(raw[name])
        match = re.fullmatch(r"([0-9]+)(?:\.0+)?", value or "")
        if (
            match is not None
            and len(match[1]) <= width
            and int(match[1]) > 0
            and (name != "postal_code" or len(match[1]) == width)
        ):
            return match[1]
        if value is not None:
            issues.append(_issue("unknown_or_invalid_code", name, "warning"))
        return None

    observed = None
    observation = _clean(raw["date"])
    if observation is not None:
        try:
            parsed = date.fromisoformat(observation)
            if parsed.year == 2021 and parsed.isoformat() == observation:
                observed = parsed.isoformat()
        except ValueError:
            pass
        if observed is None:
            issues.append(_issue("invalid_observed_on", "date", "warning"))
    floor, floors = integer("level", 999), integer("levels", 999)
    if floor is not None and floors is not None and floor > floors:
        issues.append(_issue("inconsistent_floors", "level", "warning"))
    kitchen = None
    original_kitchen = _clean(raw["kitchen_area"])
    if original_kitchen is not None:
        kitchen = _decimal(original_kitchen)
        if (
            kitchen is None
            or kitchen <= 0
            or (values["area"] is not None and kitchen > values["area"])
        ):
            kitchen = None
            issues.append(
                _issue("unknown_or_invalid_kitchen_area", "kitchen_area", "warning")
            )
    building_code = _clean(raw["building_type"])
    building = BUILDINGS.get(building_code)
    if building_code is not None and building is None:
        issues.append(_issue("unknown_building_type", "building_type", "warning"))
    market = _clean(raw["object_type"])
    if market not in {None, "0", "2"} and values["category"] is not None:
        issues.append(_issue("unknown_category", "object_type", "warning"))
        values["category"] = None
    return {
        "record_kind": "historical_record",
        "historical_json": _json(
            {
                "observed_on": observed,
                "floor": floor,
                "floors": floors,
                "kitchen_area": kitchen,
                "building_type": building,
                "postal_code": code("postal_code", 6),
                "street_code": code("street_id"),
                "region_code": integer("id_region", 999),
                "building_code": code("house_id"),
            }
        ),
    }


def frames(
    path: Path,
    scratch: Path,
    max_rows: int,
    quality: Quality,
    *,
    batch_size: int = BATCH_SIZE,
):
    """Keep the working set bounded and compare complete parsed values for exact duplicates."""
    if not 1 <= max_rows <= MAX_SYNTHETIC or not 1 <= batch_size <= BATCH_SIZE:
        raise ValueError("Unsupported drill scope")
    with (
        closing(sqlite3.connect(scratch)) as seen,
        closing(_rows(path, "utf-8-sig", ";")) as rows,
    ):
        seen.execute("PRAGMA cache_size = -8192")
        seen.execute("PRAGMA max_page_count = 65536")
        seen.execute(
            "CREATE TABLE seen (digest BLOB, payload BLOB, PRIMARY KEY (digest, payload)) WITHOUT ROWID"
        )
        columns = next(rows, [])
        if len(columns) != len(COLUMNS) or set(columns) != set(COLUMNS):
            raise CsvError("itmo_header_mismatch")
        batch = []
        try:
            for ordinal, row in enumerate(islice(rows, max_rows), 1):
                encoded = _json(row).encode("utf-8")
                inserted = seen.execute(
                    "INSERT OR IGNORE INTO seen VALUES (?, ?)",
                    (hashlib.sha256(encoded).digest(), encoded),
                ).rowcount
                batch.append(
                    _normalize(
                        columns,
                        row,
                        MAPPING,
                        ordinal,
                        inserted == 0,
                        quality,
                        extend=_attributes,
                    )
                )
                if len(batch) == batch_size:
                    seen.commit()
                    yield pl.DataFrame(batch, schema=SCHEMA)
                    batch = []
            if batch or quality.processed == 0:
                seen.commit()
                yield pl.DataFrame(batch, schema=SCHEMA)
        except (UnicodeError, csv.Error):
            raise CsvError("itmo_invalid_csv") from None


def _write_fixture(
    file: Path,
    count: int,
    *,
    challenge: bool = False,
    checkpoint: Callable[[], None] | None = None,
) -> None:
    if not 1 <= count <= MAX_SYNTHETIC or (challenge and count < 3):
        raise ValueError("Unsupported synthetic fixture size")
    with file.open("x", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(COLUMNS)
        for ordinal in range(count):
            if checkpoint is not None and ordinal % BATCH_SIZE == 0:
                checkpoint()
            index = 0 if challenge and ordinal == count - 2 else ordinal
            price = 0 if challenge and ordinal == count - 1 else 2_000_000 + index
            writer.writerow(
                (
                    (date(2021, 1, 1) + timedelta(days=index % 365)).isoformat(),
                    price,
                    2 + index % 12,
                    16,
                    1 + index % 5,
                    40 + index % 70,
                    10,
                    "59.95",
                    "30.31",
                    2,
                    0 if index % 2 == 0 else 2,
                    "190000",
                    "",
                    78,
                    index + 1,
                )
            )


def _execute(
    url: str,
    store: ArtifactStore,
    source: Path,
    rows: int,
    *,
    dataset_class: str,
    name: str,
    evidence: str | None,
    checkpoint: Callable[[], None] | None = None,
    on_job: Callable[[UUID, UUID], None] | None = None,
) -> dict:
    start = perf_counter()
    if dataset_class == "historical" and not (evidence and 1 <= rows <= MAX_SAMPLE):
        raise GovernanceBlocked("Historical import is limited to an approved sample")
    rss = _required_resource_check(store.root)
    digest, input_bytes = _fingerprint(source)
    if dataset_class == "historical" and (
        digest != ORIGINAL_SHA or input_bytes != 891_062_144
    ):
        raise CsvError("itmo_source_mismatch")
    profile = {
        "adapter": "itmo_2021_v1",
        "mapping": {**MAPPING, **ATTRIBUTES},
        "columns": COLUMNS,
        "encoding": "utf-8-sig",
        "delimiter": ";",
        "sample_method": "prefix_logical_records",
        "sample_limit": rows,
        "historical_sample": dataset_class == "historical",
        "governance_ref": evidence,
    }
    source_name = (
        SOURCE_NAME if dataset_class == "historical" else "ITMO schema synthetic drill"
    )
    with db.connect(url) as conn:
        pending = db.create_import(
            conn,
            name=name,
            source_name=source_name,
            sha256=digest,
            profile=profile,
            dataset_class=dataset_class,
        )
    job, version = pending["job_id"], pending["dataset_version_id"]
    if on_job is not None:
        on_job(job, version)
    if pending["status"] == "completed":
        return {"dataset_version": str(version), "reused": True}
    if pending["status"] not in {"queued", "waiting_limit"}:
        with store._exclusive(), db.connect(url) as conn:
            current = db.get_job(conn, job)
            if current["status"] in {"running", "stop_requested"}:
                db.fail_import(conn, job, "import_interrupted")
        with db.connect(url) as conn:
            store.discard_unpublished(conn, version)
            if db.restart_import(conn, job) is None:
                raise StorageError("Import cannot be restarted in its current state")
    quality = Quality()
    claimed = False
    scratch_peak = 0
    try:
        with store.writer(version) as writer:
            with db.connect(url) as conn:
                claimed = db.claim_import(conn, job) is not None
            if not claimed:
                raise StorageError("Import is no longer queued")
            if dataset_class == "historical":
                print(f"Import job {job} started.", file=sys.stderr, flush=True)
            scratch = writer.stage / "seen.sqlite"
            with closing(frames(source, scratch, rows, quality)) as batches:
                for frame in batches:
                    if checkpoint is not None:
                        checkpoint()
                    with db.connect(url) as conn:
                        if (
                            not db.import_allowed(conn, version)
                            or db.get_job(conn, job)["status"] != "running"
                        ):
                            raise CsvError("itmo_import_stopped_or_revoked")
                    rss = max(rss, _required_resource_check(store.root))
                    scratch_peak = max(scratch_peak, scratch.stat().st_size)
                    writer.write_frame(frame)
                    with db.connect(url) as conn:
                        counts = quality.as_dict()
                        db.update_import_progress(
                            conn, job, **{key: counts[key] for key in db.COUNT_FIELDS}
                        )
                    if dataset_class == "historical":
                        print(
                            f"Import job {job}: processed {quality.processed} logical records.",
                            file=sys.stderr,
                            flush=True,
                        )
            if checkpoint is not None:
                checkpoint()
            scratch.unlink()
            artifacts = writer.promote()
            with db.connect(url) as conn:
                db.finish_import(
                    conn, job, artifacts=artifacts, quality=quality.as_dict()
                )
        commit_seconds = perf_counter() - start
    except (
        KeyboardInterrupt,
        CsvError,
        OSError,
        StorageError,
        sqlite3.Error,
        psycopg.Error,
        db.ImportStateError,
    ):
        if claimed:
            with db.connect(url) as conn:
                db.fail_import(conn, job, "itmo_import_interrupted")
            with db.connect(url) as conn:
                store.discard_unpublished(conn, version)
        raise
    with db.connect(url) as conn, store.open_version(conn, version) as analytics:
        count, accepted, mean, median = (
            analytics.execute("""SELECT count(*), count(*) FILTER (WHERE disposition='accepted'),
            avg(price) FILTER (WHERE disposition='accepted'), median(price) FILTER (WHERE disposition='accepted') FROM records""").fetchone()
        )
    if (count, accepted) != (quality.processed, quality.accepted):
        raise StorageError("Committed ITMO sample does not reconcile")
    return {
        "dataset_version": str(version),
        "seconds": round(perf_counter() - start, 3),
        "commit_seconds": round(commit_seconds, 3),
        "input_bytes": input_bytes,
        "parquet_bytes": sum(part.size_bytes for part in artifacts),
        "dedup_db_peak_bytes": scratch_peak,
        "sampled_process_rss_bytes": rss,
        "mean_offer_price": mean,
        "median_offer_price": median,
        **quality.as_dict(),
    }


def _measured_execute(*args, **kwargs) -> dict:
    process = psutil.Process()
    initial_cpu = process.cpu_times()
    peak = process.memory_info().rss
    done = Event()

    def sample() -> None:
        nonlocal peak
        while not done.wait(0.02):
            peak = max(peak, process.memory_info().rss)

    sampler = Thread(target=sample)
    sampler.start()
    try:
        result = _execute(*args, **kwargs)
    finally:
        done.set()
        sampler.join()
    final_cpu = process.cpu_times()
    result["sampled_process_rss_bytes"] = max(
        result.get("sampled_process_rss_bytes", 0), peak
    )
    result["cpu_seconds"] = round(
        (final_cpu.user + final_cpu.system) - (initial_cpu.user + initial_cpu.system), 3
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("synthetic-drill", "historical-sample"))
    parser.add_argument("--rows", type=int, default=10_000)
    args = parser.parse_args()
    try:
        items, _ = _settings()
        if args.action == "historical-sample":
            if not 1 <= args.rows <= MAX_SAMPLE:
                parser.error("Historical limit is 10,000 rows")
            url = make_conninfo(**items[0])
            evidence = _approval(url, args.rows)
            _validate_ancestors(ORIGINAL.parent)
            result = _measured_execute(
                url,
                ArtifactStore(DATA, min_free_bytes=DISK_RESERVE),
                ORIGINAL,
                args.rows,
                dataset_class="historical",
                name=f"ITMO 2021 prefix sample {args.rows}",
                evidence=evidence,
            )
        else:
            if args.rows not in {10_000, 100_000}:
                parser.error(
                    "Synthetic drills support 10,000 or 100,000 generated rows"
                )
            drill_root = DATA / "historical-drill" / str(uuid4())
            _validate_ancestors(drill_root)
            drill_root.mkdir(parents=True)
            _required_resource_check(drill_root)
            input_file = drill_root / "itmo-synthetic.csv"
            _write_fixture(input_file, args.rows)
            result = _measured_execute(
                make_conninfo(**items[1]),
                ArtifactStore(drill_root, min_free_bytes=DISK_RESERVE),
                input_file,
                args.rows,
                dataset_class="synthetic",
                name=f"ITMO schema synthetic {args.rows} {drill_root.name[:8]}",
                evidence=None,
            )
            result["drill"] = drill_root.name
    except GovernanceBlocked:
        print("Blocked: documented local historical sample permission is required.")
        return 3
    except (
        OSError,
        RuntimeError,
        ValueError,
        sqlite3.Error,
        psycopg.Error,
        KeyboardInterrupt,
    ) as exc:
        print(f"Controlled import failed ({type(exc).__name__}).")
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
