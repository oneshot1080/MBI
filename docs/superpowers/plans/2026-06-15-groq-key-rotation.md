# Groq API Key Rotation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement automatic Groq API key rotation to bypass daily token (TPD) limits by using multiple accounts/keys.

**Architecture:** Create a global `KeyManager` in `core/llm_engine.py` that parses a comma-separated list of keys from the environment. When a 429 error occurs, the manager marks the current key as "on cooldown" and rotates to the next available one.

**Tech Stack:** Python, asyncio.

---

### Task 1: Implement `KeyManager` in `core/llm_engine.py`

**Files:**
- Modify: `core/llm_engine.py`

- [ ] **Step 1: Define the `KeyManager` class**
Add this class before `analyze_message`:

```python
class KeyManager:
    def __init__(self):
        self.keys = []
        self.current_index = 0
        self.cooldowns = {} # key -> reset_time

    def set_keys(self, keys_str: str):
        if not keys_str:
            self.keys = []
            return
        # Support both comma-separated and single key
        new_keys = [k.strip() for k in keys_str.split(",") if k.strip() and not k.startswith("${")]
        if new_keys != self.keys:
            self.keys = new_keys
            self.current_index = 0
            logger.info(f"KeyManager: Đã nạp {len(self.keys)} Groq API keys.")

    def get_current_key(self):
        if not self.keys:
            return None
        
        now = asyncio.get_event_loop().time()
        # Duyệt tìm key không bị cooldown
        for _ in range(len(self.keys)):
            key = self.keys[self.current_index]
            if key not in self.cooldowns or now > self.cooldowns[key]:
                return key
            self.current_index = (self.current_index + 1) % len(self.keys)
        
        # Nếu tất cả đều cooldown, trả về key hiện tại (đành chịu)
        return self.keys[self.current_index]

    def mark_cooldown(self, key, seconds=60):
        # Mặc định cooldown 60s hoặc theo thông báo của Groq
        self.cooldowns[key] = asyncio.get_event_loop().time() + seconds
        self.current_index = (self.current_index + 1) % len(self.keys)
        logger.warning(f"KeyManager: Key {key[:10]}... bị khóa trong {seconds}s. Đã chuyển sang key tiếp theo.")

# Global instance
key_manager = KeyManager()
```

- [ ] **Step 2: Update `analyze_message` to use `KeyManager`**
Initialize the manager with keys from `llm_config` and use it inside the retry loop.

```python
    # ... inside analyze_message ...
    key_manager.set_keys(llm_config.get("api_key", ""))
    
    # ... inside retry loop ...
    current_key = key_manager.get_current_key()
    if current_key:
        headers["Authorization"] = f"Bearer {current_key}"
    
    # ... inside error handling for status 429 ...
    elif resp.status == 429:
        # Hết hạn mức key này -> Chuyển sang key khác ngay lập tức
        key_manager.mark_cooldown(current_key, seconds=300) # Khóa 5 phút mặc định
        if attempt < max_retries:
            continue # Thử lại ngay với key mới
```

- [ ] **Step 3: Commit**
```bash
git add core/llm_engine.py
git commit -m "feat: implement Groq API key rotation"
```

### Task 2: Update validation in `core/base_processor.py`

**Files:**
- Modify: `core/base_processor.py`

- [ ] **Step 1: Relax API key validation**
Allow keys that contain commas or are slightly different from the placeholder.

```python
        # Validation: Ensure Groq is configured
        api_key = llm_config.get("api_key", "")
        if not api_key or api_key == "${GROQ_API_KEY}":
            self.logger.error("Groq API Key is not configured.")
            return None
```

- [ ] **Step 2: Commit**
```bash
git add core/base_processor.py
git commit -m "feat: allow multiple API keys in base_processor validation"
```

### Task 3: Verification and Documentation

- [ ] **Step 1: Add a test case for rotation**
Create `tests/test_key_rotation.py` to mock multiple 429 errors and verify key switching.

- [ ] **Step 2: Update `.env.example`**
Add instructions on how to use multiple keys.

- [ ] **Step 3: Commit**
```bash
git add tests/test_key_rotation.py .env.example
git commit -m "test: verify key rotation and update documentation"
```
