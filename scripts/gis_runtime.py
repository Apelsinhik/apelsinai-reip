"""Provision a private GIS copy from a verified REIP snapshot on Windows."""

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
from pathlib import Path, PurePosixPath
from uuid import UUID
from zipfile import ZipFile

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from backend.reip import backup, db
from backend.reip.storage import _plain_path, _validate_ancestors

WORKSPACE = backup.DATA / "gis-runtime"
ARCHIVE_NAME = "postgis-bundle-pg16-3.7.0x64.zip"
DESTINATION = WORKSPACE / "pgsql"
CLUSTER = backup.DATA / "pg-gis"
PORT = "55437"
STAGED = WORKSPACE / "staged.env"
ACTIVE = WORKSPACE / "active.env"


def prepare_binaries(archive_sha256: str) -> None:
    archive_path = WORKSPACE / ARCHIVE_NAME
    _validate_ancestors(WORKSPACE)
    _plain_path(archive_path, directory=False)
    with archive_path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != archive_sha256:
            raise RuntimeError("The PostGIS ZIP does not match the verified SHA-256")
    if DESTINATION.exists():
        raise RuntimeError(
            "Preserve the existing private runtime before provisioning another"
        )
    original = Path(os.environ["ProgramFiles"]) / "PostgreSQL" / "16"
    with ZipFile(archive_path) as package:
        members = []
        for item in package.infolist():
            path = PurePosixPath(item.filename)
            if (
                path.is_absolute()
                or any(
                    part in {"..", "."} or ":" in part or "\\" in part
                    for part in path.parts
                )
                or stat.S_ISLNK(item.external_attr >> 16)
            ):
                raise RuntimeError("Unsupported archive path")
            relevant = next(
                (
                    i
                    for i, block in enumerate(path.parts)
                    if block in {"bin", "lib", "share", "proj", "gdal"}
                ),
                None,
            )
            if relevant is not None and not item.is_dir():
                members.append((item, Path(*path.parts[relevant:])))
        if not any(path.name == "postgis.control" for _, path in members):
            raise RuntimeError("No PostGIS extension manifest was found")
        if shutil.disk_usage(WORKSPACE).free < 3 * 1024**3:
            raise RuntimeError(
                "Insufficient free space for isolated binaries and reserve"
            )
        DESTINATION.mkdir()
        for directory in ("bin", "lib", "share"):
            shutil.copytree(original / directory, DESTINATION / directory)
        for item, relative in members:
            target = DESTINATION / relative
            # Keep the compatible EDB curl build. The OSGeo curl in this ZIP
            # references two DLLs outside the released archive layout.
            if relative.as_posix().casefold() == "bin/libcurl.dll" and target.is_file():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.open(item) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, 1024**2)
    version = subprocess.run(
        [str(DESTINATION / "bin" / "postgres.exe"), "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    if not version.stdout.startswith("postgres (PostgreSQL) 16."):
        raise RuntimeError("Expected a PostgreSQL 16 binary distribution")
    print(version.stdout.strip())


def _provision(snapshot_id: UUID) -> dict:
    snapshot_root, manifest = backup._load(snapshot_id)
    if manifest["configuration"].get("postgis"):
        raise RuntimeError("Provide a verified pre-GIS snapshot")
    if CLUSTER.exists() or STAGED.exists() or ACTIVE.exists():
        raise RuntimeError("The dedicated GIS cluster or its profile already exists")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", int(PORT)))
    if not (DESTINATION / "share" / "extension" / "postgis.control").is_file():
        raise RuntimeError("Prepare the private PostGIS distribution first")
    password_file = WORKSPACE / "bootstrap-gis.tmp"
    names = [("reip", "reip_gis_app"), ("reip_test", "reip_gis_test")]
    address = {"host": "127.0.0.1", "port": PORT}
    owner_password = secrets.token_hex(32)
    try:
        with password_file.open("x", encoding="ascii") as stream:
            stream.write(owner_password + "\n")
        backup._pg(
            "initdb",
            "-D",
            CLUSTER,
            "-U",
            "reip_gis_owner",
            "-A",
            "scram-sha-256",
            "--locale=C",
            "--encoding=UTF8",
            f"--pwfile={password_file}",
        )
    finally:
        password_file.unlink(missing_ok=True)
    (CLUSTER / ".reip-private-cluster").write_text(
        "Dedicated REIP GIS cluster", encoding="ascii"
    )
    backup._pg(
        "pg_ctl",
        "-D",
        CLUSTER,
        "-l",
        WORKSPACE / "postgres-provision.log",
        "-o",
        f"-h 127.0.0.1 -p {PORT} -c shared_buffers=64MB",
        "-w",
        "start",
    )
    owner = make_conninfo(
        **address, dbname="postgres", user="reip_gis_owner", password=owner_password
    )
    urls = {}
    try:
        with psycopg.connect(owner, autocommit=True, connect_timeout=3) as conn:
            for database, role in names:
                password = secrets.token_hex(32)
                verifier = conn.pgconn.encrypt_password(
                    password.encode(), role.encode(), b"scram-sha-256"
                ).decode()
                conn.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE"
                    ).format(sql.Identifier(role), sql.Literal(verifier))
                )
                conn.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(database), sql.Identifier(role)
                    )
                )
                conn.execute(
                    sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(
                        sql.Identifier(database)
                    )
                )
                urls[database] = make_conninfo(
                    **address, dbname=database, user=role, password=password
                )
        with db.connect(urls["reip_test"]) as conn:
            assert not db.spatial_ready(conn)
        try:
            with psycopg.connect(
                make_conninfo(urls["reip_test"], dbname="reip"), connect_timeout=2
            ):
                raise RuntimeError("Test role can reach the working GIS database")
        except psycopg.OperationalError:
            pass
        for database, _ in reversed(names):
            with psycopg.connect(
                make_conninfo(owner, dbname=database), autocommit=True
            ) as conn:
                conn.execute("CREATE EXTENSION postgis")
                version = conn.execute(
                    "SELECT public.postgis_lib_version()"
                ).fetchone()[0]
                if version != "3.7.0":
                    raise RuntimeError("Unexpected PostGIS library version")
            if database == "reip_test":
                db.migrate(urls[database])
                with db.connect(urls[database]) as conn:
                    assert db.spatial_ready(conn)
                    assert (
                        conn.execute(
                            "SELECT public.ST_X(public.ST_SetSRID(public.ST_MakePoint(30,59),4326)) AS lng"
                        ).fetchone()["lng"]
                        == 30
                    )
        from psycopg.conninfo import conninfo_to_dict

        options = conninfo_to_dict(urls["reip"])
        backup._pg(
            "pg_restore",
            "-w",
            "-h",
            "127.0.0.1",
            "-p",
            PORT,
            "-U",
            options["user"],
            "-d",
            "reip",
            "--no-owner",
            "--no-acl",
            "--single-transaction",
            "--exit-on-error",
            snapshot_root / "metadata.dump",
            password=options["password"],
        )
        with db.connect(urls["reip"]) as conn:
            if (
                backup._snapshot_stats(conn, tuple(manifest["tables"]))
                != manifest["tables"]
            ):
                raise RuntimeError("Restored base metadata did not match the snapshot")
        applied = db.migrate(urls["reip"])
        assert db.migrate(urls["reip"]) == []
        with STAGED.open("x", encoding="ascii") as stream:
            stream.write(
                f'REIP_DATABASE_URL="{urls["reip"]}"\nREIP_TEST_DATABASE_URL="{urls["reip_test"]}"\n'
            )
        return {
            "postgis": version,
            "migrations": applied,
            "versions": len(manifest["counts"]),
            "rows": sum(manifest["counts"].values()),
            "port": int(PORT),
        }
    except BaseException:
        if _plain_path(CLUSTER / "postmaster.pid", directory=False, required=False):
            backup._pg("pg_ctl", "-D", CLUSTER, "-m", "fast", "-w", "stop")
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("sha256", type=lambda value: value.lower())
    provision = commands.add_parser("provision")
    provision.add_argument("snapshot", type=UUID)
    arguments = parser.parse_args()
    try:
        if arguments.command == "prepare":
            if not re.fullmatch(r"[0-9a-f]{64}", arguments.sha256):
                raise ValueError("Expected a SHA-256 digest")
            prepare_binaries(arguments.sha256)
        else:
            print(json.dumps(_provision(arguments.snapshot)))
    except psycopg.Error as error:
        print(f"GIS database provisioning failed ({type(error).__name__}).")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
