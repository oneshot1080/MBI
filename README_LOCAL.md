# MBI_local (Windows)

This repository is a manual fallback and development runtime. It has no production remote and never synchronizes state automatically.

## Initial setup

1. Copy `.env.example` to `.env` and set the local Telegram/Codex values.
2. Prepare the six files described in `Setup-Local.ps1 -Help` from a production snapshot.
3. Run `powershell -ExecutionPolicy Bypass -File .\Setup-Local.ps1 -Snapshot D:\MBI_SNAPSHOT`.
4. Run `uv run start.py`, then open <http://127.0.0.1:8501>.

The snapshot must use this layout:

```text
D:\MBI_SNAPSHOT\
  mti\mti-state.sqlite
  mti\telegram.session
  sni\sni-state.sqlite
  sni\telegram.session
  x-mti-news\state.sqlite
  x-mti-news\telegram.session
```

## Operating rules

- Use Operations to run a profile manually. Telegram delivery remains enabled.
- Never copy `data`, `secrets`, `.env`, reports, or `.git` from `D:\MTI` using the update script.
- Before `Update-From-MTI.ps1`, commit or discard local source experiments. The script refuses a dirty local repository.

## Updating local source

Commit or discard local source changes first, then run `powershell -ExecutionPolicy Bypass -File .\Update-From-MTI.ps1`. It copies source/config only, preserving each profile's local `runtime.toml` and `providers.toml`. It never deletes files and never copies `data`, `secrets`, `.env`, `.git`, reports, or `.venv`.

## Recovery use

When production is unavailable, start this Console and run `run-dry` for the profile first. If the result is correct, run `run`; its publisher sends Telegram using the local `.env`. Local and production checkpoints do not reconcile automatically when production returns.
