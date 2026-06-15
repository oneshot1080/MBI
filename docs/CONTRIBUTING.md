# Contributing Guide

## Development Setup

### Prerequisites
- Python 3.12+
- `uv` (recommended) or `pip`
- `git`, `curl`, `build-essential` (for compiling llama.cpp)

### Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com/YourUsername/simple_osint.git
   cd simple_osint
   ```

2. **Run the installer (Ubuntu/WSL):**
   ```bash
   ./install.sh
   ```
   *Note: This script will configure systemd, install dependencies, compile llama.cpp, and download the LLM model.*

3. **Manual Setup (Optional):**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install telethon aiofiles python-dotenv requests
   ```

### Environment Variables

Copy `.env.example` to `.env` and fill in the following values:

| Variable | Required | Description |
|----------|----------|-------------|
| `TG_API_ID` | Yes | Telegram API ID from my.telegram.org |
| `TG_API_HASH` | Yes | Telegram API Hash from my.telegram.org |
| `TG_BOT_TOKEN` | Yes | Main bot token from @BotFather |
| `TG_AUDIT_BOT_TOKEN` | Yes | Audit bot token from @BotFather |
| `TG_USER_ID` | Yes | Your Telegram User ID for administrative tasks |

### Available Scripts & Commands

| Command | Description |
|---------|-------------|
| `python main.py` | Start the main OSINT monitoring system |
| `./health_check.sh` | Check health of llama_server and simple_osint services |
| `pytest` | Run the test suite |
| `sudo systemctl start simple_osint` | Start the system service |
| `sudo systemctl restart llama_server` | Restart the LLM server service |

### Testing

We use `pytest` for testing.

```bash
# Run all tests
pytest

# Run tests with specific markers or names
pytest tests/test_state_manager.py
```

### Code Style
- Use Type Hints for all new Python code.
- Follow existing patterns in the codebase (e.g., BaseProcessor inheritance).
- Use `asyncio` for non-blocking operations.
- Ensure all new features have corresponding tests in the `tests/` directory.
