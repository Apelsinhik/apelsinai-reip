"""Experimental local-only llama.cpp provider for approved REIP models."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from zipfile import ZipFile

import httpx
import psutil

from .config import PROJECT_ROOT
from .storage import _plain_path, _validate_ancestors

RUNTIME = "b12774"
MODEL = "unsloth/Qwen3-1.7B-GGUF"
REVISION = "d7f544eead698dbd1f15126ef60b45a1e1933222"
MODEL_NAME = "Qwen3-1.7B-Q4_K_M.gguf"
MODEL_SHA = "b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897"
ZIP_NAME = "llama-b12774-bin-win-cpu-x64.zip"
ZIP_SHA = "44b70b20f3374eec3d16a002beceefef33cc3565678caeb3eea5f6cacba61836"
RAM_RESERVE = 2 * 1024**3
DISK_RESERVE = 5 * 1024**3
RSS_LIMIT = 3 * 1024**3
RESEARCH_RSS_LIMIT = 5 * 1024**3


@dataclass(frozen=True)
class ModelArtifact:
    repository: str
    revision: str
    filename: str
    sha256: str
    size: int
    startup_rss_bytes: int
    thinking_switch: bool


QWEN_17 = ModelArtifact(
    MODEL, REVISION, MODEL_NAME, MODEL_SHA, 1_107_409_472, RSS_LIMIT, True
)
QWEN_4 = ModelArtifact(
    "unsloth/Qwen3-4B-Instruct-2507-GGUF",
    "a06e946bb6b655725eafa393f4a9745d460374c9",
    "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597",
    2_497_281_120,
    2_497_281_120 + 288 * 1024**2 + 1536 * 1024**2,
    False,
)


class LocalInferenceError(RuntimeError):
    """A bounded setup, resource, or local runtime failure."""


class LocalResourceLimit(LocalInferenceError):
    """The CPU runtime cannot start within the local resource budget."""


@dataclass(frozen=True)
class Profile:
    threads: int = 4
    context: int = 2048
    max_tokens: int = 512
    timeout_seconds: int = 60
    seed: int = 4242
    batch: int | None = None
    microbatch: int | None = None
    repack: bool | None = None

    def __post_init__(self):
        if (
            self.threads not in {2, 4}
            or not 256 <= self.context <= 2048
            or not 1 <= self.max_tokens <= 512
            or self.max_tokens >= self.context
            or not 1 <= self.timeout_seconds <= 120
        ):
            raise ValueError("Unsupported experimental CPU profile")
        if (self.batch, self.microbatch) not in {(None, None), (256, 128), (128, 64)}:
            raise ValueError("Unsupported CPU batch configuration")

    def settings(self) -> dict:
        return {key: value for key, value in asdict(self).items() if value is not None}


def artifact_digest(path: Path) -> str:
    _validate_ancestors(path.parent)
    _plain_path(path, directory=False)
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def approved_files(
    artifact: ModelArtifact = QWEN_17, *, artifact_root: Path | None = None
) -> tuple[Path, Path]:
    if artifact not in (QWEN_17, QWEN_4):
        raise ValueError("Model artifact is not approved for this workspace")
    root = artifact_root if artifact_root is not None else PROJECT_ROOT / "data"
    model = root / "ai-models" / artifact.filename
    archive = root / "ai-downloads" / ZIP_NAME
    if (
        artifact_digest(model) != artifact.sha256
        or model.stat().st_size != artifact.size
    ):
        raise LocalInferenceError("Approved model failed integrity verification")
    if artifact_digest(archive) != ZIP_SHA or archive.stat().st_size != 25_288_075:
        raise LocalInferenceError(
            "Approved runtime archive failed integrity verification"
        )
    runtime = root / "ai-runtime" / f"llama-{RUNTIME}"
    _validate_ancestors(runtime)
    with ZipFile(archive) as source:
        executables = [
            item
            for item in source.infolist()
            if Path(item.filename).name == "llama-server.exe"
        ]
        if len(executables) != 1:
            raise LocalInferenceError("Archive has no unique llama-server executable")
        executable = runtime / executables[0].filename
        for entry in source.infolist():
            if Path(entry.filename).suffix.casefold() not in {".exe", ".dll"}:
                continue
            with source.open(entry) as original:
                expected = hashlib.file_digest(original, "sha256").hexdigest()
            if artifact_digest(runtime / entry.filename) != expected:
                raise LocalInferenceError(
                    "Portable runtime files differ from the approved archive"
                )
    return executable, model


class LocalLlamaProvider:
    def __init__(
        self,
        executable: Path,
        model: Path,
        profile: Profile,
        logfile: Path,
        *,
        artifact: ModelArtifact = QWEN_17,
        rss_limit_bytes: int = RSS_LIMIT,
        cancel: Event | None = None,
    ):
        if artifact not in (QWEN_17, QWEN_4) or model.name != artifact.filename:
            raise ValueError("Model file does not match the approved artifact")
        if not artifact.startup_rss_bytes <= rss_limit_bytes <= RESEARCH_RSS_LIMIT:
            raise ValueError("RSS budget cannot accommodate the approved model")
        self.executable = executable
        self.model = model
        self.artifact = artifact
        self.rss_limit_bytes = rss_limit_bytes
        self.profile = profile
        self.logfile = logfile
        self.cancel = cancel
        self.process = None
        self.http = None
        self.thread = None
        self.finished = Event()
        self.peak_rss_bytes = 0
        self.min_available_ram_bytes = psutil.virtual_memory().available
        self.min_free_disk_bytes = shutil.disk_usage(PROJECT_ROOT).free
        self.peak_system_cpu_percent = 0.0
        self.peak_ai_cpu_percent = 0.0
        self.load_ms = None
        self.template_sha256 = None
        self.start_available_ram_bytes = None
        self.deadline = None
        self.failure = None

    def _resources(self, *, starting: bool = False):
        if self.cancel is not None and self.cancel.is_set():
            return "Local inference was stopped"
        available = psutil.virtual_memory().available
        disk = shutil.disk_usage(PROJECT_ROOT).free
        self.min_available_ram_bytes = min(self.min_available_ram_bytes, available)
        self.min_free_disk_bytes = min(self.min_free_disk_bytes, disk)
        if starting:
            self.start_available_ram_bytes = available
        required = RAM_RESERVE + (self.artifact.startup_rss_bytes if starting else 0)
        if available < required:
            return (
                f"Available system RAM {available} B is below the required {required} B"
            )
        if disk < DISK_RESERVE:
            return "Free disk space is below 5 GiB"
        return None

    def _terminate(self):
        if self.process is None or self.process.poll() is not None:
            return
        try:
            owner = psutil.Process(self.process.pid)
            for child in reversed(owner.children(recursive=True)):
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    pass
            self.process.kill()
        except psutil.NoSuchProcess:
            pass

    def _monitor(self):
        root = psutil.Process(self.process.pid)
        previous = None
        psutil.cpu_percent()
        while not self.finished.is_set():
            try:
                members = [root, *root.children(recursive=True)]
                rss = 0
                cpu_seconds = 0.0
                for member in members:
                    try:
                        rss += member.memory_info().rss
                        cpu = member.cpu_times()
                        cpu_seconds += cpu.user + cpu.system
                    except psutil.NoSuchProcess:
                        continue
            except psutil.NoSuchProcess:
                return
            now = monotonic()
            self.peak_rss_bytes = max(self.peak_rss_bytes, rss)
            self.peak_system_cpu_percent = max(
                self.peak_system_cpu_percent, psutil.cpu_percent()
            )
            if previous is not None:
                self.peak_ai_cpu_percent = max(
                    self.peak_ai_cpu_percent,
                    (cpu_seconds - previous[1])
                    * 100
                    / (now - previous[0])
                    / (psutil.cpu_count() or 1),
                )
            previous = now, cpu_seconds
            self.failure = self._resources()
            if rss >= self.rss_limit_bytes:
                self.failure = (
                    f"AI process tree reached RSS limit {self.rss_limit_bytes} B"
                )
            if self.deadline is not None and now >= self.deadline:
                self.failure = (
                    self.failure or "Local inference exceeded the per-request deadline"
                )
            if self.failure:
                self._terminate()
                return
            self.finished.wait(0.1)

    def __enter__(self):
        reason = self._resources(starting=True)
        if reason:
            raise LocalResourceLimit(reason)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        args = [
            str(self.executable),
            "--model",
            str(self.model),
            "--alias",
            self.artifact.filename,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ctx-size",
            str(self.profile.context),
            "--threads",
            str(self.profile.threads),
            "--threads-batch",
            str(self.profile.threads),
            "--parallel",
            "1",
            "--gpu-layers",
            "0",
            "--no-webui",
            "--no-cache-prompt",
            "--jinja",
            "--reasoning",
            "off",
            "--reasoning-budget",
            "0",
        ]
        if self.artifact.thinking_switch:
            args.extend(("--chat-template-kwargs", '{"enable_thinking":false}'))
        if self.profile.batch is not None:
            args.extend(
                (
                    "--batch-size",
                    str(self.profile.batch),
                    "--ubatch-size",
                    str(self.profile.microbatch),
                )
            )
        if self.profile.repack is False:
            args.append("--no-repack")
        try:
            begin = monotonic()
            env = {
                key: value
                for key, value in os.environ.items()
                if not key.upper().startswith(("LLAMA_ARG_", "HF_", "LLAMA_CACHE"))
            }
            env["HF_HUB_OFFLINE"] = "1"
            with self.logfile.open("xb") as log:
                self.process = subprocess.Popen(
                    args,
                    cwd=self.executable.parent,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            self.thread = Thread(target=self._monitor, name="reip-llm-limits")
            self.thread.start()
            self.http = httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                trust_env=False,
                timeout=httpx.Timeout(self.profile.timeout_seconds, connect=1),
            )
            while monotonic() - begin < 45:
                if self.failure or self.process.poll() is not None:
                    raise LocalInferenceError(
                        self.failure or "Portable runtime exited before health check"
                    )
                try:
                    health = self.http.get("/health", timeout=1)
                    if (
                        health.status_code == 200
                        and health.json().get("status") == "ok"
                    ):
                        break
                except httpx.HTTPError:
                    pass
                sleep(0.1)
            else:
                raise LocalInferenceError("Local model did not become healthy in 45 s")
            self.load_ms = round(1000 * (monotonic() - begin), 1)
            props = self.http.get("/props", timeout=3)
            props.raise_for_status()
            template = props.json().get("chat_template")
            if not isinstance(template, str) or "<|im_start|>" not in template:
                raise LocalInferenceError(
                    "Expected model-provided Qwen chat template is missing"
                )
            self.template_sha256 = hashlib.sha256(template.encode()).hexdigest()
            return self
        except (httpx.HTTPError, ValueError) as exc:
            self.__exit__()
            raise LocalInferenceError(
                self.failure
                or f"Local runtime did not return its profile: {type(exc).__name__}"
            ) from None
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        self.finished.set()
        self._terminate()
        if self.http is not None:
            self.http.close()
        if self.process is not None:
            self.process.wait(timeout=10)
        if self.thread is not None:
            self.thread.join(timeout=2)

    def extract(
        self, prompt: str, description: str, structured: dict | None, schema: dict
    ) -> dict:
        if self.failure or self.http is None or self.process.poll() is not None:
            raise LocalInferenceError(self.failure or "Local provider is not active")
        inputs = {"description": description}
        if structured is not None:
            inputs["structured"] = structured
        messages = [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(
                    inputs,
                    ensure_ascii=False,
                ),
            },
        ]
        payload = {
            "model": self.artifact.filename,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "reip_extraction",
                    "strict": True,
                    "schema": schema,
                },
            },
            "max_tokens": self.profile.max_tokens,
            "temperature": 0,
            "top_k": 1,
            "top_p": 1,
            "seed": self.profile.seed,
        }
        begin = monotonic()
        self.deadline = begin + self.profile.timeout_seconds
        fragments = []
        usage, timings = {}, {}
        first = finish = None
        try:
            with self.http.stream(
                "POST", "/v1/chat/completions", json=payload
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line.removeprefix("data: ")
                    if data == "[DONE]":
                        break
                    event = json.loads(data)
                    usage = event.get("usage") or usage
                    timings = event.get("timings") or timings
                    for choice in event.get("choices", []):
                        delta = choice.get("delta", {})
                        if (
                            delta.get("tool_calls")
                            or delta.get("reasoning_content")
                            or delta.get("reasoning")
                        ):
                            raise LocalInferenceError(
                                "Runtime returned a tool call or reasoning with CPU extraction profile"
                            )
                        content = delta.get("content")
                        if content:
                            first = monotonic() if first is None else first
                            fragments.append(content)
                        finish = choice.get("finish_reason") or finish
        except httpx.HTTPError as exc:
            code = (
                exc.response.status_code
                if isinstance(exc, httpx.HTTPStatusError)
                else type(exc).__name__
            )
            raise LocalInferenceError(
                self.failure or f"Local inference request failed: {code}"
            ) from None
        except json.JSONDecodeError:
            raise LocalInferenceError(
                "Local runtime returned invalid SSE JSON"
            ) from None
        finally:
            self.deadline = None
        end = monotonic()
        if self.failure or first is None or finish not in {"stop", "length"}:
            raise LocalInferenceError(
                self.failure
                or f"Local inference returned an incomplete response: {finish}"
            )
        return {
            "content": "".join(fragments),
            "elapsed_ms": round(1000 * (end - begin), 2),
            "ttft_ms": round(1000 * (first - begin), 2),
            "input_tokens": usage.get("prompt_tokens", timings.get("prompt_n")),
            "generated_tokens": usage.get(
                "completion_tokens", timings.get("predicted_n")
            ),
            "generation_ms": timings.get("predicted_ms")
            or round(1000 * (end - first), 2),
            "timings_source": "server"
            if timings.get("predicted_ms")
            else "first_content_to_stream_end",
            "finish_reason": finish,
        }

    def measurements(self) -> dict:
        return {
            "model": self.artifact.repository,
            "revision": self.artifact.revision,
            "model_sha256": self.artifact.sha256,
            "provider": f"llama.cpp:{RUNTIME}:cpu",
            "profile": self.profile.settings(),
            "chat_template_sha256": self.template_sha256,
            "load_ms": self.load_ms,
            "start_available_ram_bytes": self.start_available_ram_bytes,
            "estimated_startup_rss_bytes": self.artifact.startup_rss_bytes,
            "rss_limit_bytes": self.rss_limit_bytes,
            "peak_rss_bytes": self.peak_rss_bytes,
            "min_available_ram_bytes": self.min_available_ram_bytes,
            "min_free_disk_bytes": self.min_free_disk_bytes,
            "peak_system_cpu_percent": self.peak_system_cpu_percent,
            "peak_ai_cpu_percent": round(self.peak_ai_cpu_percent, 2),
            "peak_vram_bytes": None,
            "measurement_scope": "llama-server process tree, 100ms samples; CPU-only",
        }
