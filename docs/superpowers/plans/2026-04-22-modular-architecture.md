# Modular Architecture & MTI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor the MB-SOC system into a modular, channel-agnostic architecture and implement the MTI module using a shared logic base.

**Architecture:** A generic worker pool will process messages from a unified Redis `work_queue`. The orchestrator will route messages based on `channel_id` to modules defined in `config.json`. Each module will inherit from a `BaseProcessor` to minimize code duplication.

**Tech Stack:** Python 3.12, Redis, Telethon, aiohttp.

---

### Task 1: Core Refactoring - LLM Engine & Base Processor

**Files:**
- Create: `core/llm_engine.py` (Migrated from `SNI/core/llm_engine.py`)
- Create: `core/base_processor.py`
- Modify: `core/__init__.py`

- [ ] **Step 1: Create `core/llm_engine.py`**
Extract the `analyze_message` and validation logic from `SNI/core/llm_engine.py` into `core/llm_engine.py`. Ensure imports are corrected to relative or absolute root.

- [ ] **Step 2: Create `core/base_processor.py`**
Implement the `BaseProcessor` class to handle common tasks: Redis interaction, caching, and result formatting.

```python
import json
import redis
import time
import asyncio
from core.config_loader import load_config, save_config, load_cache, save_cache
from core.llm_engine import analyze_message
from utils.helpers import generate_case_id
from utils.logger import get_logger

class BaseProcessor:
    def __init__(self, module_name):
        self.module_name = module_name
        self.logger = get_logger(f"modules.{module_name}")
        self.config = load_config()
        self.r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
        self.results_queue = f"{module_name}_results"

    async def run_analysis(self, text, system_prompt):
        # Implementation using core.llm_engine.analyze_message
        pass

    async def process(self, message_data):
        # Standard workflow: analyze -> check cache -> push result
        pass
```

- [ ] **Step 3: Commit**
```bash
git add core/llm_engine.py core/base_processor.py
git commit -m "refactor: move llm_engine to core and add base_processor"
```

---

### Task 2: Module Migration - SNI & MTI

**Files:**
- Create: `modules/sni/config.py`
- Create: `modules/sni/processor.py`
- Create: `modules/mti/config.py`
- Create: `modules/mti/processor.py`

- [ ] **Step 1: Define Module Configs**
Move the `system_prompt` from `SNI/core/llm_engine.py` into `modules/sni/config.py`. Clone it into `modules/mti/config.py` (placeholders for now).

- [ ] **Step 2: Implement SNI & MTI Processors**
Inherit from `BaseProcessor` and override specific behaviors if needed.

- [ ] **Step 3: Commit**
```bash
git add modules/
git commit -m "feat: implement modular SNI and MTI processors"
```

---

### Task 3: Configuration & Orchestration Update

**Files:**
- Modify: `config.json`
- Modify: `orchestration.py`

- [ ] **Step 1: Update `config.json` schema**
Add `channels` mapping and `modules` configuration.

- [ ] **Step 2: Refactor `orchestration.py`**
Update the routing logic to use the new `channels` mapping and push to a unified `work_queue`.

- [ ] **Step 3: Commit**
```bash
git add config.json orchestration.py
git commit -m "refactor: update orchestration for modular routing"
```

---

### Task 4: Generic Worker Pool

**Files:**
- Create: `worker.py`

- [ ] **Step 1: Implement `worker.py`**
Create a script that pops from `work_queue`, dynamically imports the module processor, and runs it.

- [ ] **Step 2: Commit**
```bash
git add worker.py
git commit -m "feat: add generic worker pool"
```

---

### Task 5: Verification & Cleanup

- [ ] **Step 1: Run verification tests**
Simulate messages for both SNI and MTI channels and verify routing/processing.

- [ ] **Step 2: Cleanup old SNI directory**
Remove or move `SNI/` to a legacy folder once everything is verified.
