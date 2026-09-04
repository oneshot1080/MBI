"""Maintenance page backed only by fixed registered script vectors."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from ui._lib import operations as operations_lib
from ui._lib.contracts import UiResult
from ui._lib.docs import doc_help
from ui._lib.output import render_result

_CHECKOUT = Path(__file__).resolve().parents[2]

st.header("Maintenance")
st.caption("Select one approved maintenance action and review its fixed impact.")

operation_key = st.radio(
    "Maintenance operation",
    operations_lib.operation_keys(operations_lib.OperationArea.MAINTENANCE),
    format_func=lambda key: operations_lib.operation_spec(key).label,
    help=doc_help("maintenance.select"),
)
spec = operations_lib.operation_spec(operation_key)

with st.container(border=True):
    if spec.risk is operations_lib.OperationRisk.LOCAL_ARTIFACT:
        st.caption("Risk: local artifact")
    else:
        st.caption("Risk: read-only")
    st.write(spec.impact)
    st.text(" ".join(spec.argv))
    confirmed = True
    if spec.confirmation_required:
        confirmed = st.checkbox(
            "I confirm the displayed maintenance impact",
            value=False,
            key=f"maintenance_confirm_{spec.key}",
            help=doc_help("maintenance.confirm"),
        )
    submitted = st.button(
        "Run selected maintenance",
        icon=":material/play_arrow:",
        key="maintenance_run",
        help=doc_help("maintenance.run"),
    )

if submitted:
    if spec.confirmation_required and not confirmed:
        st.warning("Confirmation is required for this maintenance action.")
    else:
        with st.spinner("Running approved maintenance..."):
            try:
                result = operations_lib.execute_registered_operation(
                    _CHECKOUT, spec.key, confirmed=confirmed
                )
            except Exception:
                result = UiResult(spec.result_operation, succeeded=False)
            render_result(result)
