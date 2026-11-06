"""Command Code HTTP REST API transport and JSON mapping, isolated from analysis decisions."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import tomllib
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import aiohttp
from openai import AsyncOpenAI

from mbi.application.analysis_pipeline import (
    AnalysisPipeline,
    ExtractionCall,
    SynthesisCall,
)
from mbi.application.stages import JsonObject, MessageChunk, canonical_message_json
from mbi.configuration.models import ResilienceSettings
from mbi.domain.models import AnalysisPolicy, AnalysisResult, ChunkResult, JsonValue
from mbi.errors import AnalysisError, ConfigError

from .prompts import load_and_render_prompt

logger = logging.getLogger(__name__)

_DEFAULT_BASE_URL = "https://api.commandcode.ai/provider/v1"
_DEFAULT_TIMEOUT = 300.0
_DEFAULT_COOLDOWN = 300.0


@dataclass(frozen=True, slots=True)
class ModelConfig:
    id: str
    name: str
    endpoint: str = "chat/completions"
    temperature: float = 0.1
    max_tokens: int = 4096
    enabled: bool = True
    reasoning_effort: str | None = None


@dataclass(frozen=True, slots=True)
class CommandCodeConfig:
    base_url: str
    api_key: str
    timeout_seconds: float
    max_retries_per_model: int
    cooldown_seconds: float
    strategy: str
    sticky: bool
    models: tuple[ModelConfig, ...]
    mode: str = "api"


def _clean_base_url(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    if cleaned.endswith("/chat/completions"):
        cleaned = cleaned[: -len("/chat/completions")].rstrip("/")
    return cleaned


def _read_env_file(path: Path) -> dict[str, str]:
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


def _resolve_from_secret_files(repo_root: Path) -> str:
    for p in (Path.home() / ".commandcode" / "api_key", repo_root / "data" / "secrets" / "commandcode.key"):
        if p.is_file():
            try:
                val = p.read_text(encoding="utf-8").strip()
                if val:
                    return val
            except OSError:
                pass
    home_json = Path.home() / ".commandcode" / "api_key.json"
    if home_json.is_file():
        try:
            data = json.loads(home_json.read_text(encoding="utf-8"))
            if isinstance(data, Mapping) and data.get("api_key"):
                return str(data["api_key"]).strip()
        except Exception as exc:
            logger.debug("Failed reading home json %s: %s", home_json, exc)
    return ""


def _resolve_api_key(api_key_env: str | None = None) -> str:
    env_names = [api_key_env] if api_key_env else []
    env_names.extend([
        "OPENAI_API_KEY",
        "COMMAND_CODE_API_KEY",
        "COMMANDCODE_API_KEY",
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

    # Tra cứu token từ auth.json của opencode/openrouter
    auth_json = Path.home() / ".local" / "share" / "opencode" / "auth.json"
    if auth_json.is_file():
        try:
            auth_data = json.loads(auth_json.read_text(encoding="utf-8"))
            if isinstance(auth_data, Mapping):
                or_info = auth_data.get("openrouter")
                if isinstance(or_info, Mapping) and or_info.get("key"):
                    if not api_key_env or "OPENROUTER" in api_key_env.upper():
                        return str(or_info["key"]).strip()
        except Exception as exc:
            logger.debug("Failed parsing %s: %s", auth_json, exc)

    return _resolve_from_secret_files(repo_root)


def _resolve_base_url(configured_base_url: str | None = None) -> str:
    for name in ("OPENAI_BASE_URL", "OPENAI_API_BASE", "COMMAND_CODE_BASE_URL"):
        if os.environ.get(name):
            val = os.environ[name].strip()
            if val:
                return _clean_base_url(val)

    repo_root = Path(__file__).resolve().parents[3]
    env_map = _load_env_map(repo_root)
    for name in ("OPENAI_BASE_URL", "OPENAI_API_BASE", "COMMAND_CODE_BASE_URL"):
        if env_map.get(name):
            val = env_map[name].strip()
            if val:
                return _clean_base_url(val)

    if configured_base_url and configured_base_url.strip():
        return _clean_base_url(configured_base_url.strip())

    return "https://api.openai.com/v1"


def _resolve_models_file(
    repo_root: Path,
    models_path: Path | str | None,
    settings: Mapping[str, JsonValue] | None,
) -> Path | None:
    candidate_paths: list[Path] = []
    if models_path:
        p = Path(models_path)
        candidate_paths.append(p if p.is_absolute() else (repo_root / p))
    if settings:
        if "models_file" in settings and settings["models_file"]:
            p = Path(str(settings["models_file"]))
            candidate_paths.append(p if p.is_absolute() else (repo_root / p))
        if "profile_id" in settings and settings["profile_id"]:
            candidate_paths.append(
                repo_root / "config" / "profiles" / str(settings["profile_id"]) / "models.toml"
            )
    candidate_paths.append(repo_root / "config" / "models.toml")
    for cand in candidate_paths:
        if cand.is_file():
            return cand
    return None


def _parse_model_list(raw_models: Any) -> list[ModelConfig]:
    models_list: list[ModelConfig] = []
    if not isinstance(raw_models, list):
        return models_list
    for item in raw_models:
        if isinstance(item, Mapping) and item.get("id"):
            m_id = str(item["id"]).strip()
            name = str(item.get("name") or m_id)
            endpoint = str(item.get("endpoint") or "chat/completions").lstrip("/")
            temperature = float(item.get("temperature", 0.1))
            max_tokens = int(item.get("max_tokens", 4096))
            enabled = bool(item.get("enabled", True))
            effort = str(item["reasoning_effort"]) if item.get("reasoning_effort") else None
            models_list.append(
                ModelConfig(
                    id=m_id,
                    name=name,
                    endpoint=endpoint,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    enabled=enabled,
                    reasoning_effort=effort,
                )
            )
    return models_list


def load_commandcode_config(
    models_path: Path | str | None = None,
    settings: Mapping[str, JsonValue] | None = None,
) -> CommandCodeConfig:
    repo_root = Path(__file__).resolve().parents[3]
    resolved_path = _resolve_models_file(repo_root, models_path, settings)

    data: dict[str, Any] = {}
    if resolved_path:
        try:
            with open(resolved_path, "rb") as f:
                data = tomllib.load(f)
        except Exception as error:
            logger.warning("[commandcode] Failed to parse models file %s: %s", resolved_path, error)

    provider_table = data.get("provider", {}) if isinstance(data.get("provider"), Mapping) else {}
    strategy_table = data.get("strategy", {}) if isinstance(data.get("strategy"), Mapping) else {}

    raw_base_url = str(provider_table.get("base_url") or _DEFAULT_BASE_URL)
    base_url = _resolve_base_url(raw_base_url)
    api_key_env = str(provider_table.get("api_key_env") or "OPENAI_API_KEY")
    api_key = _resolve_api_key(api_key_env)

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
                logger.info(
                    "[commandcode] Dynamically resolved and ranked %d models (strategy=%s)",
                    len(models_list),
                    strategy_mode,
                )
        except Exception as dyn_err:
            logger.warning("[commandcode] Dynamic model resolution failed (falling back to static list): %s", dyn_err)

    if not models_list:
        models_list = [
            ModelConfig(id="deepseek-v4.1-flash", name="DeepSeek V4.1 Flash"),
            ModelConfig(id="qwen/qwen-2.5-coder-32b", name="Qwen 2.5 Coder 32B"),
            ModelConfig(id="openai/gpt-4o-mini", name="GPT-4o Mini"),
            ModelConfig(id="claude-sonnet-4-6", name="Claude Sonnet"),
        ]

    return CommandCodeConfig(
        base_url=base_url,
        api_key=api_key,
        timeout_seconds=timeout,
        max_retries_per_model=max_retries,
        cooldown_seconds=cooldown,
        strategy=strategy_mode,
        sticky=sticky,
        models=tuple(models_list),
        mode=mode,
    )


def _clean_json_text(text: str) -> JsonObject:
    cleaned = text.strip()

    # 1. Bóc tách code fence markdown dạng non-greedy nếu có
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, flags=re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    # 2. Thử parse trực tiếp chuỗi đã làm sạch
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return cast(JsonObject, parsed)
    except json.JSONDecodeError:
        pass

    # 3. Định vị vị trí dấu '{' đầu tiên và dùng JSONDecoder.raw_decode để tránh greedy regex
    start_idx = cleaned.find("{")
    if start_idx != -1:
        try:
            decoder = json.JSONDecoder()
            parsed, _ = decoder.raw_decode(cleaned[start_idx:])
            if isinstance(parsed, dict):
                return cast(JsonObject, parsed)
        except json.JSONDecodeError:
            pass

    # 4. Fallback: tìm khối JSON bao quanh bằng regex
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return cast(JsonObject, parsed)
        except json.JSONDecodeError as err:
            raise AnalysisError(f"Command Code output is not valid JSON: {err}; raw: {text[:200]}") from err

    raise AnalysisError(f"Command Code output must be a JSON object, got: {text[:200]}")


def _plain_json(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _plain_json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain_json(item) for item in value]
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def _account_map(
    account: JsonObject, expected_ids: set[int], disposition_key: str, allowed: tuple[str, ...]
) -> JsonObject:
    properties: dict[str, object] = {}
    for message_id in sorted(expected_ids):
        value = deepcopy(dict(account))
        item_properties = cast(dict[str, object], value["properties"])
        item_properties["message_id"] = {"type": "integer", "const": message_id}
        item_properties[disposition_key] = {"type": "string", "enum": list(allowed)}
        if "identity_by_rule" in item_properties:
            item_properties["identity_by_rule"] = {
                "type": "array",
                "description": "Danh sách các trường định danh theo từng quy tắc",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["rule_id", "key", "value"],
                    "properties": {
                        "rule_id": {"type": "string"},
                        "key": {"type": "string"},
                        "value": {"type": "string"},
                    },
                },
            }
        value["required"] = sorted(set(value.get("required", [])).union(item_properties.keys()))
        properties[str(message_id)] = value
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [str(item) for item in sorted(expected_ids)],
        "properties": properties,
    }


def _integer(value: JsonObject, key: str) -> int:
    candidate = value.get(key)
    if isinstance(candidate, bool) or not isinstance(candidate, int):
        raise AnalysisError(f"invalid analyzer result: {key} must be an integer", retryable=False)
    return candidate


class CommandCodeAnalysisBackend:
    """Invokes Command Code Provider REST API directly without binary CLI dependencies."""

    def __init__(
        self,
        config: CommandCodeConfig | None = None,
        *,
        models_path: Path | str | None = None,
        session: aiohttp.ClientSession | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._config = config or load_commandcode_config(models_path=models_path)
        self._custom_session = session
        self._session = session
        self._owns_session = False
        self._custom_client = client
        self._client: AsyncOpenAI | None = client
        self._schemas = Path(__file__).parents[2] / "schemas"
        self._prompts = Path(__file__).parents[2] / "prompts"
        self._active_model_index = 0
        self._cooldowns: dict[str, float] = {}

        self._telemetry: dict[str, int] = {
            "commandcode_invocations": 0,
            "commandcode_successes": 0,
            "commandcode_failovers": 0,
            "commandcode_errors": 0,
            "prompt_bytes": 0,
            "bytes_out": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
        }

        # Context Budget & Session Lifecycle (Rotation & Compaction)
        self._session_tokens: int = 0
        self._session_events: int = 0
        self._session_started_at: float = time.monotonic()
        self._session_max_tokens: int = 64000
        self._session_max_age_hours: float = 4.0
        self._session_max_events: int = 100
        self._active_context_digest: str | None = None

    @property
    def config(self) -> CommandCodeConfig:
        return self._config

    @property
    def active_model(self) -> ModelConfig:
        enabled_models = [m for m in self._config.models if m.enabled]
        if not enabled_models:
            raise ConfigError("No enabled models configured for Command Code analyzer")
        return enabled_models[self._active_model_index % len(enabled_models)]

    def telemetry(self) -> dict[str, int]:
        return dict(self._telemetry)

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout_setting = aiohttp.ClientTimeout(total=self._config.timeout_seconds)
            self._session = aiohttp.ClientSession(timeout=timeout_setting)
            self._owns_session = True
        return self._session

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            api_key = self._config.api_key or "EMPTY"
            base_url = _clean_base_url(self._config.base_url)
            self._client = AsyncOpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=self._config.timeout_seconds,
                max_retries=self._config.max_retries_per_model,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._custom_client is None:
            await self._client.close()
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()

    async def extract(self, call: ExtractionCall, artifacts: Path) -> JsonObject:
        payload = await self._run_with_fallback(
            "extract",
            {
                "messages": [
                    json.loads(canonical_message_json(message)) for message in call.chunk.messages
                ],
            },
            call.policy.projection(),
            artifacts,
            {message.id for message in call.chunk.messages},
        )
        return self._normalize_extraction(payload)

    async def synthesize(self, call: SynthesisCall, artifacts: Path) -> JsonObject:
        payload = await self._run_with_fallback(
            "synthesize",
            {
                "chunk_results": [json.loads(chunk.content) for chunk in call.chunks],
                "expected_message_ids": list(call.expected_message_ids),
                "source_links": {str(k): v for k, v in call.source_links.items()},
            },
            call.policy.projection(),
            artifacts,
            set(call.expected_message_ids),
        )
        return self._normalize_synthesis(payload)

    async def _run_with_fallback(
        self,
        stage: str,
        payload: Mapping[str, object],
        policy: Mapping[str, object],
        artifacts: Path,
        expected_ids: set[int],
    ) -> JsonObject:
        enabled_models = [m for m in self._config.models if m.enabled]
        if not enabled_models:
            raise ConfigError("No enabled models found in models configuration")

        artifacts = artifacts.resolve()
        artifacts.mkdir(parents=True, exist_ok=True)
        input_path = artifacts / "input.json"
        rules_path = artifacts / "rules.json"
        schema_path = artifacts / "output.schema.json"
        result_path = artifacts / "result.json"

        self._write_json(input_path, payload)
        self._write_json(rules_path, policy)
        schema_dict = self._generic_schema(stage, policy.get("schema_directory"))
        self._write_json(schema_path, schema_dict)

        prompt = load_and_render_prompt(stage, self._prompts, policy, compact_rules=True)
        system_instruction = (
            "You are an expert cybersecurity threat intelligence analyst for financial institutions.\n"
            "Analyze input messages against provided policy rules strictly.\n"
            "You MUST output valid, pure JSON adhering to the specified output schema.\n"
            "Do NOT include markdown formatting (like ```json), explanations, or preamble."
        )

        # ----------------------------------------------------------------------
        # DETERMINISTIC STATIC PREFIX (Server-side KV Cache Friendly)
        # ----------------------------------------------------------------------
        static_blocks = [
            f"[INSTRUCTIONS & RULES]\n{prompt}",
            f"[OUTPUT SCHEMA]\n{json.dumps(schema_dict, ensure_ascii=False, sort_keys=True)}",
        ]
        if self._active_context_digest:
            static_blocks.append(f"[PREVIOUS ACTIVE CONTEXT SNAPSHOT]\n{self._active_context_digest}")
        static_prefix = "\n\n".join(static_blocks)

        # ----------------------------------------------------------------------
        # DYNAMIC TAIL (Chunk-specific data placed strictly at the end)
        # ----------------------------------------------------------------------
        dynamic_tail = (
            f"[TARGET MESSAGES & INPUT DATA]\n"
            f"Target Message IDs to evaluate: {sorted(expected_ids)}\n\n"
            f"{json.dumps(_plain_json(payload), ensure_ascii=False, sort_keys=True)}"
        )

        user_content = f"{static_prefix}\n\n{dynamic_tail}"

        num_models = len(enabled_models)
        start_idx = self._active_model_index % num_models
        now = time.monotonic()
        errors: list[tuple[str, str]] = []

        active_candidates: list[int] = []
        for i in range(num_models):
            idx = (start_idx + i) % num_models
            m_id = enabled_models[idx].id
            cooldown_expiry = self._cooldowns.get(m_id, 0.0)
            if cooldown_expiry <= now:
                active_candidates.append(idx)

        if not active_candidates:
            logger.info("[commandcode] All models are in cooldown. Resetting cooldown timers.")
            self._cooldowns.clear()
            active_candidates = [(start_idx + i) % num_models for i in range(num_models)]

        for model_idx in active_candidates:
            model = enabled_models[model_idx]
            self._telemetry["commandcode_invocations"] += 1

            success, result_or_err = await self._invoke_model(
                model=model,
                system_instruction=system_instruction,
                user_content=user_content,
            )

            if success:
                self._telemetry["commandcode_successes"] += 1
                if self._config.strategy == "round_robin":
                    self._active_model_index = (model_idx + 1) % num_models
                elif self._config.sticky and model_idx != self._active_model_index:
                    logger.info(
                        "[commandcode] Promoting healthy model '%s' to active model (previously '%s')",
                        model.id,
                        enabled_models[self._active_model_index].id,
                    )
                    self._active_model_index = model_idx

                self._write_json(result_path, result_or_err)
                return cast(JsonObject, result_or_err)

            error_msg = str(result_or_err)
            errors.append((model.id, error_msg))
            self._telemetry["commandcode_failovers"] += 1

            is_quota_exhausted = any(
                ind in error_msg.lower()
                for ind in ("429", "too many requests", "usage limit", "quota", "rate limit")
            )
            if is_quota_exhausted:
                logger.warning(
                    "[commandcode] Model '%s' hit rate limit / quota exhaustion. Entering cooldown for %ss.",
                    model.id,
                    self._config.cooldown_seconds,
                )
                self._cooldowns[model.id] = time.monotonic() + self._config.cooldown_seconds
            else:
                logger.warning(
                    "[commandcode] Model '%s' failed in stage '%s': %s. Failing over...",
                    model.id,
                    stage,
                    error_msg,
                )

        self._telemetry["commandcode_errors"] += 1
        summary = "; ".join(f"[{m}: {err}]" for m, err in errors)
        raise AnalysisError(f"All available Command Code models failed in stage '{stage}': {summary}")

    async def _invoke_model(
        self,
        model: ModelConfig,
        system_instruction: str,
        user_content: str,
    ) -> tuple[bool, JsonObject | str]:
        if self._custom_session is not None:
            return await self._invoke_via_session(model, system_instruction, user_content)

        client = self._get_client()
        messages = [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_content},
        ]
        create_kwargs: dict[str, Any] = {
            "model": model.id,
            "messages": messages,
            "temperature": model.temperature,
            "max_tokens": model.max_tokens,
        }
        if model.reasoning_effort:
            create_kwargs["reasoning_effort"] = model.reasoning_effort

        self._telemetry["prompt_bytes"] += len(user_content.encode("utf-8"))
        retries = max(1, self._config.max_retries_per_model)
        last_error = ""

        for attempt in range(retries):
            try:
                try:
                    resp = await client.chat.completions.create(
                        **create_kwargs,
                        response_format={"type": "json_object"},
                    )
                except Exception as exc:
                    exc_str = str(exc).lower()
                    if "response_format" in exc_str or "unsupported" in exc_str:
                        resp = await client.chat.completions.create(**create_kwargs)
                    else:
                        raise

                if not resp.choices:
                    last_error = f"Empty choices in OpenAI response from {model.id}"
                    continue

                content = resp.choices[0].message.content or ""
                if not content:
                    last_error = f"Empty content in OpenAI response from {model.id}"
                    continue

                self._telemetry["bytes_out"] += len(content.encode("utf-8"))
                if getattr(resp, "usage", None):
                    self._telemetry["prompt_tokens"] = self._telemetry.get("prompt_tokens", 0) + (
                        resp.usage.prompt_tokens or 0
                    )
                    self._telemetry["completion_tokens"] = self._telemetry.get("completion_tokens", 0) + (
                        resp.usage.completion_tokens or 0
                    )

                extracted = _clean_json_text(content)
                self._track_session_metrics(len(user_content.encode("utf-8")), len(content.encode("utf-8")))
                return True, extracted
            except Exception as exc:
                last_error = f"OpenAI error on {model.id}: {exc}"
                logger.warning(
                    "[commandcode] OpenAI invocation error (model=%s, attempt=%s/%s): %s",
                    model.id,
                    attempt + 1,
                    retries,
                    exc,
                )
                if any(ind in str(exc).lower() for ind in ("429", "rate limit", "too many requests", "quota")):
                    break

        return False, last_error

    async def _invoke_via_session(
        self,
        model: ModelConfig,
        system_instruction: str,
        user_content: str,
    ) -> tuple[bool, JsonObject | str]:
        session = await self._get_session()
        url = f"{self._config.base_url}/{model.endpoint}"

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "CommandCode-Client/1.0",
            "HTTP-Referer": "https://mti-local.internal",
            "X-Title": "MTI Local Analyzer",
        }
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"

        request_body: dict[str, Any] = {
            "model": model.id,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_content},
            ],
            "temperature": model.temperature,
            "max_tokens": model.max_tokens,
            "response_format": {"type": "json_object"},
        }
        if model.reasoning_effort:
            request_body["reasoning_effort"] = model.reasoning_effort

        retries = self._config.max_retries_per_model
        last_error = ""

        for attempt in range(retries):
            try:
                self._telemetry["prompt_bytes"] += len(user_content.encode("utf-8"))
                async with session.post(url, json=request_body, headers=headers) as resp:
                    resp_text = await resp.text()
                    self._telemetry["bytes_out"] += len(resp_text.encode("utf-8"))

                    if resp.status == 200:
                        try:
                            parsed_resp = json.loads(resp_text)
                            choices = parsed_resp.get("choices", [])
                            if not choices:
                                return False, f"Empty choices in response from {model.id}"
                            content = choices[0].get("message", {}).get("content", "")
                            if not content:
                                return False, f"Empty content in message from {model.id}"
                            extracted = _clean_json_text(content)
                            self._track_session_metrics(len(user_content.encode("utf-8")), len(resp_text.encode("utf-8")))
                            return True, extracted
                        except Exception as parse_err:
                            last_error = f"JSON parse error from {model.id}: {parse_err}"
                    elif resp.status == 429:
                        return False, f"429 Too Many Requests: {resp_text[:300]}"
                    else:
                        last_error = f"HTTP {resp.status}: {resp_text[:300]}"
            except asyncio.TimeoutError:
                last_error = f"Request timed out after {self._config.timeout_seconds}s"
            except aiohttp.ClientError as net_err:
                last_error = f"Network connection error: {net_err}"
            except Exception as unk_err:
                last_error = f"Unexpected error: {unk_err}"

            if attempt + 1 < retries:
                await asyncio.sleep(min(1.5 * (attempt + 1), 5.0))

        return False, last_error

    def _generic_schema(self, stage: str, schema_directory: object = None) -> JsonObject:
        schema_name = {"extract": "extraction", "synthesize": "synthesis"}[stage]
        schema_root = self._schemas
        if schema_directory:
            candidate = Path(str(schema_directory))
            if not candidate.is_absolute():
                candidate = Path(__file__).resolve().parents[3] / candidate
            if candidate.is_dir():
                schema_root = candidate
        value = json.loads((schema_root / f"{schema_name}.schema.json").read_text(encoding="utf-8"))
        schema = cast(JsonObject, value)
        properties = cast(dict[str, object], schema["properties"])
        required = cast(list[str], schema["required"])

        if stage == "extract":
            return schema

        properties.pop("processed_message_ids", None)
        properties.pop("excluded_message_ids", None)
        if "processed_message_ids" in required:
            required.remove("processed_message_ids")
        if "excluded_message_ids" in required:
            required.remove("excluded_message_ids")

        properties["message_accounts"] = {
            "type": "array",
            "description": "Danh sách quyết định phân loại cho từng message_id",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["message_id", "disposition"],
                "properties": {
                    "message_id": {"type": "integer"},
                    "disposition": {"type": "string", "enum": ["processed", "excluded"]},
                },
            },
        }
        if "message_accounts" not in required:
            required.append("message_accounts")
        return schema

    def _schema(
        self,
        stage: str,
        expected_ids: set[int] | None = None,
        schema_directory: object = None,
    ) -> JsonObject:
        return self._generic_schema(stage, schema_directory)

    def _track_session_metrics(self, prompt_bytes: int, response_bytes: int) -> None:
        approx_tokens = (prompt_bytes + response_bytes) // 4
        self._session_tokens += approx_tokens
        self._session_events += 1
        now = time.monotonic()
        elapsed_hours = (now - self._session_started_at) / 3600.0

        if (
            self._session_tokens >= self._session_max_tokens
            or elapsed_hours >= self._session_max_age_hours
            or self._session_events >= self._session_max_events
        ):
            logger.info(
                "[commandcode] Context budget reached (%d tokens, %d events, %.2fh). Rotating session context...",
                self._session_tokens,
                self._session_events,
                elapsed_hours,
            )
            self._rotate_session()

    def _rotate_session(self) -> None:
        self._session_tokens = 0
        self._session_events = 0
        self._session_started_at = time.monotonic()
        logger.info("[commandcode] Context session rotated successfully. Clean slate initialized.")

    async def warm(self, policy: object | None = None) -> bool:
        """Pre-flight warmup ping to populate server-side KV Cache for the profile's static prefix."""
        enabled_models = [m for m in self._config.models if m.enabled]
        if not enabled_models:
            return False
        model = enabled_models[self._active_model_index % len(enabled_models)]
        if policy is not None and hasattr(policy, "projection"):
            policy_dict = dict(policy.projection())
        elif isinstance(policy, Mapping):
            policy_dict = dict(policy)
        else:
            policy_dict = {}
        prompt = load_and_render_prompt("extract", self._prompts, policy_dict, compact_rules=True)
        schema_dict = self._generic_schema("extract", policy_dict.get("schema_directory"))
        static_prefix = (
            f"[INSTRUCTIONS & RULES]\n{prompt}\n\n"
            f"[OUTPUT SCHEMA]\n{json.dumps(schema_dict, ensure_ascii=False, sort_keys=True)}"
        )
        ping_content = (
            f"{static_prefix}\n\n"
            "[TARGET MESSAGES & INPUT DATA]\n"
            "Preflight warming ping; return empty accounts: {\"accounts\": []}"
        )
        logger.info("[commandcode] Sending pre-flight warming ping to model '%s'...", model.id)
        success, _ = await self._invoke_model(
            model,
            "You are an expert cybersecurity threat intelligence analyst for financial institutions.",
            ping_content,
        )
        if success:
            logger.info("[commandcode] Pre-flight warming ping completed. KV Cache is warm.")
        return success

    @staticmethod
    def _normalize_extraction(payload: JsonObject) -> JsonObject:
        raw_accounts = payload.get("accounts")
        if isinstance(raw_accounts, Mapping):
            account_items = list(raw_accounts.values())
        elif isinstance(raw_accounts, list):
            account_items = raw_accounts
        else:
            return payload

        normalized = dict(payload)
        normalized_accounts = []
        for account in account_items:
            if isinstance(account, Mapping):
                acc = dict(account)
                disp = acc.get("disposition")
                rules = acc.get("matched_rule_ids")
                if disp == "matched" and not rules:
                    acc["disposition"] = "excluded"
                    acc["matched_rule_ids"] = []
                elif disp in ("excluded", "duplicate") and rules:
                    acc["matched_rule_ids"] = []
                if "identity_by_rule" in acc:
                    raw_ibr = acc["identity_by_rule"]
                    if isinstance(raw_ibr, list):
                        ibr_dict: dict[str, dict[str, str]] = {}
                        for item in raw_ibr:
                            if isinstance(item, Mapping):
                                r_id = item.get("rule_id")
                                k = item.get("key") or item.get("field")
                                v = item.get("value")
                                if r_id and k and v:
                                    ibr_dict.setdefault(str(r_id), {})[str(k)] = str(v)
                        acc["identity_by_rule"] = ibr_dict
                    elif not isinstance(raw_ibr, Mapping):
                        acc["identity_by_rule"] = {}
                normalized_accounts.append(acc)
            else:
                normalized_accounts.append(account)
        normalized["accounts"] = normalized_accounts
        return normalized

    @staticmethod
    def _normalize_synthesis(payload: JsonObject) -> JsonObject:
        accounts = payload.get("message_accounts")
        values: list[JsonObject] = []
        if isinstance(accounts, Mapping):
            values = [cast(JsonObject, v) for v in accounts.values() if isinstance(v, Mapping)]
        elif isinstance(accounts, list):
            values = [cast(JsonObject, item) for item in accounts if isinstance(item, Mapping)]
        else:
            return payload

        normalized = dict(payload)
        normalized.pop("message_accounts", None)
        normalized["processed_message_ids"] = [
            _integer(value, "message_id")
            for value in values
            if value.get("disposition") == "processed"
        ]
        normalized["excluded_message_ids"] = [
            _integer(value, "message_id")
            for value in values
            if value.get("disposition") == "excluded"
        ]
        return normalized

    def _write_json(self, path: Path, value: Mapping[str, object]) -> None:
        path.write_text(
            json.dumps(
                _plain_json(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ),
            encoding="utf-8",
        )


class CommandCodeAnalysisAdapter:
    """Composition-facing analyzer assembled from CommandCodeAnalysisBackend and AnalysisPipeline."""

    def __init__(
        self,
        settings: Mapping[str, JsonValue] | None = None,
        resilience: ResilienceSettings | None = None,
        _work_directory: Path | None = None,
        *,
        session: aiohttp.ClientSession | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        config = load_commandcode_config(settings=settings)
        self._backend = CommandCodeAnalysisBackend(config, session=session, client=client)
        self._pipeline = AnalysisPipeline(self._backend)

    @property
    def backend(self) -> CommandCodeAnalysisBackend:
        return self._backend

    def telemetry(self) -> dict[str, int]:
        return self._backend.telemetry()

    async def warm(self, policy: AnalysisPolicy | Mapping[str, object] | None = None) -> bool:
        policy_dict = policy.projection() if hasattr(policy, "projection") else dict(policy or {})
        return await self._backend.warm(policy_dict)

    async def extract(
        self, chunk: MessageChunk, policy: AnalysisPolicy, run_dir: Path
    ) -> ChunkResult:
        return await self._pipeline.extract(chunk, policy, run_dir)

    async def synthesize(
        self,
        chunks: tuple[ChunkResult, ...],
        policy: AnalysisPolicy,
        expected_message_ids: frozenset[int],
        run_dir: Path,
        *,
        source_links: Mapping[int, str | None],
    ) -> AnalysisResult:
        return await self._pipeline.synthesize(
            chunks, policy, expected_message_ids, run_dir, source_links=source_links
        )


# Unified API Analyzer aliases
ApiAnalysisBackend = CommandCodeAnalysisBackend
ApiAnalysisAdapter = CommandCodeAnalysisAdapter
ApiConfig = CommandCodeConfig
load_api_config = load_commandcode_config


class CodexAnalysisAdapter(CommandCodeAnalysisAdapter):
    """Legacy Codex alias adapter backed by API analyzer."""
    pass


class AgyAnalysisAdapter(CommandCodeAnalysisAdapter):
    """Legacy Agy alias adapter backed by API analyzer."""
    pass


class OpencodeAnalysisAdapter(CommandCodeAnalysisAdapter):
    """Legacy Opencode alias adapter backed by API analyzer."""
    pass


__all__ = [
    "AgyAnalysisAdapter",
    "ApiAnalysisAdapter",
    "ApiAnalysisBackend",
    "ApiConfig",
    "CodexAnalysisAdapter",
    "CommandCodeAnalysisAdapter",
    "CommandCodeAnalysisBackend",
    "CommandCodeConfig",
    "ModelConfig",
    "OpencodeAnalysisAdapter",
    "load_api_config",
    "load_commandcode_config",
]
