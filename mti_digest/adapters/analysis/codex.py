"""Codex analysis adapter; stage details stay outside application services."""

from mti_digest.codex import CodexRunner


class CodexAnalysisAdapter(CodexRunner):
    """Named adapter boundary for the configured Codex analyzer."""
