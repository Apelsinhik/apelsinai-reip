"""Prepare a pinned local-only UI payload from an authorized Starter Kit."""

import argparse
import hashlib
import json
import tarfile
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

KIT_VERSION = "1.0.0-rc.1"
UI_VERSION = "0.4.0-rc.1"
ARCHIVE = f"04-ui-components/apelsinai-ui-{UI_VERSION}.tgz"
ARCHIVE_SHA = "a67ce915899f8710c337a9580d857122cb0664bf0655e85cb20c1252963323f8"


def replace_if_changed(target: Path, payload: bytes) -> None:
    if target.is_file() and target.read_bytes() == payload:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as temporary:
        temporary.write(payload)
    replacement = Path(temporary.name)
    try:
        replacement.replace(target)
    finally:
        replacement.unlink(missing_ok=True)


def prepare(kit: Path, frontend: Path) -> None:
    kit = kit.resolve(strict=True)
    frontend = frontend.resolve(strict=True)
    target = frontend / "private" / "native-brand"
    if target.resolve() != target or (target / "kit").resolve() != target / "kit":
        raise ValueError("The ignored native build directory must be local.")
    if target.is_relative_to(kit) or kit.is_relative_to(frontend):
        raise ValueError("Keep the Starter Kit outside the frontend.")
    if not (frontend / "vite.config.ts").is_file():
        raise ValueError("Expected the REIP frontend directory.")

    manifest = json.loads((kit / "manifest.json").read_text(encoding="utf-8"))
    archive = kit / ARCHIVE
    if (
        manifest.get("releaseVersion") != KIT_VERSION
        or (kit / "VERSION").read_text(encoding="utf-8").strip() != KIT_VERSION
        or manifest.get("uiArchive") != {"path": ARCHIVE, "sha256": ARCHIVE_SHA}
        or hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA
    ):
        raise ValueError(
            "The Starter Kit or UI archive does not match the pinned release."
        )

    with tarfile.open(archive, "r:gz") as payload:
        for entry in payload:
            relative = PurePosixPath(entry.name)
            if not entry.isfile():
                continue
            if (
                not relative.parts
                or relative.parts[0] != "package"
                or "\\" in entry.name
                or ".." in relative.parts
                or ":" in entry.name
            ):
                raise ValueError("Unexpected archive entry.")
            path = relative.parts[1:]
            if path != ("package.json",) and (not path or path[0] != "dist"):
                continue
            dest = target.joinpath("kit", *path)
            if dest.resolve() != dest:
                raise ValueError("Linked destinations are unsupported.")
            data = payload.extractfile(entry)
            if data is None:
                raise ValueError("UI archive entry could not be read.")
            with data:
                replace_if_changed(dest, data.read())

    package = json.loads((target / "kit" / "package.json").read_text(encoding="utf-8"))
    if package.get("name") != "@apelsinai/ui" or package.get("version") != UI_VERSION:
        raise ValueError("Unexpected UI package metadata.")
    schema = (kit / "product.config.schema.json").read_bytes()
    entry = next(
        item
        for item in manifest["files"]
        if item["path"] == "product.config.schema.json"
    )
    if hashlib.sha256(schema).hexdigest() != entry["sha256"]:
        raise ValueError("ProductConfig schema checksum mismatch.")
    replace_if_changed(target / "product.config.schema.json", schema)
    print(f"Prepared local Starter Kit {KIT_VERSION}, UI {UI_VERSION}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument(
        "--frontend",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "frontend",
    )
    args = parser.parse_args()
    prepare(args.kit, args.frontend)
