"""The single Streamlit boundary for sanitized command results."""

from __future__ import annotations

import streamlit as st

from ui._lib.contracts import UiResult


def render_result(result: UiResult) -> None:
    """Render a result that was sanitized before it entered the UI."""
    st.code(result.stdout or "(no output)")
    if result.exit_code != 0:
        st.error(result.stderr or f"Command exited with code {result.exit_code}")
    else:
        st.success(f"Command completed with exit code {result.exit_code}")
