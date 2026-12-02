"""Pinned, offline E5 CPU inference in a short-lived, monitored process."""

import hashlib
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from time import perf_counter
from typing import Literal

import psutil

from .local_llm import DISK_RESERVE, RAM_RESERVE, RESEARCH_RSS_LIMIT
from .storage import _plain_path, _validate_ancestors

MODEL = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
PROFILE = f"{MODEL}@{REVISION}:onnx-fp32:masked-mean-l2-v1"
DIMENSIONS = 384
MAX_TOKENS = 512
MAX_TEXT = 12_000
MAX_ROWS = 200
BATCH_SIZE = 8
STARTUP_RESERVE = int(1.5 * 1024**3)
REQUEST_SECONDS = 150
Prefix = Literal["query", "passage"]


@dataclass(frozen=True)
class Artifact:
    size: int
    fingerprint: str
    lfs: bool = False


ARTIFACTS = {
    "onnx/model.onnx": Artifact(
        470_268_510,
        "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
        True,
    ),
    "tokenizer.json": Artifact(
        17_082_730,
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        True,
    ),
    "config.json": Artifact(655, "60a2a84020f1d74cc53ea9e8c4e91cf4af6c2b68"),
    "tokenizer_config.json": Artifact(443, "059214673d9d6d2ee319411e2ffec8c024b816d5"),
    "special_tokens_map.json": Artifact(
        167, "e0b1d18ecd0ae4ff1d47bd297d910c0cf83e504b"
    ),
}


class EmbeddingError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def verify_artifact(path: Path, entry: Artifact) -> str:
    _validate_ancestors(path.parent)
    _plain_path(path, directory=False)
    if path.stat().st_size != entry.size:
        raise EmbeddingError("embedding_integrity")
    if entry.lfs:
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        actual = digest
    else:
        payload = path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        actual = hashlib.sha1(
            f"blob {len(payload)}\0".encode() + payload, usedforsecurity=False
        ).hexdigest()
    if actual != entry.fingerprint:
        raise EmbeddingError("embedding_integrity")
    return digest


def model_health(root: Path) -> dict:
    installed = all((root / name).is_file() for name in ARTIFACTS)
    dependencies = all(
        importlib.util.find_spec(name)
        for name in ("onnxruntime", "tokenizers", "numpy")
    )
    return {
        "model": MODEL,
        "revision": REVISION,
        "profile": PROFILE,
        "dimensions": DIMENSIONS,
        "status": "configured"
        if installed and dependencies
        else "missing_dependencies"
        if installed
        else "missing_artifacts",
    }


def _input(texts: list[str], prefix: str) -> None:
    if (
        prefix not in {"query", "passage"}
        or not 1 <= len(texts) <= MAX_ROWS
        or not all(
            isinstance(text, str) and text.strip() and len(text) <= MAX_TEXT
            for text in texts
        )
    ):
        raise EmbeddingError("embedding_invalid_input")


def _budget(path: Path, *, startup: bool = False) -> bool:
    required = RAM_RESERVE + (STARTUP_RESERVE if startup else 0)
    return (
        psutil.virtual_memory().available >= required
        and shutil.disk_usage(path).free >= DISK_RESERVE
    )


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        for member in reversed(psutil.Process(process.pid).children(recursive=True)):
            try:
                member.kill()
            except psutil.NoSuchProcess:
                pass
        process.kill()
    except psutil.NoSuchProcess:
        pass


class E5Provider:
    """Serialize bounded batches and release native runtime memory after each operation."""

    def __init__(self, model_dir: Path, budget_dir: Path):
        self.model_dir = model_dir
        self.budget_dir = budget_dir

    def encode(self, texts: list[str], prefix: Prefix) -> dict:
        _input(texts, prefix)
        if model_health(self.model_dir)["status"] != "configured":
            raise EmbeddingError("embedding_unavailable")
        if not _budget(self.budget_dir, startup=True):
            raise EmbeddingError("embedding_resource_limit")
        argv = [sys.executable, "-m", "backend.reip.embeddings", str(self.model_dir)]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        env = os.environ | {
            "HF_HUB_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "PYTHONIOENCODING": "utf-8",
        }
        with subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            env=env,
        ) as child:
            done = Event()
            metrics = {"peak_rss_bytes": 0, "limit": False}

            def monitor():
                while not done.is_set() and child.poll() is None:
                    try:
                        owner = psutil.Process(child.pid)
                        rss = sum(
                            process.memory_info().rss
                            for process in (owner, *owner.children(recursive=True))
                            if process.is_running()
                        )
                        metrics["peak_rss_bytes"] = max(metrics["peak_rss_bytes"], rss)
                        if rss >= RESEARCH_RSS_LIMIT or not _budget(self.budget_dir):
                            metrics["limit"] = True
                            _stop(child)
                            return
                    except psutil.NoSuchProcess:
                        pass
                    except (OSError, psutil.AccessDenied):
                        metrics["limit"] = True
                        _stop(child)
                        return
                    done.wait(0.1)

            watcher = Thread(target=monitor, daemon=True)
            watcher.start()
            try:
                command = json.dumps(
                    {"prefix": prefix, "texts": texts}, ensure_ascii=False
                )
                raw, _ = child.communicate(
                    command.encode("utf-8"), timeout=REQUEST_SECONDS
                )
            except subprocess.TimeoutExpired:
                _stop(child)
                child.communicate(timeout=5)
                raise EmbeddingError("embedding_timeout") from None
            finally:
                done.set()
                watcher.join(timeout=2)
            if metrics["limit"]:
                raise EmbeddingError("embedding_resource_limit")
            try:
                result = json.loads(raw)
            except ValueError:
                raise EmbeddingError("embedding_runtime_error") from None
            if child.returncode != 0:
                code = result.get("error")
                raise EmbeddingError(
                    code if code == "embedding_integrity" else "embedding_runtime_error"
                )
            vectors = result.get("vectors", [])
            if len(vectors) != len(texts) or any(
                len(vector) != DIMENSIONS
                or not all(math.isfinite(value) for value in vector)
                for vector in vectors
            ):
                raise EmbeddingError("embedding_runtime_error")
            return {**result, "peak_rss_bytes": metrics["peak_rss_bytes"]}


def _worker(model_dir: Path, texts: list[str], prefix: Prefix) -> dict:
    _input(texts, prefix)
    for name, entry in ARTIFACTS.items():
        verify_artifact(model_dir / name, entry)
    started = perf_counter()
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    configuration = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
    token_options = json.loads(
        (model_dir / "tokenizer_config.json").read_text(encoding="utf-8")
    )
    special = json.loads(
        (model_dir / "special_tokens_map.json").read_text(encoding="utf-8")
    )
    if (
        configuration["hidden_size"] != DIMENSIONS
        or token_options["model_max_length"] != MAX_TOKENS
    ):
        raise EmbeddingError("embedding_integrity")
    tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
    pad = special["pad_token"]
    pad_id = tokenizer.token_to_id(pad)
    if pad_id is None or any(
        tokenizer.token_to_id(token) is None
        for token in (special["cls_token"], special["sep_token"])
    ):
        raise EmbeddingError("embedding_integrity")
    tokenizer.enable_truncation(max_length=MAX_TOKENS)
    tokenizer.enable_padding(pad_id=pad_id, pad_token=pad)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(model_dir / "onnx/model.onnx"), options, providers=["CPUExecutionProvider"]
    )
    names = {item.name for item in session.get_inputs()}
    if (
        not {"input_ids", "attention_mask"}
        <= names
        <= {"input_ids", "attention_mask", "token_type_ids"}
    ):
        raise EmbeddingError("embedding_integrity")
    if "last_hidden_state" not in {item.name for item in session.get_outputs()}:
        raise EmbeddingError("embedding_integrity")
    loaded = perf_counter()
    vectors = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = tokenizer.encode_batch(
            [f"{prefix}: {value}" for value in texts[start : start + BATCH_SIZE]]
        )
        ids = np.asarray([item.ids for item in batch], dtype=np.int64)
        mask = np.asarray([item.attention_mask for item in batch], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in names:
            inputs["token_type_ids"] = np.asarray(
                [item.type_ids for item in batch], dtype=np.int64
            )
        hidden = session.run(["last_hidden_state"], inputs)[0]
        masked = np.where(mask[..., None].astype(bool), hidden, np.float32(0))
        pooled = masked.sum(axis=1) / mask.sum(axis=1, keepdims=True).astype(np.float32)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        if not np.all(np.isfinite(norms) & (norms > 0)):
            raise EmbeddingError("embedding_runtime_error")
        vectors.extend((pooled / norms).astype(np.float32).tolist())
    return {
        "vectors": vectors,
        "load_ms": round((loaded - started) * 1000, 2),
        "encode_ms": round((perf_counter() - loaded) * 1000, 2),
    }


def main() -> int:
    try:
        args = json.load(sys.stdin)
        result = _worker(Path(sys.argv[1]), args["texts"], args["prefix"])
    except EmbeddingError as exc:
        print(json.dumps({"error": exc.code}))
        return 1
    except (ImportError, OSError, RuntimeError, ValueError, KeyError):
        print(json.dumps({"error": "embedding_runtime_error"}))
        return 1
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
