# OpenOSINT Codex Telegram Agent

## Goal

Provide a Telegram-only, on-demand OSINT agent where Codex is the sole planner
and analyst, while a small rootless Podman worker executes OpenOSINT search
tools.

## Components

- `openosint-agent`: a systemd service that accepts Telegram updates only from
  `TELEGRAM_ALLOWED_CHAT_ID`, sends progress, invokes Codex, executes approved
  tool actions, and sends a concise result plus a Markdown attachment.
- `openosint-worker`: a forked, ARM64 Podman image containing only OpenOSINT
  tool adapters, their required dependencies/binaries, and a structured JSON
  command interface.
- Codex CLI runs on the host using its existing service account and decides
  tool selection, ordering, evidence assessment, and final report content.

## Removed upstream functionality

The worker excludes the Web UI, REPL, MCP server, OpenOSINT agent loop, all AI
providers, Ollama integration, chat/session UI assets, and PDF generation.
It retains every public-information search tool and only dependencies required
by those tools.

## Data flow and safety

Each request runs only after an authorized Telegram chat sends it. The
controller asks Codex for schema-validated tool actions, runs those actions in
the rootless worker with per-tool timeouts and output limits, then gives the
evidence to Codex for the final Markdown report. API keys are separate secrets;
the Web UI exposes no port. The service has no schedule or background scans.

## Acceptance

An authorized Telegram request receives an acknowledgement, a final summary,
and a Markdown report. Unauthorized chats cause no tool execution. The worker
image contains no Web/REPL/MCP/AI-provider runtime dependencies and runs on the
server's ARM64 architecture.
