"""Reports and manifests page: browse and render permitted artifacts safely."""

from __future__ import annotations

import streamlit as st

from ui._lib.docs import doc_help

st.header("Reports and manifests")
st.caption(
    "Stored reports and manifests are rendered only in redacted form.",
    help=doc_help("reports.browse"),
)
st.info(
    "Stored reports and manifests are unavailable until typed read models are introduced.",
    icon=":material/description:",
)
