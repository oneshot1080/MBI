"""OpenAI Convention Client Abstraction Layer.

Provides an abstraction wrapper around OpenAI's AsyncOpenAI client,
adhering strictly to the standard OpenAI API convention (chat.completions.create),
dynamic environment configuration, and clean decoupling from proprietary binaries or vendors.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from openai import AsyncOpenAI

from mbi.adapters.analysis.gatekeeper import GatekeeperConfig
from mbi.application.stages import JsonObject
from mbi.domain.models import JsonValue
from mbi.errors import AnalysisError

logger = logging.getLogger(__name__)

_DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_TIMEOUT = 300.0
_DEFAULT_COOLDOWN = 300.0


@dataclass(frozen=True, slots=True)
class ModelConfig:
    """Configuration for an individual LLM model candidate."""

    id: str
    name: str
    endpoint: str = "chat/completions"
    temperature: float = 0.1
    max_tokens: int = 4096
    enabled: bool = True
    reasoning_effort: str | None = None
    base_url: str | None = None
    api_key_env: str | None = None
    prompt_profile: str = "standard"
    use_json_grammar: bool = True
    max_messages_per_request: int | None = None
    max_concurrency: int = 1
    stages: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OpenAIConfig:
    """General configuration for OpenAI-compatible API analyzer backends."""

    base_url: str
    api_key: str
    timeout_seconds: float
    max_retries_per_model: int
    cooldown_seconds: float
    strategy: str
    sticky: bool
    models: tuple[ModelConfig, ...]
    mode: str = "api"
    gatekeeper: GatekeeperConfig = GatekeeperConfig()



def _clean_base_url(url: str) -> str:
    """Normalize base URL by stripping trailing slashes and redundant endpoint suffixes."""
    cleaned = url.strip().rstrip("/")
    if cleaned.endswith("/chat/completions"):
        cleaned = cleaned[: -len("/chat/completions")].rstrip("/")
    return cleaned


def _read_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE entries from a .env file safely."""
    if not path.is_file():
        return {}
    res: dict[str, str] = {}
    try:
        content = path.read_text(encoding="utf-8")
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and v:
                    res[k] = v
    except Exception as exc:
        logger.debug("Failed reading env file %s: %s", path, exc)
    return res


def _load_env_map(repo_root: Path) -> dict[str, str]:
    """Load and merge key-value pairs from .env files across standard candidate paths."""
    candidate_dirs = [Path.cwd(), repo_root, repo_root.parent]
    env_map: dict[str, str] = {}
    for d in candidate_dirs:
        env_file = d / ".env"
        if env_file.is_file():
            data = _read_env_file(env_file)
            for k, v in data.items():
                if k not in env_map:
                    env_map[k] = v
    return env_map


def _resolve_api_key(api_key_env: str | None = None) -> str:
    """Resolve API key dynamically from environment, .env file, or secret files without hardcoding."""
    env_names = [api_key_env] if api_key_env else []
    env_names.extend([
        "OPENAI_API_KEY",
        "MISTRAL_API_KEY",
        "MBI_API_KEY",
        "OPENROUTER_API_KEY",
        "CMD_API_KEY",
        "API_KEY",
    ])
    for name in env_names:
        if name and os.environ.get(name):
            val = os.environ[name].strip()
            if val:
                return val

    repo_root = Path(__file__).resolve().parents[3]
    env_map = _load_env_map(repo_root)
    for name in env_names:
        if name and env_map.get(name):
            val = env_map[name].strip()
            if val:
                return val

    # Secrets fallback
    for p in (
        repo_root / "secrets" / "openai.key",
        repo_root / "data" / "secrets" / "openai.key",
        Path.home() / ".config" / "openai" / "api_key",
    ):
        if p.is_file():
            try:
                val = p.read_text(encoding="utf-8").strip()
                if val:
                    return val
            except OSError as exc:
                logger.debug("Failed reading secret key from %s: %s", p, exc)

    return ""


def _resolve_base_url(
    configured_base_url: str | None = None, api_key: str | None = None
) -> str:
    """Resolve OpenAI-compatible base URL dynamically from environment, .env, or api key heuristics."""
    for env_name in ("OPENAI_BASE_URL", "OPENAI_API_BASE", "OPENROUTER_BASE_URL"):
        if os.environ.get(env_name):
            val = os.environ[env_name].strip()
            if val:
                return _clean_base_url(val)

    if configured_base_url and configured_base_url.strip():
        clean = _clean_base_url(configured_base_url.strip())
        if clean != "https://api.openai.com/v1":
            return clean
        if api_key and api_key.startswith("sk-or-v1"):
            return "https://openrouter.ai/api/v1"
        if api_key and api_key.startswith("mstrl_"):
            return "https://api.mistral.ai/v1"
        return clean

    repo_root = Path(__file__).resolve().parents[3]
    env_map = _load_env_map(repo_root)
    for env_name in ("OPENAI_BASE_URL", "OPENAI_API_BASE", "OPENROUTER_BASE_URL"):
        if env_map.get(env_name):
            val = env_map[env_name].strip()
            if val:
                return _clean_base_url(val)

    if api_key and api_key.startswith("mstrl_"):
        return "https://api.mistral.ai/v1"

    if api_key and api_key.startswith("sk-or-v1"):
        return "https://openrouter.ai/api/v1"

    return _DEFAULT_OPENAI_BASE_URL


def _clean_json_text(text: str) -> JsonObject:  # noqa: C901
    """Extract and parse pure JSON from model response text cleanly."""
    cleaned = text.strip()

    # 1. Non-greedy markdown code fence extraction
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, flags=re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    elif cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE).strip()

    # 2. Direct JSON parse
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return cast(JsonObject, parsed)
    except json.JSONDecodeError:
        pass

    # 3. Locate first '{' and use JSONDecoder.raw_decode
    start_idx = cleaned.find("{")
    if start_idx != -1:
        try:
            decoder = json.JSONDecoder()
            parsed, _ = decoder.raw_decode(cleaned[start_idx:])
            if isinstance(parsed, dict):
                return cast(JsonObject, parsed)
        except json.JSONDecodeError:
            pass

    # 4. Fallback search for full enclosing braces
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return cast(JsonObject, parsed)
        except json.JSONDecodeError:
            pass

    # 5. Truncated JSON recovery (e.g. cut off at token limit or unclosed brackets)
    if start_idx != -1:
        tail = cleaned[start_idx:]
        last_brace = tail.rfind("}")
        while last_brace != -1:
            candidate = tail[: last_brace + 1].strip()
            for closing in ("]}", "}"):
                try:
                    parsed = json.loads(candidate + closing)
                    if isinstance(parsed, dict):
                        return cast(JsonObject, parsed)
                except json.JSONDecodeError:
                    pass
            last_brace = tail.rfind("}", 0, last_brace)

    raise AnalysisError(f"Failed to parse valid JSON from LLM response: {text[:200]}...", retryable=False)


def _resolve_models_file(
    repo_root: Path,
    explicit_path: Path | str | None,
    settings: Mapping[str, JsonValue] | None,
) -> Path | None:
    for raw in (explicit_path, settings.get("models_file") if settings else None):
        if isinstance(raw, (Path, str)) and str(raw).strip():
            candidate = Path(str(raw).strip())
            if candidate.is_file():
                return candidate
            rooted = repo_root / candidate
            if rooted.is_file():
                return rooted

    profile_id = str(settings.get("profile_id", "mti")) if settings else "mti"
    candidates = [
        repo_root / "config" / "profiles" / profile_id / "models.toml",
        repo_root / "config" / "models.toml",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def _is_loopback_url(url: str | None) -> bool:
    """Return True when the URL points to a local loopback LLM server (e.g. llama-server/Ollama)."""
    if not url:
        return False
    lowered = url.strip().lower()
    return any(
        host in lowered
        for host in ("//127.0.0.1", "//localhost", "//[::1]", "//0.0.0.0")
    )


def resolve_model_api_key(model: ModelConfig, default_api_key: str) -> str:
    """Resolve the API key for a specific model, allowing loopback servers without cloud credentials."""
    if model.api_key_env:
        env_val = _resolve_api_key(model.api_key_env)
        if env_val:
            return env_val
    if default_api_key:
        return default_api_key
    if _is_loopback_url(model.base_url):
        return "local"
    return "EMPTY"


def _parse_model_list(raw_models: Any) -> list[ModelConfig]:
    if not isinstance(raw_models, list):
        return []
    models_list: list[ModelConfig] = []
    for item in raw_models:
        if not isinstance(item, Mapping):
            continue
        m_id = str(item.get("id", "")).strip()
        m_name = str(item.get("name", m_id)).strip()
        if not m_id:
            continue
        endpoint = str(item.get("endpoint", "chat/completions")).strip()
        temp = float(item.get("temperature", 0.1))
        tokens = int(item.get("max_tokens", 4096))
        enabled = bool(item.get("enabled", True))
        effort = str(item["reasoning_effort"]).strip() if item.get("reasoning_effort") else None
        raw_model_url = str(item.get("base_url") or "").strip()
        model_base_url = _clean_base_url(raw_model_url) if raw_model_url else None
        api_key_env = str(item.get("api_key_env") or "").strip() or None
        prompt_profile = str(item.get("prompt_profile") or "standard").strip().lower()
        use_json_grammar = bool(item.get("use_json_grammar", True))
        raw_max_msgs = item.get("max_messages_per_request")
        max_msgs = int(raw_max_msgs) if isinstance(raw_max_msgs, int) and not isinstance(raw_max_msgs, bool) and raw_max_msgs > 0 else None
        raw_max_conc = item.get("max_concurrency")
        max_conc = int(raw_max_conc) if isinstance(raw_max_conc, int) and not isinstance(raw_max_conc, bool) and raw_max_conc > 0 else 1
        raw_stages = item.get("stages")
        stages = (
            tuple(str(s).strip().lower() for s in raw_stages if str(s).strip())
            if isinstance(raw_stages, list)
            else ()
        )
        models_list.append(
            ModelConfig(
                id=m_id,
                name=m_name,
                endpoint=endpoint,
                temperature=temp,
                max_tokens=tokens,
                enabled=enabled,
                reasoning_effort=effort,
                base_url=model_base_url,
                api_key_env=api_key_env,
                prompt_profile=prompt_profile,
                use_json_grammar=use_json_grammar,
                max_messages_per_request=max_msgs,
                max_concurrency=max_conc,
                stages=stages,
            )
        )
    return models_list


def _resolve_gatekeeper_path(repo_root: Path, raw_path: str) -> str:
    candidate = Path(raw_path.strip())
    return str(candidate if candidate.is_absolute() else (repo_root / candidate))


def _parse_gatekeeper_config(data: Mapping[str, Any], repo_root: Path) -> GatekeeperConfig:
    table = data.get("gatekeeper")
    if not isinstance(table, Mapping):
        return GatekeeperConfig()
    defaults = GatekeeperConfig()
    raw_th = table.get("threshold")
    threshold = float(raw_th) if isinstance(raw_th, (int, float)) and not isinstance(raw_th, bool) else None
    raw_threads = table.get("num_threads")
    num_threads = (
        int(raw_threads)
        if isinstance(raw_threads, int) and not isinstance(raw_threads, bool) and raw_threads > 0
        else defaults.num_threads
    )
    return GatekeeperConfig(
        enabled=bool(table.get("enabled", defaults.enabled)),
        onnx_model_path=_resolve_gatekeeper_path(
            repo_root, str(table.get("onnx_model_path") or defaults.onnx_model_path)
        ),
        tokenizer_path=_resolve_gatekeeper_path(
            repo_root, str(table.get("tokenizer_path") or defaults.tokenizer_path)
        ),
        classifier_path=_resolve_gatekeeper_path(
            repo_root, str(table.get("classifier_path") or defaults.classifier_path)
        ),
        threshold=threshold,
        use_hard_pass=bool(table.get("use_hard_pass", defaults.use_hard_pass)),
        num_threads=num_threads,
    )


def load_gatekeeper_config(models_file: Path, repo_root: Path) -> GatekeeperConfig:
    """Parse the [gatekeeper] table of a models.toml file with paths resolved from repo_root."""
    with open(models_file, "rb") as handle:
        data = tomllib.load(handle)
    return _parse_gatekeeper_config(data, repo_root)


def load_openai_config(
    models_path: Path | str | None = None,
    settings: Mapping[str, JsonValue] | None = None,
) -> OpenAIConfig:
    """Load OpenAI-compatible configuration dynamically from models.toml, settings, and .env."""
    repo_root = Path(__file__).resolve().parents[3]
    resolved_path = _resolve_models_file(repo_root, models_path, settings)

    data: dict[str, Any] = {}
    if resolved_path:
        try:
            with open(resolved_path, "rb") as f:
                data = tomllib.load(f)
        except Exception as error:
            logger.warning("Failed to parse models file %s: %s", resolved_path, error)

    provider_table = data.get("provider", {}) if isinstance(data.get("provider"), Mapping) else {}
    strategy_table = data.get("strategy", {}) if isinstance(data.get("strategy"), Mapping) else {}

    api_key_env = str(provider_table.get("api_key_env") or "OPENAI_API_KEY")
    api_key = _resolve_api_key(api_key_env)

    raw_base_url = str(provider_table.get("base_url") or "")
    base_url = _resolve_base_url(raw_base_url or None, api_key=api_key)

    timeout = float(provider_table.get("timeout_seconds") or _DEFAULT_TIMEOUT)
    max_retries = int(provider_table.get("max_retries_per_model") or 2)
    cooldown = float(provider_table.get("cooldown_seconds") or _DEFAULT_COOLDOWN)

    strategy_mode = str(strategy_table.get("mode") or "priority").lower()
    sticky = bool(strategy_table.get("sticky", True))
    mode = "api"

    # Allow direct settings to override models.toml if explicitly passed
    if settings:
        if "base_url" in settings and settings["base_url"]:
            base_url = _clean_base_url(str(settings["base_url"]))
        if "api_key" in settings and settings["api_key"]:
            api_key = str(settings["api_key"]).strip()
        if "timeout_seconds" in settings and settings["timeout_seconds"]:
            timeout = float(str(settings["timeout_seconds"]))
        if "cooldown_seconds" in settings and settings["cooldown_seconds"]:
            cooldown = float(str(settings["cooldown_seconds"]))

    models_list = _parse_model_list(data.get("models"))

    dynamic_table = data.get("dynamic", {}) if isinstance(data.get("dynamic"), Mapping) else {}
    if bool(dynamic_table.get("enabled", False)):
        try:
            from mbi.adapters.analysis.dynamic_models import query_dynamic_models

            top_n = int(dynamic_table.get("top_n", 10))
            ranked = query_dynamic_models(base_url=base_url, top_n=top_n)
            if ranked:
                dynamic_configs = [
                    ModelConfig(
                        id=r.id,
                        name=r.name,
                        endpoint=r.endpoint,
                        temperature=float(dynamic_table.get("temperature", 0.1)),
                        max_tokens=int(dynamic_table.get("max_tokens", 4096)),
                        enabled=True,
                        reasoning_effort=r.reasoning_effort,
                    )
                    for r in ranked
                ]
                models_list = dynamic_configs
        except Exception as dyn_err:
            logger.warning("Dynamic model resolution failed: %s", dyn_err)

    if not models_list:
        models_list = [
            ModelConfig(id="deepseek-v4.1-flash", name="DeepSeek V4.1 Flash"),
            ModelConfig(id="qwen/qwen-2.5-coder-32b", name="Qwen 2.5 Coder 32B"),
            ModelConfig(id="openai/gpt-4o-mini", name="GPT-4o Mini"),
            ModelConfig(id="claude-sonnet-4-6", name="Claude Sonnet"),
        ]

    return OpenAIConfig(
        base_url=base_url,
        api_key=api_key,
        timeout_seconds=timeout,
        max_retries_per_model=max_retries,
        cooldown_seconds=cooldown,
        strategy=strategy_mode,
        sticky=sticky,
        models=tuple(models_list),
        mode=mode,
        gatekeeper=_parse_gatekeeper_config(data, repo_root),
    )



def _as_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, int(value))


def _extract_cached_tokens(usage: Any) -> int:
    """Extract cached prompt tokens across OpenAI, DeepSeek, Mistral, OpenRouter, and Anthropic schemas."""
    if usage is None:
        return 0
    details = (
        usage.get("prompt_tokens_details")
        if isinstance(usage, Mapping)
        else getattr(usage, "prompt_tokens_details", None)
    )
    if details is not None:
        cached = (
            details.get("cached_tokens")
            if isinstance(details, Mapping)
            else getattr(details, "cached_tokens", None)
        )
        if _as_int(cached) > 0:
            return _as_int(cached)
    for field in ("prompt_cache_hit_tokens", "cache_read_input_tokens", "cached_tokens"):
        val = usage.get(field) if isinstance(usage, Mapping) else getattr(usage, field, None)
        if _as_int(val) > 0:
            return _as_int(val)
    return 0


class OpenAIClientWrapper:
    """Abstraction layer wrapping an AsyncOpenAI instance adhering to the OpenAI API convention."""

    def __init__(
        self,
        client: AsyncOpenAI | None = None,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = 2,
    ) -> None:
        self._custom_client = client
        self._client: AsyncOpenAI | None = client
        self._api_key = api_key
        self._base_url = base_url
        self._timeout = timeout
        self._max_retries = max_retries

    @property
    def raw_client(self) -> AsyncOpenAI:
        """Return the underlying AsyncOpenAI instance, initializing lazily if not provided."""
        if self._client is None:
            resolved_key = self._api_key or _resolve_api_key() or "EMPTY"
            resolved_url = (
                _clean_base_url(self._base_url)
                if self._base_url and self._base_url.strip()
                else _clean_base_url(_resolve_base_url(None, api_key=resolved_key))
            )
            default_headers = {
                "HTTP-Referer": "https://mti.local",
                "X-Title": "MTI Platform",
            }
            self._client = AsyncOpenAI(
                api_key=resolved_key,
                base_url=resolved_url,
                timeout=self._timeout,
                max_retries=self._max_retries,
                default_headers=default_headers,
            )
        return self._client

    async def close(self) -> None:
        """Close client resources cleanly if owned."""
        if self._client is not None and self._custom_client is None:
            await self._client.close()

    async def chat_completion(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        response_format: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
        **kwargs: Any,
    ) -> tuple[str, dict[str, int]]:
        """Call chat.completions.create according to the OpenAI API convention.

        Args:
            model: Target model identifier.
            messages: OpenAI conversation messages payload.
            temperature: Sampling temperature.
            max_tokens: Maximum completion tokens limit.
            response_format: Optional structured format (e.g. {"type": "json_object"}).
            reasoning_effort: Optional reasoning effort parameter.
            **kwargs: Extra parameters passed to chat.completions.create.

        Returns:
            A tuple of (content_text, usage_dict) where usage_dict holds token counts.
        """
        create_kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            **kwargs,
        }
        if reasoning_effort:
            create_kwargs["reasoning_effort"] = reasoning_effort

        client = self.raw_client
        # kwargs are assembled dynamically, so the typed overloads cannot apply.
        completions: Any = client.chat.completions

        async def _execute_create(kwargs_to_use: dict[str, Any]) -> Any:
            if response_format is not None:
                try:
                    return await completions.create(
                        **kwargs_to_use,
                        response_format=response_format,
                    )
                except Exception as exc:
                    exc_str = str(exc).lower()
                    if "response_format" in exc_str or "unsupported" in exc_str:
                        return await completions.create(**kwargs_to_use)
                    raise
            return await client.chat.completions.create(**kwargs_to_use)

        try:
            resp = await _execute_create(create_kwargs)
        except Exception as exc:
            exc_str = str(exc)
            afford_match = re.search(r"can only afford (\d+)", exc_str)
            if afford_match and "402" in exc_str:
                afford_tokens = int(afford_match.group(1))
                current_max = int(create_kwargs.get("max_tokens", 4096))
                if afford_tokens >= 200 and afford_tokens < current_max:
                    logger.info(
                        "OpenRouter credit limit reached; retrying %s with max_tokens=%d",
                        model,
                        afford_tokens,
                    )
                    retry_kwargs = dict(create_kwargs)
                    retry_kwargs["max_tokens"] = afford_tokens
                    resp = await _execute_create(retry_kwargs)
                else:
                    raise
            else:
                raise

        if not resp.choices:
            raise ValueError(f"Empty choices in OpenAI chat completion response for model {model}")

        message = resp.choices[0].message
        content = message.content or ""
        if not content and getattr(message, "reasoning", None):
            content = str(getattr(message, "reasoning"))
        usage_dict: dict[str, int] = {}
        if getattr(resp, "usage", None):
            usage_dict["prompt_tokens"] = _as_int(getattr(resp.usage, "prompt_tokens", 0))
            usage_dict["completion_tokens"] = _as_int(getattr(resp.usage, "completion_tokens", 0))
            usage_dict["total_tokens"] = _as_int(getattr(resp.usage, "total_tokens", 0))
            usage_dict["cached_tokens"] = _extract_cached_tokens(resp.usage)

        return content, usage_dict
