# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

MB-SOC is an asynchronous OSINT (Open Source Intelligence) monitoring system that reads Telegram messages from multiple channels, uses LLM analysis to process them, and sends alerts based on severity scores. The system is designed with a modular architecture to easily add new monitoring channels and analysis modules.

### Core Functionality

- **Message Flow**: Telegram Listener → Orchestration → Worker Pool (Module Processors) → Alert Queue → Notification
- **Analysis Pipeline**: Each message goes through filtering, translation (English → Vietnamese), LLM analysis, duplicate detection, and severity scoring
- **Multi-Module Support**: Currently supports SNI (Service Intelligence) and MTI (Threat Intelligence) modules
- **Dynamic Configuration**: Channels and modules are mapped in config.json, allowing easy addition of new monitoring sources

## Architecture Overview

### Message Processing Pipeline

```
Telegram Channels → Listener → Raw Queue → Orchestration → Work Queue → Workers → Alert Queue → Notification → User
```

### Key Components

- **`listenner.py`**: Listens to Telegram channels using Telethon, pushes raw messages to `raw_queue`
- **`orchestration.py`**: Routes messages from `raw_queue` to `work_queue` based on channel-to-module mapping from config
- **`worker.py`**: Worker pool that dynamically loads processors from `modules/` directory, handles concurrent message processing
- **`notification.py`**: Formats and sends alerts from `alert_queue` to Telegram bot
- **`modules/`**: Modular processors (SNI, MTI) that extend `core.base_processor.BaseProcessor`
- **`core/`**: Core logic including LLM engine, base processor class, and configuration management
- **`utils/`**: Helpers for logging, translation, and alert formatting

### Base Processor Workflow

All modules extend `BaseProcessor` which implements a standardized workflow:
1. **Content Filtering**: Skip recap/summary posts immediately
2. **Translation**: Auto-translate English content to Vietnamese
3. **LLM Analysis**: Process through configured LLM endpoint with module-specific prompts
4. **Relevance Check**: Filter out unrelated messages
5. **Duplicate Detection**: Check `processed_cases.json` cache (12-hour TTL)
6. **Dynamic Topic Updates**: Auto-add new topics to config.json when discovered
7. **Severity Threshold**: Only alert if score >= module threshold (default 6)

## Notification System

The notification system sends simplified alerts containing only severity score and LLM JSON response, preceded by the original message content. This provides users with complete context (original content + analysis) in a clean, readable format.

### Message Format
1. **First Message**: Original message content from monitored channel (truncated at 4096 chars if needed)
2. **Second Message**: Simplified alert with `⚠️ Severity Score: X/10` and full LLM JSON analysis

### Incident Identification (Deduplication)
The system uses a robust hashing mechanism (`generate_robust_case_id`) to uniquely identify incidents and prevent duplicate alerts. The hash is based on "Canonical" fields:
- **Vulnerability**: CVE ID (primary) or affected products + vulnerability type.
- **Malware**: Malware names (sorted) + threat actors (sorted).
- **Data Leak**: Leaked organization name + threat actors (sorted).
- **Patch**: Vendor name + normalized sub-topic.
- **SNI**: Affected entities (sorted) + normalized sub-topic.

Fields are normalized (lowercase, alphanumeric only) before hashing to ensure stability against LLM probabilistic variations.

### Error Handling
- Original message failures are logged as warnings, alert still sent
- Alert failures are logged as critical errors
- Empty/missing content is handled gracefully
- Long messages are truncated to Telegram API limits

## Development Commands

### Running the System

```bash
# Start Redis server (required)
redis-server

# Run the complete system (starts all components)
python main.py

# Run individual components (for debugging)
python listenner.py
python orchestration.py
python worker.py
python notification.py
```

### Testing

```bash
# Run all tests
pytest

# Run specific test file
pytest tests/test_modular_init.py

# Run with async support
pytest tests/test_modular_init.py -v
```

### Telegram Setup

```bash
# Check channel accessibility and login
python check_channels.py
```

### Dependencies

```bash
# Install dependencies
pip install -e .

# Or using uv (preferred for faster dependency resolution)
uv sync
```

## Configuration Management

### Primary Configuration (`config.json`)

Key sections:
- **`telegram`**: API credentials (api_id, api_hash, bot_token, my_user_id)
- **`channels`**: Maps channel IDs to modules (e.g., "-1002650089296": {"module": "sni"})
- **`modules`**: Module-specific settings (severity_threshold)
- **`llama_server`**: LLM endpoint configuration
- **`monitored_topics`**: Dynamic topic tracking for each module

### Adding New Channels

1. Get channel ID using Telegram client tools or `check_channels.py`
2. Add to `config.json` under `channels`:
   ```json
   "-100CHANNELID": {
     "module": "module_name",
     "name": "Channel Description"
   }
   ```

### Adding New Modules

1. Create module directory under `modules/` (e.g., `modules/newmodule/`)
2. Create `processor.py` extending `BaseProcessor`:
   ```python
   from core.base_processor import BaseProcessor
   from modules.newmodule.config import SYSTEM_PROMPT, NEW_SCHEMA
   
   class NewProcessor(BaseProcessor):
       def __init__(self):
           super().__init__("NEWMODULE")
   
       async def run(self, text):
           return await self.run_analysis(text, SYSTEM_PROMPT, NEW_SCHEMA)
   ```
3. Create `config.py` with module-specific schema and system prompt
4. Add module to `config.json` under `modules` and `monitored_topics`
5. Update channel mapping to use the new module

## Key Development Patterns

### LLM Analysis Integration

- Modules must define `SYSTEM_PROMPT` with analysis rules and `SCHEMA` for validation
- System prompts support `{topics_context}` placeholder for dynamic topic injection
- Severity scoring (1-10) determines alert priority
- Translation step happens before LLM analysis

### Cache and Duplicate Handling

- Duplicate detection uses 12-hour TTL via `processed_cases.json`
- Case IDs generated from main_topic, sub_topic, and affected_entities
- Updates to monitored topics are persisted to `config.json` dynamically

### Logging and Debugging

- All components use `utils.logger.get_logger()` for consistent logging
- Logs go to both console and `app.log` (rotating, 5MB max)
- Module-specific logs stored in `logs/module_name_*.jsonl` files

### Error Handling

- Failed messages logged to `skipped_log.jsonl` with reasons
- LLM analysis failures are non-blocking (logged and continue)
- Translation failures fall back to original text

## Important Notes

- **Redis Required**: System requires Redis server running for queue management
- **Telegram Permissions**: Requires both User API access (listener) and Bot token (notification)
- **UTF-8 Encoding**: All files and configurations must use UTF-8 encoding
- **Session Files**: Telegram sessions stored as `user_session.session` and `bot_session.session`
- **Language**: System operates primarily in Vietnamese (UI, logs, analysis) but processes multilingual content

## File Structure Highlights

```
MB_SOC/
├── core/
│   ├── base_processor.py     # Abstract workflow for all modules
│   ├── llm_engine.py         # LLM API integration with validation
│   └── config_loader.py      # Config management with env var support
├── modules/
│   ├── sni/                  # Service Intelligence module
│   └── mti/                  # Threat Intelligence module
├── utils/
│   ├── helpers.py            # Alert formatting, case ID generation
│   ├── translation.py        # Multi-language translation
│   └── logger.py             # Logging configuration
├── logs/                     # Runtime logs and processing results
├── main.py                   # Main entry point (orchestrates all components)
├── config.json              # Primary configuration
└── processed_cases.json     # Duplicate detection cache
```