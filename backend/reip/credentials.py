"""Rotate or audit credentials for the dedicated local REIP installation."""

import argparse
import os
import re
import secrets
import socket
import subprocess
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from . import db
from .config import PROJECT_ROOT
from .storage import _plain_path, _validate_ancestors

NAMES = ("REIP_DATABASE_URL", "REIP_TEST_DATABASE_URL")
PRIVATE = PROJECT_ROOT / "data" / "pg-local"
ENV_FILE = PROJECT_ROOT / ".env"
SYNTHETIC = Path("tests/fixtures/synthetic")
FORBIDDEN_SUFFIXES = {
    ".parquet",
    ".db",
    ".duckdb",
    ".sqlite",
    ".dump",
    ".log",
    ".pem",
    ".key",
    ".pfx",
    ".zip",
}
SECRET_PATTERNS = (
    re.compile(
        rb"(?:postgresql|postgres)://[^/\s:@]+:[^/\s@$\{\}]{8,}@", re.IGNORECASE
    ),
    re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        rb"\b(?:sk-(?:proj-)?[a-zA-Z0-9_-]{24,}|gh[pousr]_[a-zA-Z0-9]{30,}|AKIA[A-Z0-9]{16})\b"
    ),
)


def _settings(port: str = "55432") -> tuple[list[dict], str]:
    _plain_path(ENV_FILE, directory=False)
    local = dotenv_values(ENV_FILE, interpolate=False)
    items = [conninfo_to_dict(local.get(name) or "") for name in NAMES]
    for item, database in zip(items, ("reip", "reip_test"), strict=True):
        if set(item) != {"dbname", "host", "port", "user", "password"} or (
            item["dbname"],
            item["host"],
            item["port"],
            item["user"],
        ) != (database, "127.0.0.1", port, "reip_app"):
            raise RuntimeError(
                "The configuration does not identify the dedicated REIP cluster"
            )
    password = items[0]["password"]
    if items[1]["password"] != password or not re.fullmatch(
        r"[0-9a-f]{32,128}", password
    ):
        raise RuntimeError("The dedicated credential format is unexpected")
    return items, password


def _git(*args: str, payload: bytes | None = None) -> bytes:
    command = [
        "git",
        "-c",
        f"safe.directory={PROJECT_ROOT.as_posix()}",
        "-C",
        str(PROJECT_ROOT),
        *args,
    ]
    return subprocess.run(
        command, input=payload, check=True, capture_output=True
    ).stdout


def _candidate_files() -> list[Path]:
    raw = _git("ls-files", "--cached", "--others", "--exclude-standard", "-z")
    return sorted({Path(name) for name in raw.decode("utf-8").split("\0") if name})


def _audit_index(tokens: tuple[bytes, ...]) -> None:
    entries = []
    for item in _git("ls-files", "--stage", "-z").split(b"\0"):
        if item:
            record, path = item.split(b"\t", 1)
            mode, object_id, stage = record.split()
            if mode not in {b"100644", b"100755"} or stage != b"0":
                raise RuntimeError("Unsupported entry in Git index")
            entries.append((object_id, Path(path.decode("utf-8"))))
    if not entries:
        return
    blobs = _git(
        "cat-file", "--batch", payload=b"\n".join(entry[0] for entry in entries) + b"\n"
    )
    cursor = 0
    for object_id, path in entries:
        end = blobs.index(b"\n", cursor)
        object_name, kind, size = blobs[cursor:end].split()
        if object_name != object_id or kind != b"blob":
            raise RuntimeError("Unexpected object in Git index")
        count = int(size)
        data = blobs[end + 1 : end + 1 + count]
        cursor = end + count + 2
        own_patterns = PROJECT_ROOT / path == Path(__file__).resolve()
        if any(token in data for token in tokens) or (
            not own_patterns
            and any(pattern.search(data) for pattern in SECRET_PATTERNS)
        ):
            raise RuntimeError("Credential audit detected a match in the Git index")


def _contains(path: Path, tokens: tuple[bytes, ...], generic: bool) -> bool:
    with path.open("rb") as source:
        tail = b""
        while block := source.read(1024 * 1024):
            buffer = tail + block
            if any(token in buffer for token in tokens):
                return True
            if generic and any(pattern.search(buffer) for pattern in SECRET_PATTERNS):
                return True
            tail = buffer[-1024:]
    return False


def audit(passwords: tuple[str, ...]) -> tuple[int, int]:
    tokens = tuple(
        password.encode(encoding)
        for password in passwords
        for encoding in ("utf-8", "utf-16-le")
    )
    files = _candidate_files()
    for relative in files:
        if relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError("Unexpected Git path")
        suffix = relative.suffix.lower()
        if (relative.name.startswith(".env") and relative.name != ".env.example") or (
            suffix in FORBIDDEN_SUFFIXES
            or (suffix == ".csv" and relative.parent != SYNTHETIC)
        ):
            raise RuntimeError("A forbidden path is eligible for Git")
        path = PROJECT_ROOT / relative
        _validate_ancestors(path.parent)
        _plain_path(path, directory=False)
        # The scanner contains the signatures it searches for, not credential values.
        if _contains(path, tokens, path.resolve() != Path(__file__).resolve()):
            raise RuntimeError("Credential audit detected a match in Git candidates")

    paths = [PROJECT_ROOT / "data" / "postgres.log"]
    for directory in (
        "frontend/test-results",
        "frontend/playwright-report",
        "data/diagnostics",
        "logs",
        "frontend/.npm-cache/_logs",
    ):
        root = PROJECT_ROOT / directory
        if root.is_dir():
            paths.extend(item for item in root.rglob("*") if item.is_file())
    paths.extend((PROJECT_ROOT / "data" / "recovery").glob("*/postgres.log"))
    count = 0
    for path in paths:
        if _plain_path(path, directory=False, required=False):
            count += 1
            if _contains(path, tokens, False):
                raise RuntimeError(
                    "Credential audit detected a match in project diagnostics"
                )
    _audit_index(tokens)
    return len(files), count


def rotate() -> tuple[int, int]:
    _plain_path(PRIVATE / ".reip-private-cluster", directory=False)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 8000))
    items, prior_password = _settings()
    new_password = secrets.token_hex(32)
    before = ENV_FILE.read_bytes()
    token = prior_password.encode("ascii")
    if before.count(token) != 2:
        raise RuntimeError("Unexpected credential layout in local configuration")
    staged = ENV_FILE.with_name(f".env.{secrets.token_hex(8)}.tmp")
    original_url = make_conninfo(**items[0])
    preserve_recovery = False
    with staged.open("xb") as output:
        output.write(before.replace(token, new_password.encode("ascii")))
        output.flush()
        os.fsync(output.fileno())
    try:
        with psycopg.connect(original_url, connect_timeout=2, autocommit=True) as conn:
            if conn.execute(
                "SELECT current_database(), current_user, inet_server_port(), inet_server_addr()::text"
            ).fetchone() != ("reip", "reip_app", 55432, "127.0.0.1/32"):
                raise RuntimeError("Unexpected server identity")
            if conn.execute("SHOW log_statement").fetchone() != ("none",):
                raise RuntimeError("The dedicated server must not log statements")
            pid = int(
                (PRIVATE / "postmaster.pid").read_text(encoding="utf-8").splitlines()[0]
            )
            parent_pid = conn.execute(
                "SELECT pg_postmaster_start_time() IS NOT NULL"
            ).fetchone()
            if pid <= 0 or parent_pid != (True,):
                raise RuntimeError("The dedicated server is not running")
            prior_verifier = conn.pgconn.encrypt_password(
                token, b"reip_app", b"scram-sha-256"
            ).decode("ascii")
            new_verifier = conn.pgconn.encrypt_password(
                new_password.encode("ascii"), b"reip_app", b"scram-sha-256"
            ).decode("ascii")
            change = sql.SQL("ALTER ROLE reip_app PASSWORD {}")
            conn.execute(change.format(sql.Literal(new_verifier)))
            try:
                for item in items:
                    url = make_conninfo(**{**item, "password": new_password})
                    db.migrate(url)
                    if not db.check_database(url):
                        raise RuntimeError(
                            "A dedicated schema failed readiness after rotation"
                        )
                try:
                    with psycopg.connect(original_url, connect_timeout=2):
                        pass
                except psycopg.OperationalError:
                    pass
                else:
                    raise RuntimeError("The previous credential is still accepted")
                staged.replace(ENV_FILE)
            except (Exception, KeyboardInterrupt):  # noqa: BLE001 - restore access on any incomplete rotation.
                try:
                    conn.execute(change.format(sql.Literal(prior_verifier)))
                except psycopg.Error:
                    preserve_recovery = True
                    raise RuntimeError(
                        "Pending local configuration retained for recovery"
                    ) from None
                raise RuntimeError(
                    "Rotation reverted, the original configuration was preserved"
                ) from None
        return audit((prior_password, new_password))
    finally:
        if not preserve_recovery:
            staged.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("rotate", "audit"))
    args = parser.parse_args()
    try:
        paths, diagnostic_files = (
            rotate() if args.action == "rotate" else audit((_settings()[1],))
        )
    except (
        OSError,
        RuntimeError,
        ValueError,
        psycopg.Error,
        subprocess.SubprocessError,
    ) as exc:
        print(f"Credential operation failed ({type(exc).__name__}).")
        return 1
    print(
        f"{args.action}: verified {paths} Git candidates and {diagnostic_files} diagnostic files; no credential matches."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
