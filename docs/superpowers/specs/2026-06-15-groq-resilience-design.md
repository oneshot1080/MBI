# Groq-Only Migration & Resilience Design

> **Topic:** Transition the system to use only Groq for LLM analysis, implement a robust retry mechanism, and enforce a strict application-level rate limit.

**Goal:** Ensure the system is reliable, stays within Groq's limits, and recovers from transient connection issues without falling back to local models.

## 1. LLM Engine Refactoring (`core/llm_engine.py`)

### 1.1 Global Rate Limiting
- **Implementation:** A `RateLimiter` class using an asynchronous semaphore and timestamp tracking.
- **Limit:** 50 requests per second (req/s).
- **Scope:** Global across all worker instances.
- **Logic:** Before each API call, the engine must acquire a "slot" from the limiter.

### 1.2 Retry Mechanism
- **Policy:** 3 retries (total 4 attempts).
- **Backoff:** Exponential backoff (1s, 2s, 4s).
- **Trigger:** Connection errors (`aiohttp.ClientError`), timeouts, and transient HTTP status codes (429, 502, 503, 504).
- **Logging:** Log each retry attempt with the reason.

### 1.3 Cleanup
- Remove the hardcoded `await asyncio.sleep(2)`.
- Replace manual header management with a cleaner session-based approach if applicable.

## 2. Processor Logic (`core/base_processor.py`)

### 2.1 Groq Enforcement
- **Change:** Modify `run_analysis` to ONLY load `groq_server` configuration.
- **Validation:** If `api_key` is missing or default placeholder `${GROQ_API_KEY}`, raise a clear error and stop analysis.
- **Reference:** Keep `llama_server` in `config.json` for documentation/reference only; do not attempt to use it as a fallback.

## 3. Configuration

- No changes to `config.json` structure (keeping `llama_server` as reference).
- Ensure `.env` is used for `GROQ_API_KEY`.

## 4. Verification Plan

### 4.1 Unit Tests
- Mock `aiohttp` to simulate connection failures and verify retry counts.
- Mock `aiohttp` to simulate rate limit (429) and verify backoff.
- Test `RateLimiter` independently to ensure it doesn't exceed 50 req/s under high load.

### 4.2 Integration Tests
- Run with a dummy Groq API key to verify it doesn't fall back to local LLM.
- Verify that `notified_log.jsonl` and `skipped_log.jsonl` are still correctly populated.
