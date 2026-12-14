"""Graph-level tests: every route, human-in-the-loop resume, duplicates, restart durability, and the API."""

import uuid

from fastapi.testclient import TestClient
from langgraph.types import Command

from app import erp
from app.graph import build_graph


def run(graph, text):
    wid = str(uuid.uuid4())
    cfg = {"configurable": {"thread_id": wid}}
    return wid, cfg, graph.invoke({"workflow_id": wid, "raw_text": text}, cfg)


def test_auto_approve_posts_to_erp(sample):
    _, _, out = run(build_graph(), sample("01-small-clean.txt"))
    assert out["status"] == "approved" and out["decided_by"] == "auto-policy"
    assert [e["step"] for e in out["audit"]] == ["intake", "extract", "validate", "auto_approve", "post_to_erp"]
    assert erp.list_invoices()[0]["status"] == "approved"


def test_human_approval_resumes_and_posts(sample):
    graph = build_graph()
    _, cfg, out = run(graph, sample("02-large-needs-approval.txt"))
    assert "__interrupt__" in out and graph.get_state(cfg).next == ("human_review",)
    assert erp.list_invoices() == []  # nothing posted while waiting
    out = graph.invoke(Command(resume={"decision": "approve", "approver": "Maria (Finance)"}), cfg)
    assert out["status"] == "approved" and out["decided_by"] == "Maria (Finance)"
    assert erp.list_invoices()[0]["approved_by"] == "Maria (Finance)"


def test_human_rejection(sample):
    graph = build_graph()
    _, cfg, _ = run(graph, sample("03-math-error.txt"))
    out = graph.invoke(
        Command(resume={"decision": "reject", "approver": "Jun", "comment": "Ask vendor to fix line 2"}), cfg
    )
    assert out["status"] == "rejected" and erp.list_invoices()[0]["note"] == "Ask vendor to fix line 2"


def test_unknown_vendor_auto_rejected(sample):
    _, _, out = run(build_graph(), sample("04-unknown-vendor.txt"))
    assert out["status"] == "rejected" and "not in the vendor master" in out["comment"]


def test_duplicate_invoice_is_rejected(sample):
    graph = build_graph()
    run(graph, sample("01-small-clean.txt"))
    _, _, second = run(graph, sample("01-small-clean.txt"))
    assert second["status"] == "rejected" and "already approved" in second["comment"]


def test_pending_approval_survives_restart(sample):
    _, cfg, _ = run(build_graph(), sample("02-large-needs-approval.txt"))
    fresh = build_graph()  # new process, same SQLite checkpoint file
    assert fresh.get_state(cfg).interrupts
    out = fresh.invoke(Command(resume={"decision": "approve", "approver": "After restart"}), cfg)
    assert out["status"] == "approved"


def test_extraction_failure_goes_to_human(sample):
    class Broken:
        def extract(self, text):
            raise ValueError("model returned invalid JSON")

    graph = build_graph(extractor=Broken())
    _, _cfg, out = run(graph, sample("01-small-clean.txt"))
    assert "__interrupt__" in out and out["issues"][0]["code"] == "EXTRACTION_FAILED"


def test_api_end_to_end(sample):
    from app.main import app

    with TestClient(app) as client:
        clean = client.post("/invoices", files={"file": ("a.txt", sample("01-small-clean.txt"), "text/plain")}).json()
        assert clean["status"] == "approved"
        big = client.post("/invoices", data={"text": sample("02-large-needs-approval.txt")}).json()
        assert big["status"] == "pending_approval"
        pending = client.get("/approvals").json()
        assert [p["workflow_id"] for p in pending] == [big["workflow_id"]]
        done = client.post(f"/approvals/{big['workflow_id']}", json={"decision": "approve", "approver": "Ana"}).json()
        assert done["status"] == "approved"
        again = client.post(f"/approvals/{big['workflow_id']}", json={"decision": "approve", "approver": "Ana"})
        assert again.status_code == 409
        assert len(client.get("/erp/invoices").json()) == 2
        assert client.post("/invoices").status_code == 400
        assert client.get("/").status_code == 200
