"""Documentation and contextual help page for MBI administration."""

from __future__ import annotations

import streamlit as st

from ui._lib.docs import DOCS, doc_help, docs_for, search_docs

st.header("Documentation")
st.caption(
    "Curated operator onboarding and handbook reference for MBI Multi-Channel Intelligence Platform."
)

st.markdown(
    "### Operational Handbook\n"
    "Welcome to the MBI administration console documentation. "
    "Every displayed parameter and action in this console links to versioned handbook instructions.\n\n"
    "- **Checkpoint**: Checkpoint is the latest durably recorded source position in `state.json`.\n"
    "- **Operating Mode**: System runs in `triggered` (periodic batch) or `realtime` (streaming).\n"
    "- **Safe Operations**: Administrative commands and maintenance scripts have fixed risk profiles and audit trails."
)

topic_keys = list(DOCS.keys())
selected_topic = st.selectbox(
    "Documentation topic",
    topic_keys,
    index=0,
    help=doc_help("docs.topic"),
    key="docs_topic_selector",
)

entry = docs_for(selected_topic)
with st.container(border=True):
    st.subheader("Topic reference")
    st.markdown(f"**Topic:** `{selected_topic}`")
    st.markdown(f"**Summary:** {entry.summary}")
    if entry.explanation:
        st.markdown(f"**Giải thích:** {entry.explanation}")
    if entry.valid_values:
        st.write(f"**Valid values:** `{entry.valid_values}`")
    if entry.impact:
        st.write(f"**Impact:** {entry.impact}")
    if entry.prerequisites:
        st.write(f"**Prerequisites:** {entry.prerequisites}")
    st.info("Authoritative handbook reference:")
    st.write(f"`{entry.path}` — *{entry.heading}*")
    if entry.related_views:
        st.write(f"Related views: {', '.join(entry.related_views)}")

st.divider()
st.subheader("Search handbook")
search_query = st.text_input(
    "Search documentation",
    value="",
    placeholder="Search runbook, architecture, or activation docs...",
    help=doc_help("docs.search"),
    key="docs_search_input",
)

if search_query.strip():
    results = search_docs(search_query)
    if results:
        if len(results) > 20:
            st.write(f"Showing first 20 results (out of {len(results)}):")
        else:
            st.write(f"Found {len(results)} matching line(s):")
        for res in results[:20]:
            with st.container(border=True):
                st.write(f"`{res.path}` (line {res.line_number}) — *{res.heading}*")
                st.text(res.snippet)
    else:
        st.warning("No matching documentation found.")
