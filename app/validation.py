"""Validation agent: deterministic accounts-payable checks (3-way-match style).

Rules are code, not prompts: they must be exact, explainable and testable.
"""

from __future__ import annotations

from datetime import date

from app import erp
from app.config import get_settings
from app.models import Invoice, Issue, Route


def validate(inv: Invoice, today: date | None = None) -> tuple[list[Issue], int | None]:
    """Return (issues, vendor_id)."""
    s = get_settings()
    tol = s.amount_tolerance
    issues: list[Issue] = []

    vendor = erp.find_vendor(inv.vendor_name, inv.vendor_tin)
    vendor_id = vendor["id"] if vendor else None
    if vendor is None:
        issues.append(Issue(code="VENDOR_UNKNOWN", severity="error", message=f"Vendor '{inv.vendor_name}' is not in the vendor master."))  # fmt: skip
    elif not vendor["approved"]:
        issues.append(
            Issue(code="VENDOR_NOT_APPROVED", severity="error", message="Vendor is not approved for payment.")
        )

    # Arithmetic
    for i, li in enumerate(inv.line_items, start=1):
        if abs(li.quantity * li.unit_price - li.amount) > tol:
            issues.append(Issue(code="LINE_MATH", severity="warning",
                                message=f"Line {i} '{li.description}': {li.quantity:g} x {li.unit_price:,.2f} "
                                        f"= {li.quantity * li.unit_price:,.2f}, invoice says {li.amount:,.2f}."))  # fmt: skip
    if inv.line_items and abs(sum(li.amount for li in inv.line_items) - inv.subtotal) > tol:
        issues.append(Issue(code="SUBTOTAL_MISMATCH", severity="warning", message="Line items do not add up to the subtotal."))  # fmt: skip
    if abs(inv.subtotal + inv.vat - inv.total) > tol:
        issues.append(
            Issue(code="TOTAL_MISMATCH", severity="warning", message="Subtotal + VAT does not equal the total.")
        )
    if inv.vat and abs(inv.subtotal * s.vat_rate - inv.vat) > tol:
        issues.append(
            Issue(code="VAT_RATE", severity="warning", message=f"VAT is not {s.vat_rate:.0%} of the subtotal.")
        )

    # Purchase order match
    if not inv.po_number:
        issues.append(Issue(code="PO_MISSING", severity="warning", message="No PO number on the invoice."))
    else:
        po = erp.get_po(inv.po_number)
        if po is None:
            issues.append(Issue(code="PO_NOT_FOUND", severity="error", message=f"{inv.po_number} does not exist."))
        else:
            if vendor_id is not None and po["vendor_id"] != vendor_id:
                issues.append(Issue(code="PO_VENDOR_MISMATCH", severity="error", message="PO belongs to a different vendor."))  # fmt: skip
            remaining = po["amount"] - po["invoiced"]
            if inv.total > remaining + tol:
                issues.append(Issue(code="PO_EXCEEDED", severity="warning",
                                    message=f"Total {inv.total:,.2f} exceeds remaining PO balance {remaining:,.2f}."))  # fmt: skip

    # Duplicates and dates
    if erp.is_duplicate(vendor_id, inv.invoice_number):
        issues.append(Issue(code="DUPLICATE", severity="error", message=f"Invoice {inv.invoice_number} was already approved."))  # fmt: skip
    if inv.due_date and (inv.due_date - inv.invoice_date).days < 7:
        issues.append(Issue(code="SHORT_TERMS", severity="info", message="Payment terms shorter than 7 days."))

    return issues, vendor_id


def decide_route(inv: Invoice, issues: list[Issue]) -> Route:
    """Supervisor policy: hard errors are rejected, clean small invoices auto-approve, everything else goes to a human."""
    if any(i.severity == "error" for i in issues):
        return "reject"
    if not any(i.severity == "warning" for i in issues) and inv.total <= get_settings().auto_approve_limit_php:
        return "auto_approve"
    return "human_review"
