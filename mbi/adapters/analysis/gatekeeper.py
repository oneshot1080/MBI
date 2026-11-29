"""Optional Stage-1 CPU ONNX Gatekeeper (A1: e5-small + pure-JSON linear classifier + hard-pass)."""

from __future__ import annotations

import importlib.util
import json
import logging
import math
import re
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mbi.domain.models import Message

logger = logging.getLogger(__name__)

HARD_PASS_RE = re.compile(
    r"(CVE-202[5-9]-\d{4,7}|cisa\s*kev|\bkev\b|zero[-\s]?day|\b0[-\s]?day\b|"
    r"ransomware|vietnam|việt nam|ngân hàng|banking|swift)",
    re.IGNORECASE,
)

GATEKEEPER_DEPENDENCIES = ("numpy", "onnxruntime", "tokenizers")

_BASE_RETRY_SECONDS = 30.0
_MAX_RETRY_SECONDS = 600.0


@dataclass(frozen=True, slots=True)
class GatekeeperConfig:
    """Configuration for optional Stage-1 pre-LLM message filtering."""

    enabled: bool = False
    onnx_model_path: str = "models/gatekeeper/e5_small_int8.onnx"
    tokenizer_path: str = "models/gatekeeper/e5_tokenizer.json"
    classifier_path: str = "models/gatekeeper/mti_a1_classifier.json"
    threshold: float | None = None
    use_hard_pass: bool = True
    num_threads: int = 4


@dataclass(frozen=True, slots=True)
class GatekeeperDecision:
    """Routing decision for a single message evaluated by the Stage-1 gatekeeper."""

    passed: bool
    probability: float | None
    reason: str


@dataclass(frozen=True, slots=True)
class LinearArtifact:
    """Pure-JSON linear classification artifact (StandardScaler + LogisticRegression)."""

    scaler_mean: tuple[float, ...]
    scaler_scale: tuple[float, ...]
    coef: tuple[float, ...]
    intercept: float
    threshold: float
    query_prefix: str = "query: "
    max_length: int = 512


def load_linear_artifact(path: Path) -> LinearArtifact:
    """Load and validate a serialized linear classifier artifact from JSON."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Classifier artifact must be a JSON object")
    mean = tuple(float(x) for x in raw["scaler_mean"])
    scale = tuple(float(x) or 1.0 for x in raw["scaler_scale"])
    coef = tuple(float(x) for x in raw["coef"])
    if not mean or len(mean) != len(scale) or len(mean) != len(coef):
        raise ValueError("Mismatched feature dimensions in gatekeeper classifier artifact")
    return LinearArtifact(
        scaler_mean=mean,
        scaler_scale=scale,
        coef=coef,
        intercept=float(raw["intercept"]),
        threshold=float(raw["threshold"]),
        query_prefix=str(raw.get("query_prefix", "query: ")),
        max_length=max(16, int(raw.get("max_length", 512))),
    )


def gatekeeper_setup_problems(config: GatekeeperConfig) -> list[str]:
    """Return the setup problems that would silently disable an enabled Stage-1 gatekeeper."""
    if not config.enabled:
        return []
    problems: list[str] = []
    for label, raw_path in (
        ("onnx model", config.onnx_model_path),
        ("tokenizer", config.tokenizer_path),
        ("classifier artifact", config.classifier_path),
    ):
        path = Path(raw_path)
        if not path.is_file():
            problems.append(f"gatekeeper {label} missing: {path}")
    missing = [
        name for name in GATEKEEPER_DEPENDENCIES if importlib.util.find_spec(name) is None
    ]
    if missing:
        problems.append(
            "gatekeeper dependencies missing: "
            + ", ".join(missing)
            + " (install the optional extra: pip install '.[gatekeeper]')"
        )
    if not problems:
        try:
            load_linear_artifact(Path(config.classifier_path))
        except Exception as error:  # noqa: BLE001 - readiness must never raise
            problems.append(f"gatekeeper classifier artifact invalid: {error}")
    return problems


def score_embedding(embedding: Sequence[float] | Any, artifact: LinearArtifact) -> float:
    """Compute calibrated positive probability from a single L2-normalized embedding."""
    if len(embedding) != len(artifact.coef):
        raise ValueError(
            f"embedding dimension {len(embedding)} does not match "
            f"artifact dimension {len(artifact.coef)}"
        )
    z = 0.0
    for idx, raw_val in enumerate(embedding):
        scaled = (float(raw_val) - artifact.scaler_mean[idx]) / artifact.scaler_scale[idx]
        z += scaled * artifact.coef[idx]
    logit = max(-60.0, min(60.0, z + artifact.intercept))
    return 1.0 / (1.0 + math.exp(-logit))


class Stage1Gatekeeper:
    """Fail-open CPU ONNX gatekeeper filtering clear excluded chatter before LLM extraction."""

    def __init__(self, config: GatekeeperConfig) -> None:
        self._config = config
        self._session: Any = None
        self._input_names: set[str] = set()
        self._tokenizer: Any = None
        self._artifact: LinearArtifact | None = None
        self._np: Any = None
        self._failures = 0
        self._disabled_until = 0.0
        self._last_problem: str | None = None
        self._load_lock = threading.Lock()

    @property
    def config(self) -> GatekeeperConfig:
        return self._config

    @property
    def last_problem(self) -> str | None:
        """Last fail-open reason, cleared as soon as the gatekeeper recovers."""
        return self._last_problem

    @property
    def is_ready(self) -> bool:
        return self._session is not None and self._tokenizer is not None and self._artifact is not None

    @property
    def effective_threshold(self) -> float:
        """Configured threshold, else the artifact threshold once it is loaded."""
        if self._config.threshold is not None:
            return float(self._config.threshold)
        if self._artifact is not None:
            return self._artifact.threshold
        raise RuntimeError(
            "gatekeeper threshold is unknown until the classifier artifact is loaded"
        )

    def _record_failure(self, stage: str, error: Exception) -> None:
        """Fail open with exponential backoff; retry later instead of disabling for the process."""
        signature = f"{stage}: {error}"
        self._failures += 1
        delay = min(
            _MAX_RETRY_SECONDS, _BASE_RETRY_SECONDS * (2 ** min(self._failures - 1, 6))
        )
        self._disabled_until = time.monotonic() + delay
        if signature != self._last_problem:
            logger.warning(
                "[gatekeeper] Failing open for %.0fs after %s error: %s",
                delay,
                stage,
                error,
            )
        self._last_problem = signature

    def _record_success(self) -> None:
        if self._last_problem is not None:
            logger.warning("[gatekeeper] Recovered after %s", self._last_problem)
        self._failures = 0
        self._disabled_until = 0.0
        self._last_problem = None

    def ensure_loaded(self) -> bool:
        """Load the Stage-1 model once; safe to call from several worker threads."""
        return self._ensure_loaded()

    def _ensure_loaded(self) -> bool:
        if time.monotonic() < self._disabled_until:
            return False
        if self.is_ready:
            return True
        # Chunks are extracted in parallel through asyncio.to_thread, so the first
        # touch can arrive from several threads at once: load the 400MB session once.
        with self._load_lock:
            if time.monotonic() < self._disabled_until:
                return False
            if self.is_ready:
                return True
            try:
                self._load_runtime()
            except Exception as exc:  # noqa: BLE001 - fail open by contract
                self._record_failure("init", exc)
                return False
            self._record_success()
            return True

    def _load_runtime(self) -> None:
        """Load ONNX session, tokenizer and artifact; raises when setup is impossible."""
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        artifact_path = Path(self._config.classifier_path)
        onnx_path = Path(self._config.onnx_model_path)
        tok_path = Path(self._config.tokenizer_path)
        if not (artifact_path.is_file() and onnx_path.is_file() and tok_path.is_file()):
            raise FileNotFoundError(
                f"Missing gatekeeper files: onnx={onnx_path.exists()}, "
                f"tok={tok_path.exists()}, cls={artifact_path.exists()}"
            )

        artifact = load_linear_artifact(artifact_path)
        tok = Tokenizer.from_file(str(tok_path))
        # One message per encode (batched encoding measured slower on this CPU model),
        # so padding a batch of one would do nothing.
        tok.enable_truncation(max_length=artifact.max_length)

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, int(self._config.num_threads))
        sess = ort.InferenceSession(
            str(onnx_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self._np = np
        self._artifact = artifact
        self._tokenizer = tok
        self._session = sess
        self._input_names = {inp.name for inp in sess.get_inputs()}

    def _encode_single(self, text: str) -> Any:
        assert self._artifact is not None and self._np is not None
        prefixed = f"{self._artifact.query_prefix}{text}"
        enc = self._tokenizer.encode(prefixed)
        np = self._np
        ids = np.array([enc.ids], dtype=np.int64)
        mask = np.array([enc.attention_mask], dtype=np.int64)
        feed: dict[str, Any] = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._input_names:
            feed["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
        last_hidden = self._session.run(None, feed)[0]
        m = mask[:, :, None].astype(np.float32)
        pooled = (last_hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        return (pooled / np.clip(norms, 1e-12, None))[0]

    def evaluate_text(self, text: str) -> GatekeeperDecision:
        """Return whether a raw message text should pass to Stage-2 LLM extraction."""
        if not self._config.enabled:
            return GatekeeperDecision(passed=True, probability=None, reason="disabled")
        if self._config.use_hard_pass and HARD_PASS_RE.search(text):
            return GatekeeperDecision(passed=True, probability=None, reason="hard_pass")
        if not self._ensure_loaded():
            return GatekeeperDecision(passed=True, probability=None, reason="fail_open")
        try:
            assert self._artifact is not None
            emb = self._encode_single(text)
            prob = round(score_embedding(emb.tolist(), self._artifact), 6)
            self._record_success()
            passed = prob >= self.effective_threshold
            return GatekeeperDecision(
                passed=passed,
                probability=prob,
                reason="above_threshold" if passed else "filtered",
            )
        except Exception as exc:  # noqa: BLE001 - fail open by contract
            self._record_failure("inference", exc)
            return GatekeeperDecision(passed=True, probability=None, reason="fail_open")

    def evaluate_batch(self, messages: Sequence[Message]) -> list[tuple[Message, GatekeeperDecision]]:
        """Evaluate a sequence of messages cleanly preserving order."""
        return [(msg, self.evaluate_text(msg.text)) for msg in messages]


__all__ = [
    "GATEKEEPER_DEPENDENCIES",
    "HARD_PASS_RE",
    "GatekeeperConfig",
    "GatekeeperDecision",
    "LinearArtifact",
    "Stage1Gatekeeper",
    "gatekeeper_setup_problems",
    "load_linear_artifact",
    "score_embedding",
]
