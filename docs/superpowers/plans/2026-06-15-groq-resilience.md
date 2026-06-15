# Groq Migration & Resilience Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate to Groq-only LLM analysis, implement a 50 req/s global rate limiter, and add a 3-retry mechanism with exponential backoff.

**Architecture:** Implement a global `RateLimiter` in `core/llm_engine.py` and wrap API calls in a retry loop. Remove local LLM fallback in `core/base_processor.py`.

**Tech Stack:** Python, asyncio, aiohttp.

---

### Task 1: Implement Global Rate Limiter in `core/llm_engine.py`

**Files:**
- Modify: `core/llm_engine.py`

- [ ] **Step 1: Define the `RateLimiter` class**
Add this class at the top of `core/llm_engine.py` (after imports):

```python
class RateLimiter:
    def __init__(self, requests_per_second: int):
        self.delay = 1.0 / requests_per_second
        self.lock = asyncio.Lock()
        self.last_call = 0.0

    async def wait(self):
        async with self.lock:
            now = asyncio.get_event_loop().time()
            elapsed = now - self.last_call
            if elapsed < self.delay:
                await asyncio.sleep(self.delay - elapsed)
            self.last_call = asyncio.get_event_loop().time()

# Global instance
rate_limiter = RateLimiter(50)
```

- [ ] **Step 2: Update `analyze_message` to use the rate limiter**
Remove the hardcoded `await asyncio.sleep(2)` and call `rate_limiter.wait()` before the request.

```python
    # ... inside analyze_message ...
    headers = {}
    if llm_config.get("api_key"):
        headers["Authorization"] = f"Bearer {llm_config['api_key']}"
    
    # Strictly enforce rate limit
    await rate_limiter.wait()
    
    # ...
```

- [ ] **Step 3: Commit**
```bash
git add core/llm_engine.py
git commit -m "feat: implement global rate limiter in llm_engine"
```

### Task 2: Implement Retry Mechanism in `core/llm_engine.py`

**Files:**
- Modify: `core/llm_engine.py`

- [ ] **Step 1: Wrap the API call in a retry loop**
Implement 3 retries with exponential backoff.

```python
    # ... inside analyze_message ...
    max_retries = 3
    for attempt in range(max_retries + 1):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(llm_config["url"], json=payload, headers=headers, timeout=30) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        # ... rest of processing ...
                        break # Success!
                    
                    elif resp.status in (429, 502, 503, 504) and attempt < max_retries:
                        backoff = (2 ** attempt)
                        logger.warning(f"LLM API transient error {resp.status}. Retrying in {backoff}s (Attempt {attempt+1}/{max_retries})")
                        await asyncio.sleep(backoff)
                        continue
                    else:
                        error_text = await resp.text()
                        logger.error(f"LLM API Error: Status {resp.status}, Body: {error_text}")
                        return None
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            if attempt < max_retries:
                backoff = (2 ** attempt)
                logger.warning(f"LLM Connection error: {e}. Retrying in {backoff}s (Attempt {attempt+1}/{max_retries})")
                await asyncio.sleep(backoff)
                continue
            else:
                logger.error(f"LLM Connection failed after {max_retries} retries: {e}")
                return None
    # ...
```

- [ ] **Step 2: Commit**
```bash
git add core/llm_engine.py
git commit -m "feat: add retry mechanism with exponential backoff to llm_engine"
```

### Task 3: Enforce Groq-Only in `core/base_processor.py`

**Files:**
- Modify: `core/base_processor.py`

- [ ] **Step 1: Update `run_analysis` to strictly use Groq**
Remove the fallback logic and add validation for the Groq API key.

```python
    async def run_analysis(self, text, system_prompt=None, schema_desc=None, expected_schema=None):
        llm_config = self.config.get("groq_server")
        
        # Validation: Ensure Groq is configured and not using placeholder
        api_key = llm_config.get("api_key")
        if not api_key or api_key == "${GROQ_API_KEY}":
            self.logger.error("Groq API Key is not configured. Analysis stopped.")
            return None
            
        all_topics = self.config.get("monitored_topics", {})
        module_topics = all_topics.get(self.module_name, {})
        return await analyze_message(text, llm_config, module_topics, system_prompt, schema_desc, expected_schema)
```

- [ ] **Step 2: Commit**
```bash
git add core/base_processor.py
git commit -m "feat: enforce groq-only LLM analysis and remove fallback"
```

### Task 4: Verification and Testing

**Files:**
- Create: `tests/test_llm_resilience.py`

- [ ] **Step 1: Write tests for RateLimiter and Retry logic**
Create a new test file to verify the resilience features.

```python
import pytest
import asyncio
from core.llm_engine import RateLimiter

@pytest.mark.asyncio
async def test_rate_limiter():
    limiter = RateLimiter(10) # 10 req/s
    start = asyncio.get_event_loop().time()
    for _ in range(5):
        await limiter.wait()
    end = asyncio.get_event_loop().time()
    # 5 calls at 10 req/s should take at least 0.4s (initial call is 0 delay)
    assert end - start >= 0.4

# ... add mock tests for retry logic ...
```

- [ ] **Step 2: Run tests**
Run: `pytest tests/test_llm_resilience.py`
Expected: PASS

- [ ] **Step 3: Final check**
Verify the system starts correctly and logs an error if `GROQ_API_KEY` is missing.

- [ ] **Step 4: Commit**
```bash
git add tests/test_llm_resilience.py
git commit -m "test: add verification tests for rate limiter and retry logic"
```
