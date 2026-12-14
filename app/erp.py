"""A tiny SQLite 'ERP' so the demo runs anywhere. Swap this module for your real ERP/accounting API
(SAP Business One, NetSuite, QuickBooks, Odoo, Dynamics 365) behind the same functions."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.config import get_settings
from app.models import Invoice

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors (
    id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, tin TEXT, approved INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS purchase_orders (
    po_number TEXT PRIMARY KEY, vendor_id INTEGER NOT NULL REFERENCES vendors(id),
    amount REAL NOT NULL, status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY, erp_ref TEXT UNIQUE NOT NULL, workflow_id TEXT NOT NULL,
    vendor_id INTEGER REFERENCES vendors(id), invoice_number TEXT NOT NULL, po_number TEXT,
    invoice_date TEXT, due_date TEXT, total REAL NOT NULL, status TEXT NOT NULL,
    approved_by TEXT, note TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

SEED_VENDORS = [
    ("Luzon Office Supplies Inc.", "123-456-789-000"),
    ("Visayas Freight Services Corp.", "234-567-890-000"),
    ("Mindanao IT Solutions", "345-678-901-000"),
]
SEED_POS = [
    ("PO-2026-0101", 1, 30_000.0),
    ("PO-2026-0102", 2, 250_000.0),
    ("PO-2026-0103", 3, 120_000.0),
]


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = Path(get_settings().erp_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_erp(seed: bool = True) -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        if seed and not conn.execute("SELECT 1 FROM vendors LIMIT 1").fetchone():
            conn.executemany("INSERT INTO vendors (name, tin) VALUES (?, ?)", SEED_VENDORS)
            conn.executemany("INSERT INTO purchase_orders (po_number, vendor_id, amount) VALUES (?, ?, ?)", SEED_POS)


def find_vendor(name: str, tin: str | None) -> dict | None:
    with connect() as conn:
        row = None
        if tin:
            row = conn.execute("SELECT * FROM vendors WHERE tin = ?", (tin,)).fetchone()
        if row is None:
            row = conn.execute("SELECT * FROM vendors WHERE lower(name) = lower(?)", (name.strip(),)).fetchone()
    return dict(row) if row else None


def get_po(po_number: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """SELECT po.*, coalesce((SELECT sum(total) FROM invoices i
                                      WHERE i.po_number = po.po_number AND i.status = 'approved'), 0) AS invoiced
               FROM purchase_orders po WHERE po_number = ?""",
            (po_number,),
        ).fetchone()
    return dict(row) if row else None


def is_duplicate(vendor_id: int | None, invoice_number: str) -> bool:
    with connect() as conn:
        return (
            conn.execute(
                "SELECT 1 FROM invoices WHERE invoice_number = ? AND vendor_id IS ? AND status = 'approved'",
                (invoice_number, vendor_id),
            ).fetchone()
            is not None
        )


def record_invoice(workflow_id: str, inv: Invoice, vendor_id: int | None, status: str, approved_by: str | None,
                   note: str = "") -> str:  # fmt: skip
    """Write the invoice to the ERP. Idempotent per workflow_id. Returns the ERP reference."""
    erp_ref = f"AP-{workflow_id[:8].upper()}"
    with connect() as conn:
        conn.execute(
            """INSERT INTO invoices (erp_ref, workflow_id, vendor_id, invoice_number, po_number, invoice_date,
                   due_date, total, status, approved_by, note)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(erp_ref) DO UPDATE SET status = excluded.status, approved_by = excluded.approved_by,
                   note = excluded.note""",
            (erp_ref, workflow_id, vendor_id, inv.invoice_number, inv.po_number, str(inv.invoice_date),
             str(inv.due_date) if inv.due_date else None, inv.total, status, approved_by, note),
        )  # fmt: skip
    return erp_ref


def list_invoices() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT i.erp_ref, i.invoice_number, v.name AS vendor, i.po_number, i.total, i.status,
                      i.approved_by, i.note, i.created_at
               FROM invoices i LEFT JOIN vendors v ON v.id = i.vendor_id ORDER BY i.id DESC"""
        ).fetchall()
    return [dict(r) for r in rows]
