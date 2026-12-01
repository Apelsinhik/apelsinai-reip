"""Inspect or remove abandoned temporary Parquet stages in the local store."""

import argparse

from .config import PROJECT_ROOT, Settings
from .storage import ArtifactStore, StorageError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Remove stages older than 24 hours"
    )
    args = parser.parse_args()
    settings = Settings.from_env()
    if settings.data_dir != PROJECT_ROOT / "data":
        parser.error("Maintenance requires the project data directory")
    try:
        count = ArtifactStore(settings.data_dir).discard_staging(
            older_than_seconds=86400, dry_run=not args.apply
        )
    except (OSError, StorageError) as exc:
        print(f"Temporary stage inspection failed ({type(exc).__name__}).")
        return 1
    print(f"{'Removed' if args.apply else 'Eligible'} temporary stages: {count}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
