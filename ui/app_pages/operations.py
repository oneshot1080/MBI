"""Operations page backed only by the closed admin registry."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from ui._lib import operations as operations_lib
from ui._lib.contracts import UiResult
from ui._lib.docs import doc_help
from ui._lib.output import render_result

_CHECKOUT = Path(__file__).resolve().parents[2]

st.header("Operations")
st.caption("Select one approved operation and review its fixed impact before execution.")

operation_key = st.radio(
    "Operation",
    operations_lib.operation_keys(operations_lib.OperationArea.OPERATIONS),
    format_func=lambda key: operations_lib.operation_spec(key).label,
    help=doc_help("operations.select"),
)
spec = operations_lib.operation_spec(operation_key)

with st.container(border=True):
    if spec.risk is operations_lib.OperationRisk.READ_ONLY:
        st.caption("Risk: read-only")
    elif spec.risk is operations_lib.OperationRisk.EXTERNAL_DELIVERY:
        st.caption("Risk: external delivery")
    elif spec.risk is operations_lib.OperationRisk.LOCAL_ARTIFACT:
        st.caption("Risk: local artifact")
    else:
        st.caption("Risk: checkpoint change")
    st.write(spec.impact)
    st.text(" ".join(spec.argv))
    confirmed = True
    if spec.confirmation_required:
        confirmed = st.checkbox(
            "I confirm the displayed operation impact",
            value=False,
            key=f"operation_confirm_{spec.key}",
            help=doc_help("operations.confirm"),
        )
    submitted = st.button(
        "Run selected operation",
        icon=":material/play_arrow:",
        key="operation_run",
        help=doc_help("operations.run"),
    )

if submitted:
    if spec.confirmation_required and not confirmed:
        st.warning("Confirmation is required for this operation.")
    else:
        with st.spinner("Running approved operation..."):
            try:
                result = operations_lib.execute_registered_operation(
                    _CHECKOUT, spec.key, confirmed=confirmed
                )
            except Exception:
                result = UiResult(spec.result_operation, succeeded=False)
            render_result(result)
