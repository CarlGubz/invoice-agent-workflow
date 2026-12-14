"""FastAPI service: submit invoices, review the approval inbox, approve/reject, see ERP postings."""

from __future__ import annotations

import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from langgraph.types import Command
from pydantic import BaseModel, Field

from app import erp
from app.graph import build_graph

STATIC = Path(__file__).with_name("static")
_lock = threading.Lock()  # SQLite checkpointer: serialize graph runs in this demo
graph = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global graph
    erp.init_erp()
    graph = build_graph()
    yield


app = FastAPI(title="Invoice Agent Workflow", version="1.0.0", lifespan=lifespan)


class Decision(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    approver: str = Field(min_length=2, max_length=100)
    comment: str = ""


def _cfg(workflow_id: str) -> dict:
    return {"configurable": {"thread_id": workflow_id}}


def _view(workflow_id: str) -> dict:
    snap = graph.get_state(_cfg(workflow_id))
    if not snap.values:
        raise HTTPException(404, "workflow not found")
    v = dict(snap.values)
    v.pop("raw_text", None)
    v["waiting_for"] = list(snap.next)
    if snap.interrupts:
        v["status"] = "pending_approval"
    return v


def _workflow_ids() -> list[str]:
    """Every workflow in the checkpoint store, so the inbox survives restarts."""
    seen: dict[str, None] = {}
    for cp in graph.checkpointer.list(None):
        seen.setdefault(cp.config["configurable"]["thread_id"], None)
    return list(seen)


def run_invoice(text: str, source: str = "api") -> dict:
    workflow_id = str(uuid.uuid4())
    with _lock:
        graph.invoke({"workflow_id": workflow_id, "raw_text": text, "source": source}, _cfg(workflow_id))
        return _view(workflow_id)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/invoices")
async def submit_invoice(file: UploadFile | None = None, text: str | None = Form(None)):
    if file is not None:
        raw = await file.read()
        if (file.filename or "").lower().endswith(".pdf"):
            import io

            from pypdf import PdfReader

            content = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages)
        else:
            content = raw.decode("utf-8", errors="replace")
        source = file.filename or "upload"
    elif text:
        content, source = text, "form"
    else:
        raise HTTPException(400, "Send a file or a 'text' form field.")
    return run_invoice(content, source)


@app.get("/invoices/{workflow_id}")
def get_invoice(workflow_id: str):
    return _view(workflow_id)


@app.get("/approvals")
def pending_approvals():
    pending = []
    for wid in _workflow_ids():
        snap = graph.get_state(_cfg(wid))
        if snap.interrupts:
            pending.append({"workflow_id": wid, **snap.interrupts[0].value})
    return pending


@app.post("/approvals/{workflow_id}")
def decide(workflow_id: str, body: Decision):
    snap = graph.get_state(_cfg(workflow_id))
    if not snap.interrupts:
        raise HTTPException(409, "This workflow is not waiting for approval.")
    with _lock:
        graph.invoke(Command(resume=body.model_dump()), _cfg(workflow_id))
    return _view(workflow_id)


@app.get("/erp/invoices")
def erp_invoices():
    return erp.list_invoices()


@app.get("/")
def inbox():
    return FileResponse(STATIC / "inbox.html")
