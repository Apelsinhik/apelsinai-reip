"""Create and restore a consistent, locally generated REIP snapshot."""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import duckdb
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from . import db
from .config import PROJECT_ROOT, Settings
from .credentials import _settings
from .pg_runtime import gis_binary_dir
from .storage import (
    ArtifactStore,
    StorageError,
    _duckdb,
    _fingerprint,
    _part_name,
    _plain_path,
    _validate_ancestors,
)

DATA = PROJECT_ROOT / "data"
BACKUPS = DATA / "backups"
RECOVERY = DATA / "recovery"
PG_BIN = Path(os.environ.get("ProgramFiles", ".")) / "PostgreSQL" / "16" / "bin"
RECOVERY_PORT = 55433
RESERVE = 512 * 1024**2
KEYS = {
    "schema_migration": ("name",),
    "dataset_artifact": ("dataset_version_id", "ordinal"),
    "data_quality_result": ("dataset_version_id",),
    "ai_target": ("run_id", "source_row"),
    "ai_evidence": ("candidate_id", "start_offset", "end_offset"),
    "semantic_index": ("dataset_version_id",),
    "semantic_vector": ("dataset_version_id", "source_row"),
    "gis_migration": ("name",),
    "gis_projection": ("dataset_version_id",),
    "gis_listing": ("dataset_version_id", "source_row"),
    "gis_feature": ("layer_id", "ordinal"),
    "feature_formula": ("feature_id", "version"),
}
TABLES = (*db._TABLES, "schema_migration")
MODEL_MIGRATION = "0010_mathematical_models.sql"
MARKET_MIGRATION = "0011_market_monitoring.sql"
MARKET_TABLES = frozenset({"market_snapshot"})
REPORT_MIGRATION = "0012_reporting.sql"
REPORT_TABLES = frozenset({"report_definition", "report_version"})
MODEL_TABLES = frozenset(
    {"math_definition", "math_event", "math_execution", "math_scenario"}
)


def _pg(executable: str, *arguments: str, password: str | None = None) -> None:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("PG")
    }
    if password:
        env["PGPASSWORD"] = password
    env["PGCONNECT_TIMEOUT"] = "3"
    gis_bin = gis_binary_dir(DATA)
    binary_dir = gis_bin if (gis_bin / "postgres.exe").is_file() else PG_BIN
    _validate_ancestors(binary_dir)
    result = subprocess.run(
        [str(binary_dir / f"{executable}.exe"), *map(str, arguments)],
        check=False,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=180,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{executable} failed with exit code {result.returncode}")


def _table(table: str) -> sql.Composed:
    return sql.SQL("{}.{}").format(sql.Identifier("reip"), sql.Identifier(table))


def snapshot_tables(conn: db.Connection) -> tuple[str, ...]:
    """Accept the managed schema or the exact supported historical predecessors."""
    expected = {name: item[0] for name, item in db._migrations().items()}
    recorded = db._migration_history(conn)
    absent_tables = set()
    for migration, tables in (
        (REPORT_MIGRATION, REPORT_TABLES),
        (MARKET_MIGRATION, MARKET_TABLES),
        (MODEL_MIGRATION, MODEL_TABLES),
    ):
        if recorded == expected:
            break
        expected.pop(migration)
        absent_tables.update(tables)
    if recorded != expected:
        raise StorageError("Unexpected migration history for snapshot")
    base = tuple(table for table in TABLES if table not in absent_tables)
    has_postgis = conn.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='postgis') AS enabled"
    ).fetchone()["enabled"]
    tables = base + db.GIS_TABLES if has_postgis else base
    actual = {
        row["tablename"]
        for row in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='reip'"
        )
    }
    if actual != set(tables):
        raise StorageError("Unexpected REIP relations for snapshot")
    if has_postgis:
        gis = {
            row["name"]: row["sha256"]
            for row in conn.execute("SELECT name,sha256 FROM reip.gis_migration")
        }
        files = {
            path.name: hashlib.sha256(
                path.read_text(encoding="utf-8").encode()
            ).hexdigest()
            for path in (db._MIGRATION_DIR / "postgis").glob(
                "[0-9][0-9][0-9][0-9]_*.sql"
            )
        }
        if gis != files:
            raise StorageError("Unexpected GIS migration history for snapshot")
    return tables


def _snapshot_stats(conn: db.Connection, tables: tuple[str, ...] = TABLES) -> dict:
    conn.execute("SET LOCAL TIME ZONE 'UTC'")
    result = {}
    for table in tables:
        order = sql.SQL(", ").join(map(sql.Identifier, KEYS.get(table, ("id",))))
        digest = hashlib.sha256()
        count = 0
        statement = sql.SQL(
            "SELECT row_to_json(r)::text AS content FROM {} r ORDER BY {}"
        ).format(_table(table), order)
        with conn.cursor(f"backup_{table}") as cursor:
            cursor.execute(statement)
            for row in cursor:
                digest.update(row["content"].encode("utf-8") + b"\n")
                count += 1
        result[table] = {"count": count, "sha256": digest.hexdigest()}
    return result


def _parquet(conn: db.Connection) -> tuple[list[dict], dict[str, int]]:
    rows = conn.execute("""
        SELECT a.* FROM reip.dataset_artifact a JOIN reip.dataset_version v
        ON v.id = a.dataset_version_id WHERE v.status = 'committed'
        ORDER BY a.dataset_version_id, a.ordinal
    """).fetchall()
    counts = {
        str(row["id"]): row["processed"]
        for row in conn.execute("""
        SELECT v.id, q.processed FROM reip.dataset_version v
        LEFT JOIN reip.data_quality_result q ON q.dataset_version_id = v.id
        WHERE v.status = 'committed'
    """)
    }
    manifest = []
    grouped = {}
    for row in rows:
        identity = str(row["dataset_version_id"])
        expected = f"versions/{identity}/{_part_name(row['ordinal'])}"
        if row["relative_path"] != expected:
            raise StorageError("Unexpected committed artifact path")
        grouped[identity] = grouped.get(identity, 0) + row["row_count"]
        manifest.append(
            {"path": expected, "sha256": row["sha256"], "bytes": row["size_bytes"]}
        )
    if grouped != counts:
        raise StorageError("Committed artifact counts do not match metadata")
    if conn.execute(
        "SELECT to_regclass('reip.feature_dataset') AS relation"
    ).fetchone()["relation"]:
        for row in conn.execute(
            "SELECT id,artifact FROM reip.feature_dataset ORDER BY id"
        ):
            expected = f"versions/{row['id']}/{_part_name(1)}"
            artifact = row["artifact"]
            if artifact["relative_path"] != expected:
                raise StorageError("Unexpected feature artifact path")
            manifest.append(
                {
                    "path": expected,
                    "sha256": artifact["sha256"],
                    "bytes": artifact["size_bytes"],
                }
            )
    if conn.execute("SELECT to_regclass('reip.math_execution') AS relation").fetchone()[
        "relation"
    ]:
        for row in conn.execute(
            "SELECT id,artifact FROM reip.math_execution WHERE status='completed' ORDER BY id"
        ):
            expected = f"versions/{row['id']}/{_part_name(1)}"
            artifact = row["artifact"]
            if artifact["relative_path"] != expected:
                raise StorageError("Unexpected mathematical result artifact path")
            manifest.append(
                {
                    "path": expected,
                    "sha256": artifact["sha256"],
                    "bytes": artifact["size_bytes"],
                }
            )
    return manifest, counts


def _safe_path(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.anchor or not path.parts or ".." in path.parts or ":" in relative:
        raise StorageError("Invalid snapshot path")
    target = root / path
    _validate_ancestors(target.parent)
    return target


def _copy_verified(root: Path, dest: Path, item: dict) -> None:
    path = _safe_path(root, item["path"])
    target = _safe_path(dest, item["path"])
    _plain_path(path, directory=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    with path.open("rb") as source, target.open("xb") as output:
        shutil.copyfileobj(source, output, length=1024**2)
        output.flush()
        os.fsync(output.fileno())
    if _fingerprint(target) != (item["sha256"], item["bytes"]):
        raise StorageError("Snapshot file hash or size differs from metadata")


def _registered_inputs(conn: db.Connection, store: ArtifactStore) -> list[dict]:
    result = []
    inputs = conn.execute("""
        SELECT DISTINCT j.input_id, v.source_sha256 FROM reip.import_job j
        JOIN reip.dataset_version v ON v.id = j.dataset_version_id
        WHERE j.input_id IS NOT NULL AND v.status <> 'committed'
    """)
    for row in inputs:
        for name in ("source.csv", "receipt.json"):
            relative = f"uploads/{row['input_id']}/{name}"
            path = _safe_path(store.root, relative)
            digest, size = _fingerprint(path)
            if name == "source.csv" and digest != row["source_sha256"]:
                raise StorageError("Restart input integrity check failed")
            result.append({"path": relative, "sha256": digest, "bytes": size})
    return result


def _analytics(root: Path, counts: dict[str, int]) -> dict:
    facts = {}
    with _duckdb() as duck:
        for version, expected in counts.items():
            paths = sorted(
                str(part)
                for part in (root / "versions" / version).glob("part-*.parquet")
            )
            duck.from_parquet(paths).create_view("restored_records", replace=True)
            count, accepted, quarantined, excluded, mean, median, per_m2 = (
                duck.execute("""
                SELECT count(*), count(*) FILTER (WHERE disposition = 'accepted'),
                       count(*) FILTER (WHERE disposition = 'quarantined'),
                       count(*) FILTER (WHERE disposition = 'excluded'),
                       avg(price) FILTER (WHERE disposition = 'accepted'),
                       median(price) FILTER (WHERE disposition = 'accepted'),
                       avg(price / area) FILTER (WHERE disposition = 'accepted')
                FROM restored_records
            """).fetchone()
            )
            if count != expected or accepted + quarantined + excluded != count:
                raise StorageError("A snapshot version did not reconcile")
            facts[version] = [
                count,
                accepted,
                quarantined,
                excluded,
                mean,
                median,
                per_m2,
            ]
    return facts


def create() -> dict:
    started = perf_counter()
    settings = Settings.from_env()
    if settings.data_dir != DATA:
        raise RuntimeError("Backup requires the dedicated REIP data directory")
    if settings.database_url is None:
        raise RuntimeError("The dedicated database is required")
    settings_url = settings.database_url.get_secret_value()
    options = conninfo_to_dict(settings_url)
    port = options.get("port")
    if (
        port not in {"55432", "55436", "55437"}
        or options.get("host") != "127.0.0.1"
        or options.get("dbname") != "reip"
    ):
        raise RuntimeError("Backup requires a dedicated local cluster")
    if port == "55437" and options.get("user") == "reip_gis_app":
        url, role, password = settings_url, options["user"], options["password"]
    else:
        items, password = _settings(port)
        url, role = make_conninfo(**items[0]), items[0]["user"]
    store = ArtifactStore(DATA)
    _validate_ancestors(BACKUPS)
    BACKUPS.mkdir(exist_ok=True)
    identity = str(uuid4())
    destination = BACKUPS / identity
    stage = BACKUPS / f"pending-{identity}"
    stage.mkdir()
    try:
        with store._exclusive(), db.connect(url) as conn:
            conn.execute("SET LOCAL lock_timeout = '3s'")
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (db._MIGRATION_LOCK,))
            postgis = db.spatial_ready(conn)
            managed_tables = snapshot_tables(conn)
            conn.execute(
                sql.SQL("LOCK TABLE {} IN SHARE MODE").format(
                    sql.SQL(", ").join(map(_table, managed_tables))
                )
            )
            captured = datetime.now(UTC)
            manifest, counts = _parquet(conn)
            inputs = _registered_inputs(conn, store)
            total = sum(item["bytes"] for item in [*manifest, *inputs])
            if shutil.disk_usage(BACKUPS).free < total + RESERVE:
                raise StorageError("Not enough space for snapshot and disk reserve")
            archive = stage / "metadata.dump"
            _pg(
                "pg_dump",
                "-w",
                "-h",
                "127.0.0.1",
                "-p",
                port,
                "-U",
                role,
                "-d",
                "reip",
                "--schema=reip",
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--file",
                archive,
                password=password,
            )
            tables = _snapshot_stats(conn, managed_tables)
            for item in [*manifest, *inputs]:
                _copy_verified(DATA, stage, item)
        digest, size = _fingerprint(archive)
        files = [
            {"path": "metadata.dump", "sha256": digest, "bytes": size},
            *manifest,
            *inputs,
        ]
        facts = _analytics(stage, counts)
        snapshot = {
            "format": 1,
            "id": identity,
            "captured_utc": captured.isoformat(),
            "files": files,
            "tables": tables,
            "counts": counts,
            "analytics": facts,
            "configuration": {
                "edition": "research",
                "frontend_origins": list(settings.frontend_origins),
                "data_dir": "data",
                "postgis": postgis,
            },
        }
        payload = json.dumps(snapshot, ensure_ascii=True, allow_nan=False).encode(
            "ascii"
        )
        (stage / "snapshot.json").write_bytes(payload)
        (stage / "snapshot.sha256").write_text(
            hashlib.sha256(payload).hexdigest(), encoding="ascii"
        )
        stage.rename(destination)
    finally:
        if _plain_path(stage, directory=True, required=False):
            shutil.rmtree(stage)
    return {
        "id": identity,
        "seconds": round(perf_counter() - started, 3),
        "versions": len(counts),
        "rows": sum(counts.values()),
        "parquet_parts": len(manifest),
        "bytes": sum(item["bytes"] for item in files) + len(payload) + 64,
    }


def _load(identity: UUID) -> tuple[Path, dict]:
    root = BACKUPS / str(identity)
    manifest = _safe_path(root, "snapshot.json")
    check = _safe_path(root, "snapshot.sha256")
    _plain_path(manifest, directory=False)
    _plain_path(check, directory=False)
    if manifest.stat().st_size > 16 * 1024**2 or check.stat().st_size != 64:
        raise StorageError("Unexpected snapshot manifest size")
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != check.read_text(encoding="ascii"):
        raise StorageError("Snapshot manifest checksum mismatch")
    metadata = json.loads(data)
    if metadata["format"] != 1 or metadata["id"] != str(identity):
        raise StorageError("Unexpected snapshot identity")
    for item in metadata["files"]:
        if _fingerprint(_safe_path(root, item["path"])) != (
            item["sha256"],
            item["bytes"],
        ):
            raise StorageError("Snapshot payload checksum mismatch")
    return root, metadata


def restore(identity: UUID) -> dict:
    started = perf_counter()
    root, snapshot = _load(identity)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", RECOVERY_PORT))
    _validate_ancestors(RECOVERY)
    RECOVERY.mkdir(exist_ok=True)
    if (
        shutil.disk_usage(RECOVERY).free
        < sum(item["bytes"] for item in snapshot["files"]) + RESERVE
    ):
        raise StorageError("Not enough space for isolated recovery")
    trial = RECOVERY / str(uuid4())
    trial.mkdir()
    cluster = trial / "pg"
    storage = trial / "storage"
    storage.mkdir()
    admin_password = secrets.token_hex(32)
    restore_password = secrets.token_hex(32)
    pwfile = trial / "bootstrap.tmp"
    pwfile.write_text(admin_password + "\n", encoding="ascii")
    try:
        _pg(
            "initdb",
            "-D",
            cluster,
            "-U",
            "restore_owner",
            "-A",
            "scram-sha-256",
            "--locale=C",
            "--encoding=UTF8",
            f"--pwfile={pwfile}",
        )
    finally:
        pwfile.unlink(missing_ok=True)
    (cluster / ".reip-recovery-cluster").write_text(
        "REIP disposable restore drill", encoding="ascii"
    )
    port = str(RECOVERY_PORT)
    try:
        _pg(
            "pg_ctl",
            "-D",
            cluster,
            "-l",
            trial / "postgres.log",
            "-o",
            f"-h 127.0.0.1 -p {port} -c shared_buffers=32MB",
            "-w",
            "start",
        )
        address = {"host": "127.0.0.1", "port": port}
        admin = make_conninfo(
            **address, dbname="postgres", user="restore_owner", password=admin_password
        )
        with psycopg.connect(admin, autocommit=True, connect_timeout=3) as conn:
            verifier = conn.pgconn.encrypt_password(
                restore_password.encode(), b"reip_recovery", b"scram-sha-256"
            ).decode("ascii")
            conn.execute(
                sql.SQL("CREATE ROLE reip_recovery LOGIN PASSWORD {}").format(
                    sql.Literal(verifier)
                )
            )
            conn.execute("CREATE DATABASE reip_recovery OWNER reip_recovery")
        if snapshot["configuration"].get("postgis"):
            with psycopg.connect(
                make_conninfo(admin, dbname="reip_recovery"), autocommit=True
            ) as conn:
                conn.execute("CREATE EXTENSION postgis")
        _pg(
            "pg_restore",
            "-w",
            "-h",
            "127.0.0.1",
            "-p",
            port,
            "-U",
            "reip_recovery",
            "-d",
            "reip_recovery",
            "--no-owner",
            "--no-acl",
            "--single-transaction",
            "--exit-on-error",
            root / "metadata.dump",
            password=restore_password,
        )
        for item in snapshot["files"]:
            if item["path"] != "metadata.dump":
                _copy_verified(root, storage, item)
        url = make_conninfo(
            **address,
            dbname="reip_recovery",
            user="reip_recovery",
            password=restore_password,
        )
        with db.connect(url) as conn:
            tables = tuple(snapshot["tables"])
            if (
                not tables
                or not set(tables) <= set(TABLES + db.GIS_TABLES)
                or "schema_migration" not in tables
            ):
                raise StorageError("Unexpected PostgreSQL tables in snapshot")
            if _snapshot_stats(conn, tables) != snapshot["tables"]:
                raise StorageError("Restored PostgreSQL metadata does not match")
            restored_manifest, counts = _parquet(conn)
            if counts != snapshot["counts"] or restored_manifest != [
                item
                for item in snapshot["files"]
                if item["path"].startswith("versions/")
            ]:
                raise StorageError("Restored Parquet manifest differs")
        applied = db.migrate(url)
        if not db.check_database(url):
            raise StorageError("Restored database does not match managed schema")
        content_tables = tuple(
            name for name in tables if name not in {"schema_migration", "gis_migration"}
        )
        with db.connect(url) as conn:
            if _snapshot_stats(conn, content_tables) != {
                name: snapshot["tables"][name] for name in content_tables
            }:
                raise StorageError(
                    "Migrations changed records restored from the snapshot"
                )
        if _analytics(storage, counts) != snapshot["analytics"]:
            raise StorageError("Restored analytics do not match the snapshot")
        registry_checked = _verify_research(
            url, storage, snapshot["analytics"], snapshot["configuration"]
        )
        feature_checked, experiment_checked = _verify_studies(url, storage)
        math_checked = _verify_math(url, storage)
        return {
            "trial": trial.name,
            "seconds": round(perf_counter() - started, 3),
            "versions": len(counts),
            "rows": sum(counts.values()),
            "api_versions_checked": registry_checked,
            "feature_versions_checked": feature_checked,
            "experiments_checked": experiment_checked,
            "mathematical_results_checked": math_checked,
            "loss_at_snapshot_rows": 0,
            "applied_migrations": applied,
        }
    finally:
        if _plain_path(cluster / "postmaster.pid", directory=False, required=False):
            _pg("pg_ctl", "-D", cluster, "-m", "fast", "-w", "stop")


def _verify_research(url: str, storage: Path, facts: dict, configuration: dict) -> int:
    from fastapi.testclient import TestClient

    from .main import create_app

    if (
        configuration.get("edition") != "research"
        or configuration.get("data_dir") != "data"
    ):
        raise StorageError("Unexpected recovery configuration")
    settings = Settings(
        database_url=url,
        data_dir=storage,
        frontend_origins=configuration["frontend_origins"],
    )
    checks = 0
    with closing(
        TestClient(
            create_app(settings),
            base_url="http://127.0.0.1",
        )
    ) as client:
        result = client.get("/api/v1/research/datasets")
        if result.status_code != 200:
            raise StorageError("Restored version registry is unavailable")
        for version in result.json()["items"]:
            identity = version["dataset_version_id"]
            if identity not in facts or version["quality"] is None:
                continue
            prefix = f"/api/v1/research/datasets/{identity}"
            dataset, registry, market = (
                client.get(prefix + route) for route in ("", "/records", "/analytics")
            )
            count, accepted, _, _, mean, median, per_m2 = facts[identity]
            if any(
                response.status_code != 200 for response in (dataset, registry, market)
            ):
                raise StorageError("Restored registry or analytics is unavailable")
            if dataset.json().get("property_profile") is not None:
                if (
                    registry.json()["total"] != count
                    or market.json()["count"] != accepted
                ):
                    raise StorageError("Restored universal dataset did not reconcile")
                checks += 1
                continue
            if (
                registry.json()["total"] != count
                or tuple(
                    market.json()[key]
                    for key in (
                        "count",
                        "mean_price",
                        "median_price",
                        "mean_price_per_m2",
                    )
                )
                != (accepted, mean, median, per_m2)
                or not dataset.json()["source_sha256"]
            ):
                raise StorageError("Restored API did not reconcile with snapshot")
            checks += 1
    return checks


def _verify_studies(url: str, storage: Path) -> tuple[int, int]:
    from .feature_data import read_matrix
    from .feature_sources import digest

    with db.connect(url) as conn:
        features = conn.execute(
            "SELECT * FROM reip.feature_dataset ORDER BY id"
        ).fetchall()
        for entry in features:
            if digest(entry["manifest"]) != entry["recipe_sha256"]:
                raise StorageError("Restored feature recipe did not reconcile")
            rows = read_matrix(storage, entry)
            if digest(rows) != entry["manifest"]["matrix_sha256"]:
                raise StorageError("Restored feature matrix did not reconcile")
        experiments = conn.execute(
            "SELECT * FROM reip.ml_experiment WHERE status='completed' ORDER BY id"
        ).fetchall()
        for job in experiments:
            artifact = job["model_artifact"]
            manifest = artifact["manifest"]
            if (
                digest(artifact["state"]) != manifest["sha256"]
                or digest(job["result"]) != manifest["result_sha256"]
                or digest(job["command"]) != manifest["command_sha256"]
            ):
                raise StorageError("Restored experiment artifact did not reconcile")
    return len(features), len(experiments)


def _verify_math(url: str, storage: Path) -> int:
    from .feature_sources import digest
    from .math_registry import result_rows

    with db.connect(url) as conn:
        results = conn.execute(
            "SELECT * FROM reip.math_execution WHERE status='completed' ORDER BY id"
        ).fetchall()
        for row in results:
            manifest = row["result"]["manifest"]
            if (
                digest(row["command"]) != row["request_sha256"]
                or digest(result_rows(storage, row)) != manifest["rows_sha256"]
                or manifest["artifact_sha256"] != row["artifact"]["sha256"]
            ):
                raise StorageError("Restored mathematical execution did not reconcile")
        return len(results)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "verify", "restore-drill"))
    parser.add_argument("id", type=UUID, nargs="?")
    args = parser.parse_args()
    if (args.id is None) != (args.action == "create"):
        parser.error("Supply the snapshot UUID for verify or restore-drill only")
    try:
        if args.action == "create":
            result = create()
        elif args.action == "verify":
            _, manifest = _load(args.id)
            result = {"id": manifest["id"], "verified_files": len(manifest["files"])}
        else:
            result = restore(args.id)
    except (
        duckdb.Error,
        OSError,
        RuntimeError,
        ValueError,
        psycopg.Error,
        subprocess.SubprocessError,
    ) as exc:
        print(f"Snapshot operation failed ({type(exc).__name__}).")
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
