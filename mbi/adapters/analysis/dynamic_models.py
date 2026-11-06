"""Dynamic model catalog query, ranking (price -> free first, context window -> 1M first), and rotation pool."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULT_COMMANDCODE_MODELS_URL = "https://api.commandcode.ai/provider/v1/models"
_DEFAULT_OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"


@dataclass(frozen=True, slots=True)
class RankedModelInfo:
    id: str
    name: str
    context_length: int
    is_free: bool
    is_1m_plus: bool
    price_total: float
    endpoint: str = "chat/completions"
    reasoning_effort: str | None = None


def fetch_models_from_endpoint(url: str, timeout: float = 5.0) -> list[dict[str, Any]]:
    """Fetch model list from an OpenAI/OpenRouter compatible models endpoint."""
    if not (url.startswith("http://") or url.startswith("https://")):
        logger.warning("Rejected non-HTTP/HTTPS models endpoint URL: %s", url)
        return []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MTI-Dynamic-Model-Resolver/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            data = json.loads(resp.read().decode("utf-8"))
            return list(data.get("data", []))
    except Exception as exc:
        logger.warning("Failed to fetch models from %s: %s", url, exc)
        return []


def probe_model_availability(model_id: str, timeout: float = 10.0) -> bool:
    """Test if a model is currently responsive via Command Code CLI."""
    bin_path = shutil.which("cmdc") or shutil.which("command-code")
    if not bin_path:
        return True

    cmd = [
        bin_path,
        "-p",
        "1",
        "-m",
        model_id,
        "--output-format",
        "text",
        "--skip-onboarding",
        "--no-session",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, text=True)
        return proc.returncode == 0
    except Exception:
        return False


def rank_models(
    models: list[dict[str, Any]],
    pricing_map: dict[str, tuple[float, float, int]] | None = None,
    *,
    min_context: int = 32000,
    target_context: int = 1_000_000,
) -> list[RankedModelInfo]:
    """Rank models according to user criteria:

    1. Price: Free models first.
    2. Context Window: Models >= target_context (1M) first.
    3. Context Window: Larger context windows first.
    4. Price: Lower price first for paid models.
    """
    pricing = pricing_map or {}
    candidates: list[RankedModelInfo] = []

    for m in models:
        mid = str(m.get("id") or "").strip()
        if not mid:
            continue

        name = str(m.get("name") or mid).strip()
        ctx = int(m.get("context_length") or 0)

        # Detect pricing
        p_prompt, p_comp = 0.0, 0.0
        is_free = False

        lower_id = mid.lower()
        lower_name = name.lower()

        if ":free" in lower_id or lower_id.endswith("-free") or "free" in lower_name:
            is_free = True
        elif mid in pricing:
            p_prompt, p_comp, or_ctx = pricing[mid]
            if p_prompt == 0.0 and p_comp == 0.0:
                is_free = True
            if not ctx and or_ctx:
                ctx = or_ctx

        # Ignore models that do not meet min context or are known embed/image-only
        if ctx and ctx < min_context:
            continue
        if any(ign in lower_id for ign in ("embed", "clip", "tts", "whisper", "vision-only")):
            continue

        price_total = p_prompt + p_comp
        is_1m_plus = (ctx >= target_context)

        candidates.append(
            RankedModelInfo(
                id=mid,
                name=name,
                context_length=ctx,
                is_free=is_free,
                is_1m_plus=is_1m_plus,
                price_total=price_total,
                endpoint="chat/completions",
                reasoning_effort=None,
            )
        )

    # Multi-level sorting:
    # 1. Free first: not is_free (False before True)
    # 2. 1M+ context first: not is_1m_plus (False before True)
    # 3. Context window descending: -context_length
    # 4. Price ascending: price_total
    candidates.sort(
        key=lambda x: (
            not x.is_free,
            not x.is_1m_plus,
            -x.context_length,
            x.price_total,
        )
    )

    return candidates


def query_dynamic_models(
    base_url: str | None = None,
    *,
    min_context: int = 32000,
    top_n: int = 15,
    probe_healthy: bool = False,
) -> list[RankedModelInfo]:
    """Query live models from Command Code API and OpenRouter, returning top ranked candidates."""
    # 1. Query Command Code API models
    cc_url = f"{base_url.rstrip('/')}/models" if base_url else _DEFAULT_COMMANDCODE_MODELS_URL
    cc_models = fetch_models_from_endpoint(cc_url)

    # 2. Query OpenRouter API models for pricing reference
    or_models = fetch_models_from_endpoint(_DEFAULT_OPENROUTER_MODELS_URL)
    pricing_map: dict[str, tuple[float, float, int]] = {}
    for m in or_models:
        p = m.get("pricing", {})
        try:
            p_prompt = float(p.get("prompt", 0) or 0)
            p_comp = float(p.get("completion", 0) or 0)
            pricing_map[str(m.get("id"))] = (p_prompt, p_comp, int(m.get("context_length") or 0))
        except (ValueError, TypeError):
            continue

    # Merge models: if Command Code returned models, prioritize them; otherwise use OpenRouter
    source_models = cc_models if cc_models else or_models
    ranked = rank_models(source_models, pricing_map, min_context=min_context)

    if not probe_healthy:
        return ranked[:top_n]

    healthy_models: list[RankedModelInfo] = []
    for model in ranked:
        if probe_model_availability(model.id):
            healthy_models.append(model)
        else:
            logger.info("[dynamic_models] Skipping uncallable or expired model: %s", model.id)
        if len(healthy_models) >= top_n:
            break

    return healthy_models


def generate_models_toml(
    ranked_models: list[RankedModelInfo],
    *,
    provider_name: str = "commandcode",
    mode: str = "cli",
    strategy: str = "round_robin",
    timeout_seconds: float = 300.0,
    sticky: bool = False,
    dynamic_enabled: bool = True,
) -> str:
    """Generate models.toml content with the dynamically ranked rotating models."""
    lines = [
        "# ==============================================================================",
        "# @title: Cấu hình Danh mục Model Xoay Vòng Động (Dynamic Model Rotation)",
        "# @description: Tự động sắp xếp theo Giá (Ưu tiên Free) -> Context Window (Ưu tiên 1M+)",
        "# ==============================================================================",
        "",
        "[provider]",
        f'name = "{provider_name}"',
        f'mode = "{mode}"',
        'base_url = "https://api.commandcode.ai/provider/v1"',
        'api_key_env = "COMMAND_CODE_API_KEY"',
        f"timeout_seconds = {timeout_seconds:.1f}",
        "max_retries_per_model = 2",
        "cooldown_seconds = 300.0",
        "",
        "[strategy]",
        f'mode = "{strategy}"',
        f"sticky = {'true' if sticky else 'false'}",
        "",
        "[dynamic]",
        f"enabled = {'true' if dynamic_enabled else 'false'}",
        f"top_n = {len(ranked_models)}",
        'prefer_free = true',
        'prefer_context_1m = true',
        "",
        "# ==============================================================================",
        "# DANH MỤC MÔ HÌNH THEO THỨ TỰ XOAY VÒNG ĐỘNG (FALLBACK & ROTATION POOL)",
        "# ==============================================================================",
        "",
    ]

    for m in ranked_models:
        tier_label = "FREE" if m.is_free else f"${m.price_total:.6f}"
        ctx_label = f"{m.context_length // 1000}K" if m.context_length else "unknown"
        lines.append(f"# [{tier_label}] Context: {ctx_label} ({'1M+' if m.is_1m_plus else 'Standard'})")
        lines.append("[[models]]")
        lines.append(f'id = "{m.id}"')
        lines.append(f'name = "{m.name}"')
        lines.append(f'endpoint = "{m.endpoint}"')
        lines.append("temperature = 0.1")
        lines.append("max_tokens = 4096")
        lines.append("enabled = true")
        if m.reasoning_effort:
            lines.append(f'reasoning_effort = "{m.reasoning_effort}"')
        lines.append("")

    return "\n".join(lines)
