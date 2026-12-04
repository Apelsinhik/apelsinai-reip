"""Manage the isolated Windows Research workspace."""

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

import psutil
from dotenv import dotenv_values
from psycopg import Error as DatabaseError
from psycopg.conninfo import conninfo_to_dict

from backend.reip.db import check_database
from backend.reip.pg_runtime import gis_binary_dir

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RUNTIME = DATA / "local-app"
STATE = RUNTIME / "state.json"
ENV_FILE = ROOT / ".env"
GIS_PROFILE = DATA / "gis-runtime" / "active.env"
NATIVE_PRODUCTION = RUNTIME / "native-production"
NATIVE_DIST = RUNTIME / "native-dist"
GIS = GIS_PROFILE.is_file()
PG_PORT, API_PORT, UI_PORT = (55437 if GIS else 55436), 8001, 5174
API = f"http://127.0.0.1:{API_PORT}"
UI = f"http://127.0.0.1:{UI_PORT}"
OPENER = build_opener(ProxyHandler({}))


def _check_paths() -> None:
    for path in (
        DATA,
        RUNTIME,
        STATE,
        ENV_FILE,
        GIS_PROFILE,
        NATIVE_PRODUCTION,
        NATIVE_DIST,
        *(
            RUNTIME / name
            for name in (
                "manager.lock",
                "pg-control.log",
                "supervisor.log",
                "backend.log",
                "frontend.log",
            )
        ),
    ):
        if (
            path.exists() or path.is_symlink()
        ) and path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise RuntimeError("A managed path is redirected.")


@contextlib.contextmanager
def _operation():
    import msvcrt

    _check_paths()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with (RUNTIME / "manager.lock").open("a+b") as file:
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError(
                "Another APELSINAI management operation is active."
            ) from None
        try:
            yield
        finally:
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def _environment() -> dict[str, str]:
    local = dotenv_values(GIS_PROFILE if GIS else ENV_FILE, interpolate=False)
    for key, database, role in (
        ("REIP_DATABASE_URL", "reip", "reip_gis_app" if GIS else "reip_app"),
        ("REIP_TEST_DATABASE_URL", "reip_test", "reip_gis_test" if GIS else "reip_app"),
    ):
        try:
            options = conninfo_to_dict(local.get(key) or "")
        except DatabaseError:
            raise RuntimeError(
                "Invalid dedicated PostgreSQL configuration in .env."
            ) from None
        if (
            set(options) != {"host", "port", "user", "password", "dbname"}
            or options.get("host") != "127.0.0.1"
            or options.get("port") != str(PG_PORT)
            or options.get("user") != role
            or options.get("dbname") != database
            or not options.get("password")
        ):
            raise RuntimeError("Expected dedicated loopback credentials in .env.")
    return os.environ | {
        "REIP_DATABASE_URL": local["REIP_DATABASE_URL"],
        "REIP_TEST_DATABASE_URL": local["REIP_TEST_DATABASE_URL"],
        "REIP_DATA_DIR": str(DATA),
        "REIP_FRONTEND_ORIGINS": UI,
        "REIP_LOCAL_API_PORT": str(API_PORT),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _postgres(action: str) -> bool:
    command = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "RemoteSigned",
        "-File",
        str(ROOT / "scripts" / "Local-Postgres.ps1"),
        "-Action",
        action,
        "-Port",
        str(PG_PORT),
        "-FrontendPort",
        str(UI_PORT),
    ]
    if GIS:
        command.extend(["-PgBin", str(gis_binary_dir(DATA)), "-ClusterName", "pg-gis"])
    # pg_ctl can leave an inherited Windows pipe open in the database child.
    with (RUNTIME / "pg-control.log").open("ab") as log:
        result = subprocess.run(
            command,
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=70,
            check=False,
        )
    if result.returncode not in (0, 3) or (
        action not in ("Status", "Stop") and result.returncode
    ):
        raise RuntimeError(
            f"Dedicated PostgreSQL {action.lower()} failed. Check local logs."
        )
    return result.returncode == 0


def _state() -> dict | None:
    if not STATE.exists():
        return None
    state = json.loads(STATE.read_text(encoding="utf-8"))
    if not re.fullmatch(r"[0-9a-f]{32}", state["token"]):
        raise RuntimeError("Invalid supervisor marker.")
    try:
        process = psutil.Process(state["pid"])
        if process.create_time() != state["created"] or process.cmdline()[-3:] != [
            "scripts.local_app",
            "supervise",
            state["token"],
        ]:
            return None
    except psutil.NoSuchProcess:
        return None
    return state


def _probe(url: str, expected: str | None = None) -> bool:
    try:
        with OPENER.open(url, timeout=2) as response:
            return response.status == 200 and (
                expected is None or json.load(response)["status"] == expected
            )
    except (OSError, ValueError, KeyError):
        return False


def _ready() -> bool:
    return (
        _probe(API + "/healthz", "ok")
        and _probe(API + "/readyz", "ready")
        and _probe(UI)
        and _probe(UI + "/readyz", "ready")
    )


def status() -> int:
    active = _state() is not None
    database = _postgres("Status")
    print(f"Supervisor: {'running' if active else 'stopped'}")
    print(f"PostgreSQL: {'running' if database else 'stopped'} 127.0.0.1:{PG_PORT}")
    print(
        f"Backend: {'ready' if active and _probe(API + '/readyz', 'ready') else 'not ready'} {API}"
    )
    print(f"Frontend: {'ready' if active and _probe(UI) else 'not ready'} {UI}/")
    return 0


def _signal_stop(state: dict) -> None:
    flag = RUNTIME / f"stop-{state['token']}.flag"
    with flag.open("xb"):
        pass


def _wait_stopped() -> None:
    deadline = time.monotonic() + 30
    while _state() is not None:
        if time.monotonic() >= deadline:
            raise RuntimeError(
                "Supervisor is still stopping. PostgreSQL was left running."
            )
        time.sleep(0.2)


def start(open_browser: bool) -> int:
    if _state() is not None:
        if not _ready():
            raise RuntimeError("The managed instance is running but not ready.")
    else:
        node = shutil.which("node")
        vite = ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
        if not node or not vite.is_file() or sys.prefix == sys.base_prefix:
            raise RuntimeError("Install dependencies in the dedicated workspace.")
        for port in (API_PORT, UI_PORT):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
        if ENV_FILE.exists():
            _environment()
        if NATIVE_PRODUCTION.is_file() and not (NATIVE_DIST / "index.html").is_file():
            raise RuntimeError("Build the local Native production distribution first.")
        already_running = _postgres("Status")
        state = None
        supervisor = None
        try:
            _postgres("Start")
            env = _environment()
            if NATIVE_PRODUCTION.is_file():
                if not check_database(env["REIP_DATABASE_URL"]):
                    raise RuntimeError("The approved production schema is not ready.")
            else:
                result = subprocess.run(
                    [sys.executable, "-m", "backend.reip.cli", "migrate"],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    timeout=45,
                    check=False,
                )
                if result.returncode:
                    raise RuntimeError("Dedicated database migration failed.")
            token = uuid4().hex
            windows = subprocess.STARTUPINFO(
                dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE
            )
            with (RUNTIME / "supervisor.log").open("ab") as log:
                supervisor = subprocess.Popen(
                    [sys.executable, "-m", "scripts.local_app", "supervise", token],
                    cwd=ROOT,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    startupinfo=windows,
                    creationflags=subprocess.CREATE_NEW_CONSOLE,
                )
            state = {
                "token": token,
                "pid": supervisor.pid,
                "created": psutil.Process(supervisor.pid).create_time(),
            }
            temporary = RUNTIME / f"state-{token}.tmp"
            with temporary.open("x", encoding="utf-8") as file:
                json.dump(state, file)
            temporary.replace(STATE)
            for _ in range(75):
                if supervisor.poll() is not None:
                    raise RuntimeError(
                        "A managed service exited early. Check local logs."
                    )
                if _ready():
                    break
                time.sleep(0.3)
            else:
                raise RuntimeError(
                    "Managed services did not become ready. Check local logs."
                )
        except Exception:
            if supervisor is not None and supervisor.poll() is None:
                if state is not None:
                    _signal_stop(state)
                supervisor.wait(timeout=30)
            if not already_running and _postgres("Status"):
                _postgres("Stop")
            raise
    status()
    if open_browser:
        webbrowser.open(UI + "/")
    return 0


def stop(keep_postgres: bool = False) -> int:
    state = _state()
    if state is not None:
        flag = RUNTIME / f"stop-{state['token']}.flag"
        if not flag.exists():
            _signal_stop(state)
        _wait_stopped()
    if not keep_postgres and _postgres("Status"):
        _postgres("Stop")
    STATE.unlink(missing_ok=True)
    return status()


def _serve_api() -> None:
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(
            "backend.reip.main:app",
            host="127.0.0.1",
            port=API_PORT,
            access_log=False,
            timeout_graceful_shutdown=10,
        )
    )
    signal.signal(signal.SIGBREAK, lambda *_: setattr(server, "should_exit", True))
    server.run()


def _stop_child(child: subprocess.Popen) -> None:
    if child.poll() is None:
        with contextlib.suppress(OSError):
            child.send_signal(signal.CTRL_BREAK_EVENT)
    try:
        child.wait(timeout=12)
    except subprocess.TimeoutExpired:
        process = psutil.Process(child.pid)
        for descendant in process.children(recursive=True):
            with contextlib.suppress(psutil.NoSuchProcess):
                descendant.kill()
        child.kill()
        child.wait(timeout=5)


def supervise(token: str) -> int:
    flag = RUNTIME / f"stop-{token}.flag"
    vite_mode = (
        ["preview", "--mode", "native", "--outDir", str(NATIVE_DIST)]
        if NATIVE_PRODUCTION.is_file()
        else []
    )
    commands = (
        ("backend", ROOT, [sys.executable, "-m", "scripts.local_app", "serve-api"]),
        (
            "frontend",
            ROOT / "frontend",
            [
                shutil.which("node"),
                str(ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"),
                *vite_mode,
                "--host",
                "127.0.0.1",
                "--port",
                str(UI_PORT),
                "--strictPort",
            ],
        ),
    )
    children = []
    try:
        for name, directory, command in commands:
            with (RUNTIME / f"{name}.log").open("ab") as log:
                children.append(
                    subprocess.Popen(
                        command,
                        cwd=directory,
                        stdin=subprocess.DEVNULL,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
                    )
                )
        while not flag.exists():
            if any(child.poll() is not None for child in children):
                return 1
            time.sleep(0.2)
        return 0
    finally:
        for child in reversed(children):
            _stop_child(child)
        flag.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=("start", "stop", "status", "supervise", "serve-api")
    )
    parser.add_argument("token", nargs="?")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--keep-postgres",
        action="store_true",
        help="Stop the managed API and frontend while keeping the dedicated database online.",
    )
    args = parser.parse_args()
    if args.keep_postgres and args.action != "stop":
        parser.error("--keep-postgres requires stop")
    try:
        if args.action == "serve-api":
            _serve_api()
            return 0
        if args.action == "supervise":
            if not re.fullmatch(r"[0-9a-f]{32}", args.token or ""):
                raise RuntimeError("Invalid supervisor identity.")
            return supervise(args.token)
        with _operation():
            if args.action == "start":
                return start(not args.no_browser)
            return stop(args.keep_postgres) if args.action == "stop" else status()
    except (
        OSError,
        RuntimeError,
        ValueError,
        psutil.Error,
        subprocess.SubprocessError,
    ) as error:
        detail = str(error) if type(error) is RuntimeError else type(error).__name__
        print(f"APELSINAI: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
