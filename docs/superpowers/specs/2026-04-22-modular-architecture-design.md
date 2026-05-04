# MB-SOC Modular Architecture & MTI Implementation Spec

## Background & Motivation
The MB-SOC system needs to scale to support multiple intelligence modules (SNI, MTI, etc.) and numerous Telegram channels. The current architecture requires manual process management for each module. We need a modular design where channels can be easily added, and a pool of generic workers can process messages for any module using a standardized interface.

## Scope & Impact
- Refactor the directory structure to centralize shared logic.
- Implement a `BaseProcessor` to minimize code duplication between modules.
- Implement `MTI` module using the new base logic.
- Update `config.json` to manage channel-to-module mapping.
- Refactor `orchestration.py` and workers to use a "Generic Worker Pool" model.
- Impact: Increases system flexibility and reduces the overhead of adding new monitoring targets.

## Proposed Solution

### 1. Standardized Directory Structure
Move logic into a `modules/` package and create a `core/` package for shared processing logic.
```
MB_SOC/
├── modules/
│   ├── sni/
│   │   ├── __init__.py
│   │   ├── config.py       # Module-specific prompts/rules
│   │   └── processor.py    # Implementation of BaseProcessor
│   ├── mti/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   └── processor.py
├── core/
│   ├── base_processor.py   # Abstract base class / Shared logic
│   ├── llm_engine.py       # Shared LLM API interaction
│   └── config_loader.py
├── worker.py               # Generic worker script
└── orchestration.py        # Updated router
```

### 2. Configuration Schema (`config.json`)
```json
{
  "channels": {
    "-1002650089296": { "module": "sni", "name": "MB Service" },
    "-100XXXXXXXXXX": { "module": "mti", "name": "Market Intelligence" }
  },
  "modules": {
    "sni": { "severity_threshold": 6 },
    "mti": { "severity_threshold": 7 }
  }
}
```

### 3. Data Flow
1. **`listenner.py`**: Pushes raw message + `channel_id` to Redis `raw_messages`.
2. **`orchestration.py`**: 
   - Looks up `channel_id` in `config.channels`.
   - Attaches `module_name` to the message.
   - Pushes to a unified `work_queue`.
3. **`worker.py` (Generic Pool)**:
   - Pops from `work_queue`.
   - Dynamically loads `modules.{module_name}.processor`.
   - Calls the processor's `run()` method (which uses shared `core/` logic).
   - Pushes results to `alerts_queue`.
4. **`notification.py`**: Sends alerts as before.

## Implementation Plan

### Phase 1: Core Refactoring
- Create `core/base_processor.py` containing the shared LLM execution, caching, and scoring logic.
- Extract common LLM interaction code into a more generic `core/llm_engine.py`.

### Phase 2: Module Migration (SNI & MTI)
- Create `modules/sni/` and `modules/mti/`.
- Implement `processor.py` for both, inheriting from `BaseProcessor`.
- Define module-specific `system_prompt` and `scoring_rules` in their respective `config.py` or as class attributes.

### Phase 3: Infrastructure Updates
- Update `config.json` with the new `channels` mapping.
- Update `orchestration.py` to route based on the new mapping.
- Create `worker.py` to replace module-specific `main.py` files.

## Verification
- Add a dummy channel mapping to `config.json`.
- Send messages to both SNI and MTI channels.
- Verify that a single pool of workers processes both correctly using their specific module logic.
- Verify that alerts are formatted correctly for each module.

## Migration & Rollback
- The old `SNI/` directory will be kept as a backup during the transition.
- New components will be tested in parallel with the old system where possible.
