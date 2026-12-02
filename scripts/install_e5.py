"""Download and verify the single approved E5 model and tokenizer."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

from backend.reip.config import Settings
from backend.reip.embeddings import (
    ARTIFACTS,
    DISK_RESERVE,
    MODEL,
    REVISION,
    verify_artifact,
)
from backend.reip.storage import _validate_ancestors


def install(root: Path, *, download: bool) -> dict:
    _validate_ancestors(root)
    if download and shutil.disk_usage(
        root.parent if root.parent.exists() else Path.cwd()
    ).free < (DISK_RESERVE + sum(item.size for item in ARTIFACTS.values())):
        raise RuntimeError("Insufficient disk reserve for the approved E5 profile.")
    report = {}
    for name, artifact in ARTIFACTS.items():
        target = root / name
        if download and not (target.exists() or target.is_symlink()):
            _validate_ancestors(target.parent)
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(f".{target.name}-{uuid4().hex}.tmp")
            try:
                subprocess.run(
                    [
                        "curl.exe",
                        "-q",
                        "--fail",
                        "--location",
                        "--silent",
                        "--show-error",
                        "--proto",
                        "=https",
                        "--proto-redir",
                        "=https",
                        "--connect-timeout",
                        "20",
                        "--max-time",
                        "480",
                        "--max-filesize",
                        str(artifact.size),
                        "--output",
                        str(temp),
                        f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}",
                    ],
                    check=True,
                )
                verify_artifact(temp, artifact)
                temp.rename(target)
            finally:
                temp.unlink(missing_ok=True)
        report[name] = {
            "bytes": artifact.size,
            "sha256": verify_artifact(target, artifact),
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    settings = Settings.from_env()
    report = install(settings.embedding_dir, download=not args.verify_only)
    print(
        json.dumps(
            {"model": MODEL, "revision": REVISION, "artifacts": report}, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
