"""Pytest root configuration and fixtures for MTI/MBI test suite."""

import os

# Disable mandatory web auth in test suite unless explicitly enabled
os.environ.setdefault("MBI_AUTH_ENABLED", "0")
