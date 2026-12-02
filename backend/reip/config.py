"""Configuration for the local Research edition."""

import os
import re
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FRONTEND_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
LOCAL_AUTHORITY = re.compile(
    r"(?:localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?", re.IGNORECASE
)


def is_local_authority(authority: str) -> bool:
    match = LOCAL_AUTHORITY.fullmatch(authority)
    if match is None:
        return False
    port = match.group(1)
    return port is None or 0 < int(port) <= 65535


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    database_url: SecretStr | None = None
    data_dir: Path = PROJECT_ROOT / "data"
    frontend_origins: tuple[str, ...] = DEFAULT_FRONTEND_ORIGINS
    ai_artifact_root: Path | None = None
    embedding_artifact_root: Path | None = None

    @property
    def embedding_dir(self) -> Path:
        return (
            self.embedding_artifact_root
            or self.data_dir / "embedding-models" / "multilingual-e5-small"
        )

    @field_validator("data_dir", mode="after")
    @classmethod
    def resolve_data_dir(cls, path: Path) -> Path:
        return Path(os.path.abspath(PROJECT_ROOT / path))

    @field_validator("frontend_origins")
    @classmethod
    def validate_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        validated = []
        for origin in origins:
            normalized = origin.strip().rstrip("/").lower()
            scheme, _, authority = normalized.partition("://")
            if scheme not in {"http", "https"} or not is_local_authority(authority):
                raise ValueError("Frontend origins must be loopback HTTP(S) origins.")
            validated.append(normalized)
        return tuple(dict.fromkeys(validated))

    @classmethod
    def from_env(cls) -> "Settings":
        local_env = dotenv_values(PROJECT_ROOT / ".env", interpolate=False)

        def configured(name: str) -> str | None:
            return os.environ.get(name, local_env.get(name))

        origins = configured("REIP_FRONTEND_ORIGINS")
        return cls(
            database_url=configured("REIP_DATABASE_URL") or None,
            data_dir=configured("REIP_DATA_DIR") or PROJECT_ROOT / "data",
            ai_artifact_root=(
                Path(os.path.abspath(PROJECT_ROOT / model_root))
                if (model_root := configured("REIP_AI_ARTIFACT_ROOT"))
                else None
            ),
            embedding_artifact_root=(
                Path(os.path.abspath(PROJECT_ROOT / embedding_root))
                if (embedding_root := configured("REIP_E5_ARTIFACT_ROOT"))
                else None
            ),
            frontend_origins=(
                tuple(origin.strip() for origin in origins.split(",") if origin.strip())
                if origins is not None
                else DEFAULT_FRONTEND_ORIGINS
            ),
        )
