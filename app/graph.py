"""The LangGraph workflow.

intake -> extract (LLM agent) -> validate (rules agent) -> supervisor route
    auto_approve  -> post_to_erp
    human_review  -> [interrupt: wait for approver] -> post_to_erp | reject_invoice
    reject        -> reject_invoice
"""

from __future__ import annotations

import hashlib
import operator
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app import erp
from app.config import get_settings
from app.extraction import Extractor, get_extractor
from app.models import Invoice, Issue, Route
from app.validation import decide_route, validate


class InvoiceState(TypedDict, total=False):
    workflow_id: str
    source: str
    raw_text: str
    text_sha256: str
    invoice: dict[str, Any]
    vendor_id: int | None
    issues: list[dict[str, Any]]
    route: Route
    review_summary: str
    decision: str  # approved | rejected
    decided_by: str
    comment: str
    erp_ref: str
    status: str  # extracted | pending_approval | approved | rejected | failed
    audit: Annotated[list[dict[str, Any]], operator.add]  # append-only trail


def _event(step: str, **data: Any) -> list[dict[str, Any]]:
    return [{"at": datetime.now(UTC).isoformat(timespec="seconds"), "step": step, **data}]


def summarize(inv: Invoice, issues: list[Issue], route: Route) -> str:
    lines = [f"{inv.vendor_name} invoice {inv.invoice_number}: PHP {inv.total:,.2f} (PO {inv.po_number or 'none'})."]
    if issues:
        lines += [f"- [{i.severity}] {i.message}" for i in issues]
    else:
        lines.append("- All checks passed.")
    limit = get_settings().auto_approve_limit_php
    if route == "human_review" and inv.total > limit:
        lines.append(f"- Above the PHP {limit:,.0f} auto-approval limit.")
    lines.append(f"Recommended route: {route.replace('_', ' ')}.")
    return "\n".join(lines)


def build_graph(extractor: Extractor | None = None, checkpointer=None):
    extractor = extractor or get_extractor()

    def intake(state: InvoiceState) -> InvoiceState:
        text = state["raw_text"].strip()
        return {"raw_text": text, "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "audit": _event("intake", source=state.get("source", "api"), chars=len(text))}  # fmt: skip

    def extract(state: InvoiceState) -> InvoiceState:
        try:
            inv = extractor.extract(state["raw_text"])
        except Exception as e:  # noqa: BLE001 - surface any model/parse failure to a human
            return {"status": "failed", "route": "human_review", "issues": [
                Issue(code="EXTRACTION_FAILED", severity="warning", message=str(e)[:300]).model_dump()],
                "audit": _event("extract", ok=False, error=str(e)[:200])}  # fmt: skip
        return {"invoice": inv.model_dump(mode="json"), "status": "extracted",
                "audit": _event("extract", ok=True, invoice_number=inv.invoice_number, total=inv.total)}  # fmt: skip

    def check(state: InvoiceState) -> InvoiceState:
        if "invoice" not in state:
            return {"review_summary": "Extraction failed; please review the original document."}
        inv = Invoice.model_validate(state["invoice"])
        issues, vendor_id = validate(inv)
        route = decide_route(inv, issues)
        return {"issues": [i.model_dump() for i in issues], "vendor_id": vendor_id, "route": route,
                "review_summary": summarize(inv, issues, route),
                "audit": _event("validate", issues=[i.code for i in issues], route=route)}  # fmt: skip

    def human_review(state: InvoiceState) -> InvoiceState:
        # Pauses the graph. State is checkpointed; the API resumes it with Command(resume={...}).
        answer = interrupt({"workflow_id": state["workflow_id"], "summary": state.get("review_summary", ""),
                            "invoice": state.get("invoice"), "issues": state.get("issues", [])})  # fmt: skip
        decision = "approved" if str(answer.get("decision", "")).lower() in {"approve", "approved"} else "rejected"
        return {"decision": decision, "decided_by": answer.get("approver", "unknown"),
                "comment": answer.get("comment", ""),
                "audit": _event("human_review", decision=decision, by=answer.get("approver", "unknown"))}  # fmt: skip

    def auto_approve(state: InvoiceState) -> InvoiceState:
        return {"decision": "approved", "decided_by": "auto-policy",
                "comment": f"Auto-approved: clean and under PHP {get_settings().auto_approve_limit_php:,.0f}.",
                "audit": _event("auto_approve")}  # fmt: skip

    def post_to_erp(state: InvoiceState) -> InvoiceState:
        inv = Invoice.model_validate(state["invoice"])
        ref = erp.record_invoice(state["workflow_id"], inv, state.get("vendor_id"), "approved",
                                 state.get("decided_by"), state.get("comment", ""))  # fmt: skip
        return {"erp_ref": ref, "status": "approved", "audit": _event("post_to_erp", erp_ref=ref)}

    def reject_invoice(state: InvoiceState) -> InvoiceState:
        reasons = [i["message"] for i in state.get("issues", []) if i["severity"] == "error"]
        note = state.get("comment") or "; ".join(reasons) or "Rejected"
        ref = ""
        if "invoice" in state:
            ref = erp.record_invoice(state["workflow_id"], Invoice.model_validate(state["invoice"]),
                                     state.get("vendor_id"), "rejected", state.get("decided_by") or "auto-policy", note)  # fmt: skip
        return {"status": "rejected", "decision": "rejected", "erp_ref": ref, "comment": note,
                "audit": _event("reject", reason=note[:200])}  # fmt: skip

    g = StateGraph(InvoiceState)
    for name, fn in [("intake", intake), ("extract", extract), ("validate", check), ("human_review", human_review),
                     ("auto_approve", auto_approve), ("post_to_erp", post_to_erp), ("reject_invoice", reject_invoice)]:  # fmt: skip
        g.add_node(name, fn)
    g.add_edge(START, "intake")
    g.add_edge("intake", "extract")
    g.add_edge("extract", "validate")
    g.add_conditional_edges("validate", lambda s: s["route"],
                            {"auto_approve": "auto_approve", "human_review": "human_review", "reject": "reject_invoice"})  # fmt: skip
    g.add_conditional_edges("human_review", lambda s: s["decision"],
                            {"approved": "post_to_erp", "rejected": "reject_invoice"})  # fmt: skip
    g.add_edge("auto_approve", "post_to_erp")
    g.add_edge("post_to_erp", END)
    g.add_edge("reject_invoice", END)

    if checkpointer is None:
        path = Path(get_settings().checkpoint_db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        checkpointer = SqliteSaver(sqlite3.connect(path, check_same_thread=False))
    return g.compile(checkpointer=checkpointer)
