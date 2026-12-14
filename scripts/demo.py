"""Run every sample invoice through the workflow and print what happened.

python -m scripts.demo            # pending invoices stay waiting in the inbox
python -m scripts.demo --approve  # also approve anything waiting, as 'Demo Approver'
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

from langgraph.types import Command

from app import erp
from app.graph import build_graph

SAMPLES = Path(__file__).resolve().parent.parent / "sample_invoices"


def main(approve: bool) -> None:
    erp.init_erp()
    graph = build_graph()
    for f in sorted(SAMPLES.glob("*.txt")):
        wid = str(uuid.uuid4())
        cfg = {"configurable": {"thread_id": wid}}
        result = graph.invoke({"workflow_id": wid, "raw_text": f.read_text(), "source": f.name}, cfg)
        waiting = bool(result.get("__interrupt__"))
        print(f"\n=== {f.name} ===")
        print(result.get("review_summary", ""))
        if waiting and approve:
            result = graph.invoke(Command(resume={"decision": "approve", "approver": "Demo Approver"}), cfg)
            waiting = False
        status = "WAITING FOR APPROVAL" if waiting else result.get("status", "").upper()
        print(f"-> {status} {result.get('erp_ref', '')}")
    print("\nERP postings:")
    for row in erp.list_invoices():
        print(f"  {row['erp_ref']}  {row['status']:<9} {row['vendor'] or 'unknown':<32} PHP {row['total']:>12,.2f}")


if __name__ == "__main__":
    main("--approve" in sys.argv)
