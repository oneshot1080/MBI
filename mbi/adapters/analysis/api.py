"""API Analyzer Backend and Adapter for LLM invocation following the OpenAI Convention.

Provides direct HTTP REST API transport wrapped with OpenAIClientWrapper,
completely free of local binary CLI dependencies and proprietary vendor coupling.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import aiohttp
from openai import AsyncOpenAI

from mbi.adapters.analysis.openai_client import (
    ModelConfig,
    OpenAIClientWrapper,
    OpenAIConfig,
    _clean_json_text,
    _extract_cached_tokens,
    load_openai_config,
    resolve_model_api_key,
)
from mbi.application.analysis_pipeline import (
    AnalysisPipeline,
    ExtractionCall,
    SynthesisCall,
)
from mbi.application.stages import (
    GATEKEEPER_EVIDENCE_MARKER,
    JsonObject,
    MessageChunk,
    canonical_message_json,
)
from mbi.configuration.models import ResilienceSettings
from mbi.domain.models import AnalysisPolicy, AnalysisResult, ChunkResult, JsonValue
from mbi.errors import AnalysisError, ConfigError

from .gatekeeper import GatekeeperDecision, Stage1Gatekeeper
from .prompts import load_and_render_local_ft_prompt, load_and_render_prompt
from .sparse_codec import SPARSE_PROMPT_PROFILE, expand_sparse_extraction

logger = logging.getLogger(__name__)

ApiConfig = OpenAIConfig
load_api_config = load_openai_config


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
        raw_required = value.get("required")
        required = [str(item) for item in raw_required] if isinstance(raw_required, (list, tuple)) else []
        value["required"] = sorted(set(required).union(item_properties.keys()))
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


class ApiAnalysisBackend:
    """Invokes OpenAI-compatible LLM APIs directly via OpenAIClientWrapper."""

    def __init__(
        self,
        config: ApiConfig | None = None,
        *,
        models_path: Path | str | None = None,
        session: aiohttp.ClientSession | None = None,
        client: AsyncOpenAI | None = None,
        client_wrapper: OpenAIClientWrapper | None = None,
        gatekeeper: Stage1Gatekeeper | None = None,
    ) -> None:
        self._config = config or load_api_config(models_path=models_path)
        self._gatekeeper = gatekeeper or (
            Stage1Gatekeeper(self._config.gatekeeper) if self._config.gatekeeper.enabled else None
        )
        self._custom_session = session
        self._session = session
        self._owns_session = False
        self._custom_client = client

        if client_wrapper is not None:
            self._client_wrapper = client_wrapper
        else:
            self._client_wrapper = OpenAIClientWrapper(
                client=client,
                api_key=self._config.api_key,
                base_url=self._config.base_url,
                timeout=self._config.timeout_seconds,
                max_retries=self._config.max_retries_per_model,
            )

        self._schemas = Path(__file__).parents[2] / "schemas"
        self._prompts = Path(__file__).parents[2] / "prompts"
        self._active_model_index = 0
        self._cooldowns: dict[str, float] = {}
        self._model_clients: dict[str, OpenAIClientWrapper] = {}

        self._telemetry: dict[str, int] = {
            "api_invocations": 0,
            "api_successes": 0,
            "api_failovers": 0,
            "api_errors": 0,
            "prompt_bytes": 0,
            "bytes_out": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "gatekeeper_evaluated": 0,
            "gatekeeper_filtered": 0,
            "gatekeeper_hard_passed": 0,
        }

        self._active_context_digest: str | None = None

    @property
    def config(self) -> ApiConfig:
        return self._config

    @property
    def client_wrapper(self) -> OpenAIClientWrapper:
        """Return the underlying OpenAIClientWrapper instance."""
        return self._client_wrapper

    @property
    def active_model(self) -> ModelConfig:
        enabled_models = [m for m in self._config.models if m.enabled]
        if not enabled_models:
            raise ConfigError("No enabled models configured for API analyzer")
        return enabled_models[self._active_model_index % len(enabled_models)]

    def telemetry(self) -> dict[str, int]:
        return dict(self._telemetry)

    def set_active_context_digest(self, digest: str | None) -> None:
        self._active_context_digest = digest.strip() if isinstance(digest, str) and digest.strip() else None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout_setting = aiohttp.ClientTimeout(total=self._config.timeout_seconds)
            self._session = aiohttp.ClientSession(timeout=timeout_setting)
            self._owns_session = True
        return self._session

    def _get_client(self) -> AsyncOpenAI:
        return self._client_wrapper.raw_client

    async def close(self) -> None:
        await self._client_wrapper.close()
        for wrapper in self._model_clients.values():
            await wrapper.close()
        self._model_clients.clear()
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()

    def _wrapper_for_model(self, model: ModelConfig) -> OpenAIClientWrapper:
        if (
            self._custom_client is not None
            or not model.base_url
            or model.base_url == self._config.base_url
        ):
            return self._client_wrapper
        cache_key = f"{model.base_url}|{model.api_key_env or ''}"
        wrapper = self._model_clients.get(cache_key)
        if wrapper is None:
            wrapper = OpenAIClientWrapper(
                api_key=resolve_model_api_key(model, self._config.api_key),
                base_url=model.base_url,
                timeout=self._config.timeout_seconds,
                max_retries=self._config.max_retries_per_model,
            )
            self._model_clients[cache_key] = wrapper
        return wrapper

    async def warm(self, policy: AnalysisPolicy | Mapping[str, object] | None = None) -> bool:
        """Preload the Stage-1 gatekeeper so the first real chunk does not pay for it."""
        if self._gatekeeper is None or not self._gatekeeper.config.enabled:
            return True
        return await asyncio.to_thread(self._gatekeeper.ensure_loaded)

    async def complete_json(
        self,
        system_instruction: str,
        user_content: str,
    ) -> JsonObject | None:
        """Invoke the active API model with failover for a lightweight JSON completion."""
        enabled_models = [m for m in self._config.models if m.enabled]
        if not enabled_models:
            return None
        num_models = len(enabled_models)
        start_idx = self._active_model_index % num_models
        now = time.monotonic()
        candidates = [
            (start_idx + i) % num_models
            for i in range(num_models)
            if self._cooldowns.get(enabled_models[(start_idx + i) % num_models].id, 0.0) <= now
        ] or [(start_idx + i) % num_models for i in range(num_models)]

        for model_idx in candidates:
            model = enabled_models[model_idx]
            self._telemetry["api_invocations"] += 1
            success, result_or_err = await self._invoke_model(
                model=model,
                system_instruction=system_instruction,
                user_content=user_content,
            )
            if success and isinstance(result_or_err, Mapping):
                self._telemetry["api_successes"] += 1
                return dict(result_or_err)
            self._telemetry["api_failovers"] += 1
            err_lower = str(result_or_err).lower()
            if any(ind in err_lower for ind in ("429", "too many requests", "usage limit", "quota", "rate limit")):
                self._cooldowns[model.id] = time.monotonic() + self._config.cooldown_seconds
        return None

    def _filtered_account(self, message_id: int, decision: GatekeeperDecision) -> dict[str, Any]:
        assert self._gatekeeper is not None
        prob_str = f"{decision.probability:.4f}" if decision.probability is not None else "n/a"
        th_str = f"{self._gatekeeper.effective_threshold:.4f}"
        obs = self._default_observation()
        obs["source_role"] = "unknown"
        if decision.probability is not None:
            # No facts were extracted, so confidence can only mirror the gatekeeper:
            # a low incident probability must not turn into a high confidence.
            obs["confidence"] = round(max(0.0, min(1.0, float(decision.probability))), 6)
        return {
            "message_id": message_id,
            "disposition": "excluded",
            "matched_rule_ids": [],
            "evidence": [f"{GATEKEEPER_EVIDENCE_MARKER} (p={prob_str} < {th_str})"],
            "observation": obs,
        }

    async def extract(self, call: ExtractionCall, artifacts: Path) -> JsonObject:
        expected_ids = {message.id for message in call.chunk.messages}
        policy_proj = call.policy.projection()
        if self._gatekeeper is not None and self._gatekeeper.config.enabled:
            decisions = await asyncio.to_thread(self._gatekeeper.evaluate_batch, call.chunk.messages)
            filtered_by_id: dict[int, dict[str, Any]] = {}
            passed_messages = []
            for msg, dec in decisions:
                self._telemetry["gatekeeper_evaluated"] += 1
                if dec.reason == "hard_pass":
                    self._telemetry["gatekeeper_hard_passed"] += 1
                if dec.passed:
                    passed_messages.append(msg)
                else:
                    self._telemetry["gatekeeper_filtered"] += 1
                    filtered_by_id[msg.id] = self._filtered_account(msg.id, dec)

            if not passed_messages:
                ordered = [filtered_by_id[m.id] for m in call.chunk.messages]
                return self._normalize_extraction({"accounts": ordered}, expected_ids=expected_ids)

            if filtered_by_id:
                passed_ids = {m.id for m in passed_messages}
                llm_payload = await self._run_with_fallback(
                    "extract",
                    {"messages": [json.loads(canonical_message_json(m)) for m in passed_messages]},
                    policy_proj,
                    artifacts,
                    passed_ids,
                )
                normalized_llm = self._normalize_extraction(llm_payload, expected_ids=passed_ids)
                by_id = {
                    int(acc["message_id"]): acc
                    for acc in cast(list[dict[str, Any]], normalized_llm.get("accounts", []))
                }
                by_id.update(filtered_by_id)
                ordered_accounts = [by_id[m.id] for m in call.chunk.messages if m.id in by_id]
                return self._normalize_extraction({"accounts": ordered_accounts}, expected_ids=expected_ids)

        payload = await self._run_with_fallback(
            "extract",
            {
                "messages": [
                    json.loads(canonical_message_json(message)) for message in call.chunk.messages
                ],
            },
            policy_proj,
            artifacts,
            expected_ids,
        )
        return self._normalize_extraction(payload, expected_ids=expected_ids)

    async def synthesize(self, call: SynthesisCall, artifacts: Path) -> JsonObject:
        expected_ids = set(call.expected_message_ids)
        payload = await self._run_with_fallback(
            "synthesize",
            {
                "chunk_results": [json.loads(chunk.content) for chunk in call.chunks],
                "expected_message_ids": list(call.expected_message_ids),
                "source_links": {str(k): v for k, v in call.source_links.items()},
            },
            call.policy.projection(),
            artifacts,
            expected_ids,
        )
        return self._normalize_synthesis(payload, expected_ids=expected_ids)

    def _format_user_payload(self, payload: Mapping[str, object], expected_ids: set[int]) -> str:
        dynamic_tail = (
            f"[TARGET MESSAGES & INPUT DATA]\n"
            f"Target Message IDs to evaluate: {sorted(expected_ids)}\n\n"
            f"{json.dumps(_plain_json(payload), ensure_ascii=False, sort_keys=True)}"
        )
        if self._active_context_digest:
            return f"[PREVIOUS ACTIVE CONTEXT SNAPSHOT]\n{self._active_context_digest}\n\n{dynamic_tail}"
        return dynamic_tail

    def _format_sparse_user_payload(self, payload: Mapping[str, object], expected_ids: set[int]) -> str:
        """Format single-message payloads to match the exact fine-tuned user turn (`Message ID: <id>\\n<text>`)."""
        raw_msgs = payload.get("messages")
        if isinstance(raw_msgs, list) and len(raw_msgs) == 1 and isinstance(raw_msgs[0], Mapping):
            msg = raw_msgs[0]
            raw_id = msg.get("id")
            if raw_id is not None and str(raw_id).strip().lstrip("-").isdigit() and "text" in msg:
                return f"Message ID: {int(str(raw_id).strip())}\n{msg.get('text') or ''}"
        return self._format_user_payload(payload, expected_ids)

    def _build_standard_system_instruction(
        self, stage: str, policy: Mapping[str, object], schema_dict: JsonObject
    ) -> str:
        prompt = load_and_render_prompt(stage, self._prompts, policy, compact_rules=False)
        system_preamble = (
            "You are an expert cybersecurity threat intelligence analyst for financial institutions.\n"
            "Analyze input messages against provided policy rules strictly.\n"
            "You MUST output valid, pure JSON adhering to the specified output schema.\n"
            "Do NOT include markdown formatting (like ```json), explanations, or preamble."
        )
        # Keep strictly immutable instructions, rules, and output schema in the system message
        # so providers can reuse the KV-cache prefix across requests.
        return "\n\n".join([
            system_preamble,
            f"[INSTRUCTIONS & RULES]\n{prompt}",
            f"[OUTPUT SCHEMA]\n{json.dumps(schema_dict, ensure_ascii=False, sort_keys=True)}",
        ])

    async def _invoke_model_for_stage(
        self,
        *,
        model: ModelConfig,
        stage: str,
        payload: Mapping[str, object],
        policy: Mapping[str, object],
        expected_ids: set[int],
        schema_dict: JsonObject,
        std_cache: dict[str, tuple[str, str]],
    ) -> tuple[bool, JsonObject | str]:
        if stage == "extract" and model.prompt_profile == SPARSE_PROMPT_PROFILE:
            sparse_sys = std_cache.get("sparse_sys")
            if sparse_sys is None:
                sys_str = load_and_render_local_ft_prompt(self._prompts, policy)
            else:
                sys_str = sparse_sys[0]
            std_cache["sparse_sys"] = (sys_str, "")

            raw_msgs = payload.get("messages") if isinstance(payload, Mapping) else None
            limit = model.max_messages_per_request
            if isinstance(raw_msgs, list) and limit and limit > 0 and len(raw_msgs) > limit:
                batches: list[tuple[list[Any], set[int]]] = []
                for offset in range(0, len(raw_msgs), limit):
                    sub_msgs = raw_msgs[offset : offset + limit]
                    sub_ids = {
                        int(m["id"])
                        for m in sub_msgs
                        if isinstance(m, Mapping) and str(m.get("id", "")).lstrip("-").isdigit()
                    } or expected_ids
                    batches.append((sub_msgs, sub_ids))

                sem = asyncio.Semaphore(max(1, model.max_concurrency))

                async def _run_batch(sub_msgs: list[Any], sub_ids: set[int]) -> tuple[bool, JsonObject | str]:
                    sub_user = self._format_sparse_user_payload({"messages": sub_msgs}, sub_ids)
                    async with sem:
                        self._telemetry["api_invocations"] += 1
                        ok, sub_res = await self._invoke_model(
                            model=model,
                            system_instruction=sys_str,
                            user_content=sub_user,
                        )
                    if not ok or not isinstance(sub_res, Mapping):
                        return False, str(sub_res)
                    return True, expand_sparse_extraction(sub_res, expected_ids=sub_ids)

                results = await asyncio.gather(*(_run_batch(sm, si) for sm, si in batches))
                merged_accounts: list[Any] = []
                for ok, expanded_or_err in results:
                    if not ok or not isinstance(expanded_or_err, Mapping):
                        return False, str(expanded_or_err)
                    acc_list = expanded_or_err.get("accounts")
                    if isinstance(acc_list, list):
                        merged_accounts.extend(acc_list)
                return True, cast(JsonObject, {"accounts": merged_accounts})

            user_str = self._format_sparse_user_payload(payload, expected_ids)
            self._telemetry["api_invocations"] += 1
            ok, res = await self._invoke_model(
                model=model,
                system_instruction=sys_str,
                user_content=user_str,
            )
            if not ok or not isinstance(res, Mapping):
                return False, str(res)
            return True, expand_sparse_extraction(res, expected_ids=expected_ids)

        if "std" not in std_cache:
            std_cache["std"] = (
                self._build_standard_system_instruction(stage, policy, schema_dict),
                self._format_user_payload(payload, expected_ids),
            )
        std_sys, std_user = std_cache["std"]
        self._telemetry["api_invocations"] += 1
        return await self._invoke_model(
            model=model,
            system_instruction=std_sys,
            user_content=std_user,
        )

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

        candidate_models = [
            m for m in enabled_models if not m.stages or stage in m.stages
        ] or enabled_models

        artifacts = artifacts.resolve()
        artifacts.mkdir(parents=True, exist_ok=True)
        input_path = artifacts / "input.json"
        rules_path = artifacts / "rules.json"
        schema_path = artifacts / "output.schema.json"
        result_path = artifacts / "result.json"

        self._write_json(input_path, payload)
        self._write_json(rules_path, policy)
        schema_dict = self._schema_for_prompt(stage, policy.get("schema_directory"))
        self._write_json(schema_path, schema_dict)

        std_cache: dict[str, tuple[str, str]] = {}
        num_models = len(candidate_models)
        start_idx = self._active_model_index % num_models
        now = time.monotonic()
        errors: list[tuple[str, str]] = []

        active_candidates: list[int] = []
        for i in range(num_models):
            idx = (start_idx + i) % num_models
            m_id = candidate_models[idx].id
            cooldown_expiry = self._cooldowns.get(m_id, 0.0)
            if cooldown_expiry <= now:
                active_candidates.append(idx)

        if not active_candidates:
            logger.info("[api-analyzer] All models are in cooldown. Resetting cooldown timers.")
            self._cooldowns.clear()
            active_candidates = [(start_idx + i) % num_models for i in range(num_models)]

        for model_idx in active_candidates:
            model = candidate_models[model_idx]

            try:
                success, result_or_err = await self._invoke_model_for_stage(
                    model=model,
                    stage=stage,
                    payload=payload,
                    policy=policy,
                    expected_ids=expected_ids,
                    schema_dict=schema_dict,
                    std_cache=std_cache,
                )
            except AnalysisError as exc:
                success, result_or_err = False, str(exc)

            if success:
                self._telemetry["api_successes"] += 1
                if self._config.strategy == "round_robin":
                    self._active_model_index = (model_idx + 1) % num_models
                elif self._config.sticky and model_idx != start_idx:
                    logger.info(
                        "[api-analyzer] Promoting healthy model '%s' to active model (previously '%s')",
                        model.id,
                        candidate_models[start_idx].id,
                    )
                    self._active_model_index = model_idx

                self._write_json(result_path, result_or_err)
                return cast(JsonObject, result_or_err)

            error_msg = str(result_or_err)
            errors.append((model.id, error_msg))
            self._telemetry["api_failovers"] += 1

            is_quota_exhausted = any(
                ind in error_msg.lower()
                for ind in ("429", "too many requests", "usage limit", "quota", "rate limit")
            )
            if is_quota_exhausted:
                logger.warning(
                    "[api-analyzer] Model '%s' hit rate limit / quota exhaustion. Entering cooldown for %ss.",
                    model.id,
                    self._config.cooldown_seconds,
                )
                self._cooldowns[model.id] = time.monotonic() + self._config.cooldown_seconds
            else:
                logger.warning(
                    "[api-analyzer] Model '%s' failed in stage '%s': %s. Failing over...",
                    model.id,
                    stage,
                    error_msg,
                )

        self._telemetry["api_errors"] += 1
        summary = "; ".join(f"[{m}: {err}]" for m, err in errors)
        raise AnalysisError(f"All available API models failed in stage '{stage}': {summary}")

    async def _invoke_model(
        self,
        model: ModelConfig,
        system_instruction: str,
        user_content: str,
    ) -> tuple[bool, JsonObject | str]:
        if self._custom_session is not None:
            return await self._invoke_via_session(model, system_instruction, user_content)

        messages = [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_content},
        ]
        self._telemetry["prompt_bytes"] += len(system_instruction.encode("utf-8")) + len(user_content.encode("utf-8"))
        retries = max(1, self._config.max_retries_per_model)
        last_error = ""

        wrapper = self._wrapper_for_model(model)
        response_format = {"type": "json_object"} if model.use_json_grammar else None
        for attempt in range(retries):
            try:
                content, usage = await wrapper.chat_completion(
                    model=model.id,
                    messages=messages,
                    temperature=model.temperature,
                    max_tokens=model.max_tokens,
                    response_format=response_format,
                    reasoning_effort=model.reasoning_effort,
                )
                if not content:
                    last_error = f"Empty content in OpenAI response from {model.id}"
                    continue

                self._telemetry["bytes_out"] += len(content.encode("utf-8"))
                if usage:
                    self._telemetry["prompt_tokens"] = self._telemetry.get("prompt_tokens", 0) + usage.get("prompt_tokens", 0)
                    self._telemetry["completion_tokens"] = self._telemetry.get("completion_tokens", 0) + usage.get("completion_tokens", 0)
                    self._telemetry["cached_tokens"] = self._telemetry.get("cached_tokens", 0) + usage.get("cached_tokens", 0)

                extracted = _clean_json_text(content)
                return True, extracted
            except Exception as exc:
                last_error = f"OpenAI error on {model.id}: {exc}"
                logger.warning(
                    "[api-analyzer] OpenAI invocation error (model=%s, attempt=%s/%s): %s",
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
        """Fallback HTTP transport using aiohttp.ClientSession for mock test fixtures."""
        clean_url = (model.base_url or self._config.base_url).rstrip("/")
        if not clean_url.endswith("/chat/completions"):
            endpoint_url = f"{clean_url}/{model.endpoint.lstrip('/')}"
        else:
            endpoint_url = clean_url

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {resolve_model_api_key(model, self._config.api_key)}",
        }
        body: dict[str, Any] = {
            "model": model.id,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_content},
            ],
            "temperature": model.temperature,
            "max_tokens": model.max_tokens,
        }
        if model.reasoning_effort:
            body["reasoning_effort"] = model.reasoning_effort

        session = await self._get_session()
        self._telemetry["prompt_bytes"] += len(system_instruction.encode("utf-8")) + len(user_content.encode("utf-8"))
        retries = max(1, self._config.max_retries_per_model)
        last_error = ""

        for attempt in range(retries):
            try:
                async with session.post(
                    endpoint_url,
                    json=body,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=self._config.timeout_seconds),
                ) as response:
                    status = response.status
                    text_resp = await response.text()
                    if status == 200:
                        try:
                            parsed_json = json.loads(text_resp)
                            choices = parsed_json.get("choices", [])
                            if not choices:
                                last_error = f"Empty choices in response from {model.id}"
                                continue
                            raw_content = choices[0].get("message", {}).get("content", "")
                            self._telemetry["bytes_out"] += len(raw_content.encode("utf-8"))
                            usage_payload = parsed_json.get("usage")
                            if isinstance(usage_payload, Mapping):
                                p_tok = usage_payload.get("prompt_tokens")
                                c_tok = usage_payload.get("completion_tokens")
                                if isinstance(p_tok, int) and not isinstance(p_tok, bool):
                                    self._telemetry["prompt_tokens"] += p_tok
                                if isinstance(c_tok, int) and not isinstance(c_tok, bool):
                                    self._telemetry["completion_tokens"] += c_tok
                                self._telemetry["cached_tokens"] += _extract_cached_tokens(usage_payload)
                            extracted = _clean_json_text(raw_content)
                            return True, extracted
                        except Exception as parse_err:
                            last_error = f"Failed to parse content from {model.id}: {parse_err}"
                            continue
                    else:
                        last_error = f"HTTP {status}: {text_resp[:200]}"
                        if status == 429:
                            break
            except Exception as exc:
                last_error = f"Network exception on {model.id}: {exc}"
                if attempt < retries - 1:
                    await asyncio.sleep(0.5 * (attempt + 1))

        return False, last_error

    def _schema_for_prompt(self, stage: str, schema_dir: object) -> JsonObject:
        schema = deepcopy(dict(self._generic_schema(stage, schema_dir)))
        if stage == "extract":
            try:
                item_schema = schema["properties"]["accounts"]["items"]  # type: ignore[index]
                item_props = item_schema.get("properties", {})
                item_req = item_schema.get("required", [])
                if (
                    isinstance(item_props, dict)
                    and "identity_by_rule" in item_props
                    and isinstance(item_req, list)
                    and "identity_by_rule" not in item_req
                ):
                    item_req.append("identity_by_rule")
                obs_schema = item_props["observation"]
                obs_props = obs_schema.get("properties", {})
                obs_req = obs_schema.get("required", [])
                if (
                    isinstance(obs_props, dict)
                    and "tags" in obs_props
                    and isinstance(obs_req, list)
                    and "tags" not in obs_req
                ):
                    obs_req.append("tags")
            except (KeyError, TypeError):
                pass
        return cast(JsonObject, schema)

    def _generic_schema(self, stage: str, schema_dir: object) -> JsonObject:
        dir_path = Path(str(schema_dir)) if schema_dir else self._schemas
        candidates = [
            dir_path / f"{stage}.output.schema.json",
            dir_path / ("extraction.schema.json" if stage == "extract" else "synthesis.schema.json"),
            dir_path / f"{stage}.schema.json",
        ]
        for c in candidates:
            if c.is_file():
                with open(c, encoding="utf-8") as f:
                    return cast(JsonObject, json.load(f))
        raise ConfigError(f"Missing base schema file for stage '{stage}' in {dir_path}")

    def _default_observation(self) -> dict[str, Any]:
        return {
            "identifiers": [],
            "actors": [],
            "malware": [],
            "victims": [],
            "vendors_products": [],
            "event_time": None,
            "facts": [],
            "impact": [],
            "exploitation": [],
            "source_role": "unknown",
            "confidence": 0.1,
            "summary": "",
        }

    def _normalize_single_account(  # noqa: C901
        self, raw_item: Any, fallback_id: int | None = None
    ) -> dict[str, Any] | None:
        if isinstance(raw_item, (int, str)):
            raw_str = str(raw_item).strip()
            if raw_str.lstrip("-").isdigit():
                return {
                    "message_id": int(raw_str),
                    "disposition": "excluded",
                    "matched_rule_ids": [],
                    "evidence": ["Message evaluated by analysis backend"],
                    "observation": self._default_observation(),
                }
            elif fallback_id is not None:
                disp = "matched" if "match" in raw_str.lower() else "excluded"
                return {
                    "message_id": fallback_id,
                    "disposition": disp,
                    "matched_rule_ids": ["default-rule"] if disp == "matched" else [],
                    "evidence": ["Message evaluated by analysis backend"],
                    "observation": self._default_observation(),
                }
            return None

        if not isinstance(raw_item, dict):
            if fallback_id is not None:
                return {
                    "message_id": fallback_id,
                    "disposition": "excluded",
                    "matched_rule_ids": [],
                    "evidence": ["Message evaluated by analysis backend"],
                    "observation": self._default_observation(),
                }
            return None

        cand_id = raw_item.get("message_id")
        if cand_id is None and fallback_id is not None:
            cand_id = fallback_id

        try:
            m_id = int(cand_id) if cand_id is not None else -1
        except (TypeError, ValueError):
            if fallback_id is not None:
                m_id = fallback_id
            else:
                return None

        disp = str(raw_item.get("disposition", "")).strip().lower()
        if disp not in {"matched", "excluded", "duplicate"}:
            disp = "matched" if raw_item.get("matched_rule_ids") else "excluded"

        raw_rules = raw_item.get("matched_rule_ids")
        if isinstance(raw_rules, list):
            rules = [str(r).strip() for r in raw_rules if str(r).strip()]
        elif isinstance(raw_rules, str) and raw_rules.strip():
            rules = [raw_rules.strip()]
        else:
            rules = []

        if disp == "matched":
            if not rules:
                disp = "excluded"
        elif disp in {"excluded", "duplicate"}:
            rules = []

        raw_ev = raw_item.get("evidence")
        if isinstance(raw_ev, list):
            ev = [str(e).strip() for e in raw_ev if str(e).strip()]
        elif isinstance(raw_ev, str) and raw_ev.strip():
            ev = [raw_ev.strip()]
        else:
            ev = []
        if not ev:
            ev = ["Evaluated by analysis backend"]

        raw_obs = raw_item.get("observation")
        obs = dict(raw_obs) if isinstance(raw_obs, dict) else {}
        for list_field in (
            "identifiers",
            "actors",
            "malware",
            "victims",
            "vendors_products",
            "impact",
            "exploitation",
        ):
            val = obs.get(list_field)
            if isinstance(val, list):
                obs[list_field] = [str(x).strip() for x in val if str(x).strip()]
            elif isinstance(val, str) and val.strip():
                obs[list_field] = [val.strip()]
            else:
                obs[list_field] = []

        if "tags" in obs:
            raw_tags = obs.get("tags")
            raw_tag_items = (
                raw_tags if isinstance(raw_tags, list) else ([raw_tags] if isinstance(raw_tags, str) else [])
            )
            norm_tags = list(dict.fromkeys(str(t).strip().casefold() for t in raw_tag_items if str(t).strip()))
            if norm_tags:
                obs["tags"] = norm_tags
            else:
                obs.pop("tags", None)

        obs.setdefault("event_time", None)

        # Normalize observation facts strictly to schema
        cleaned_facts: list[dict[str, Any]] = []
        if isinstance(obs.get("facts"), list):
            for fact in obs["facts"]:
                if isinstance(fact, dict):
                    f_type = str(fact.get("type") or "observation").strip() or "observation"
                    f_val_raw = fact.get("value")
                    if isinstance(f_val_raw, (list, tuple)):
                        f_val = "; ".join(str(x).strip() for x in f_val_raw if str(x).strip())
                    elif f_val_raw is not None:
                        f_val = str(f_val_raw).strip()
                    else:
                        f_val = f_type
                    if not f_val:
                        f_val = f_type

                    claim_status = str(fact.get("claim_status", "confirmed")).strip().lower()
                    if claim_status not in {"confirmed", "unverified", "disputed"}:
                        claim_status = "confirmed"

                    f_ev_raw = fact.get("evidence")
                    if isinstance(f_ev_raw, list):
                        f_ev = [str(x).strip() for x in f_ev_raw if str(x).strip()]
                    elif isinstance(f_ev_raw, str) and f_ev_raw.strip():
                        f_ev = [f_ev_raw.strip()]
                    else:
                        f_ev = []
                    if not f_ev:
                        f_ev = ev  # Fallback to account-level evidence

                    cleaned_facts.append({
                        "type": f_type,
                        "value": f_val,
                        "claim_status": claim_status,
                        "evidence": f_ev,
                    })
        obs["facts"] = cleaned_facts

        obs.setdefault("source_role", "unknown")
        if obs["source_role"] not in {
            "official", "vendor", "victim", "law_enforcement", "news", "researcher", "community", "unknown"
        }:
            obs["source_role"] = "unknown"
        conf = obs.get("confidence")
        if not isinstance(conf, (int, float)) or isinstance(conf, bool) or not (0.0 <= conf <= 1.0):
            obs["confidence"] = 0.5
        else:
            obs["confidence"] = float(conf)

        raw_summary = obs.get("summary")
        if not isinstance(raw_summary, str) or not raw_summary.strip():
            raw_summary = raw_item.get("summary")
        obs["summary"] = raw_summary.strip() if isinstance(raw_summary, str) else ""

        result: dict[str, Any] = {
            "message_id": m_id,
            "disposition": disp,
            "matched_rule_ids": rules,
            "evidence": ev,
            "observation": obs,
        }

        # Normalize identity_by_rule: schema requires string values for each rule attribute!
        if "identity_by_rule" in raw_item and isinstance(raw_item["identity_by_rule"], dict):
            clean_ibr: dict[str, dict[str, str]] = {}
            for rule_id, fields in raw_item["identity_by_rule"].items():
                if isinstance(fields, dict):
                    clean_fields: dict[str, str] = {}
                    for f_key, f_val in fields.items():
                        if isinstance(f_val, (list, tuple)):
                            clean_fields[str(f_key)] = "; ".join(str(x).strip() for x in f_val if str(x).strip())
                        elif f_val is not None:
                            clean_fields[str(f_key)] = str(f_val).strip()
                    if clean_fields:
                        clean_ibr[str(rule_id)] = clean_fields
            if clean_ibr:
                result["identity_by_rule"] = clean_ibr

        return result

    def _normalize_extraction(
        self, payload: JsonObject, expected_ids: set[int] | None = None
    ) -> JsonObject:
        if not isinstance(payload, dict):
            payload = {}
        accounts = payload.get("accounts")
        if not accounts:
            return {"accounts": []}

        normalized_map: dict[int, dict[str, Any]] = {}

        if isinstance(accounts, list):
            for item in accounts:
                norm = self._normalize_single_account(item)
                if norm is not None:
                    m_id = norm["message_id"]
                    if m_id not in normalized_map or norm["disposition"] == "matched":
                        normalized_map[m_id] = norm
        elif isinstance(accounts, dict):
            for key, item in accounts.items():
                fallback_id = int(key) if str(key).lstrip("-").isdigit() else None
                norm = self._normalize_single_account(item, fallback_id=fallback_id)
                if norm is not None:
                    m_id = norm["message_id"]
                    if m_id not in normalized_map or norm["disposition"] == "matched":
                        normalized_map[m_id] = norm

        if expected_ids and normalized_map:
            for exp_id in expected_ids:
                if exp_id not in normalized_map:
                    normalized_map[exp_id] = {
                        "message_id": exp_id,
                        "disposition": "excluded",
                        "matched_rule_ids": [],
                        "evidence": ["Message evaluated and excluded by default"],
                        "observation": self._default_observation(),
                    }

        sorted_accounts = [normalized_map[k] for k in sorted(normalized_map.keys())]
        return {"accounts": sorted_accounts}

    def _normalize_synthesis(
        self, payload: JsonObject, expected_ids: set[int] | None = None
    ) -> JsonObject:
        if not isinstance(payload, dict):
            raise AnalysisError("invalid synthesis: payload must be a JSON object", retryable=False)
        norm = dict(payload)
        norm.setdefault("contract_version", "v1")
        norm.setdefault("overview", "")
        norm.setdefault("findings", [])
        norm.setdefault("duplicate_groups", [])

        # Normalize processed_message_ids and excluded_message_ids if present
        if "processed_message_ids" in norm and isinstance(norm["processed_message_ids"], list):
            norm["processed_message_ids"] = [int(x) for x in norm["processed_message_ids"] if str(x).lstrip("-").isdigit()]
        else:
            norm.setdefault("processed_message_ids", [])

        if "excluded_message_ids" in norm and isinstance(norm["excluded_message_ids"], list):
            norm["excluded_message_ids"] = [int(x) for x in norm["excluded_message_ids"] if str(x).lstrip("-").isdigit()]
        else:
            norm.setdefault("excluded_message_ids", [])

        # If model returned message_accounts map or list instead of list of ids
        if "message_accounts" in norm and isinstance(norm["message_accounts"], (dict, list)):
            acc_items = (
                norm["message_accounts"].values()
                if isinstance(norm["message_accounts"], dict)
                else norm["message_accounts"]
            )
            p_ids = []
            e_ids = []
            for acc in acc_items:
                if isinstance(acc, dict):
                    m_id = int(acc.get("message_id") or 0)
                    disp = str(acc.get("disposition", "")).lower()
                    if disp == "excluded":
                        e_ids.append(m_id)
                    else:
                        p_ids.append(m_id)
            if not norm["processed_message_ids"]:
                norm["processed_message_ids"] = sorted(set(p_ids))
            if not norm["excluded_message_ids"]:
                norm["excluded_message_ids"] = sorted(set(e_ids))
            norm.pop("message_accounts", None)

        if expected_ids:
            p_set = set(norm["processed_message_ids"])
            e_set = set(norm["excluded_message_ids"])
            unaccounted = expected_ids - p_set - e_set
            if unaccounted:
                norm["excluded_message_ids"] = sorted(e_set.union(unaccounted))

        return norm

    def _write_json(self, target: Path, payload: object) -> None:
        target.write_text(
            json.dumps(_plain_json(payload), indent=2, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )


class ApiAnalysisAdapter:
    """Analyzer port implementation assembled from ApiAnalysisBackend and AnalysisPipeline."""

    def __init__(
        self,
        settings: Mapping[str, JsonValue] | None = None,
        resilience: ResilienceSettings | None = None,
        _work_directory: Path | None = None,
        *,
        session: aiohttp.ClientSession | None = None,
        client: AsyncOpenAI | None = None,
        client_wrapper: OpenAIClientWrapper | None = None,
    ) -> None:
        config = load_api_config(settings=settings)
        self._backend = ApiAnalysisBackend(
            config,
            session=session,
            client=client,
            client_wrapper=client_wrapper,
        )
        self._pipeline = AnalysisPipeline(self._backend)

    @property
    def backend(self) -> ApiAnalysisBackend:
        return self._backend

    def telemetry(self) -> dict[str, int]:
        return self._backend.telemetry()

    def set_active_context_digest(self, digest: str | None) -> None:
        self._backend.set_active_context_digest(digest)

    async def warm(self, policy: AnalysisPolicy | Mapping[str, object] | None = None) -> bool:
        return await self._backend.warm(policy)

    async def complete_json(
        self,
        system_instruction: str,
        user_content: str,
    ) -> JsonObject | None:
        return await self._backend.complete_json(system_instruction, user_content)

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


__all__ = [
    "ApiAnalysisAdapter",
    "ApiAnalysisBackend",
    "ApiConfig",
    "ModelConfig",
    "load_api_config",
]
