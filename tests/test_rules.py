from app.extraction import RuleExtractor
from app.validation import decide_route, validate


def test_extracts_all_fields(sample):
    inv = RuleExtractor().extract(sample("01-small-clean.txt"))
    assert inv.vendor_name == "Luzon Office Supplies Inc."
    assert inv.vendor_tin == "123-456-789-000"
    assert inv.invoice_number == "LOS-2026-1188"
    assert inv.po_number == "PO-2026-0101"
    assert len(inv.line_items) == 3 and inv.line_items[0].amount == 12_500
    assert (inv.subtotal, inv.vat, inv.total) == (16_000, 1_920, 17_920)


def test_clean_small_invoice_auto_approves(sample):
    inv = RuleExtractor().extract(sample("01-small-clean.txt"))
    issues, vendor_id = validate(inv)
    assert issues == [] and vendor_id == 1
    assert decide_route(inv, issues) == "auto_approve"


def test_large_invoice_goes_to_human(sample):
    inv = RuleExtractor().extract(sample("02-large-needs-approval.txt"))
    issues, _ = validate(inv)
    assert issues == []
    assert decide_route(inv, issues) == "human_review"


def test_line_math_error_is_flagged(sample):
    inv = RuleExtractor().extract(sample("03-math-error.txt"))
    issues, _ = validate(inv)
    assert [i.code for i in issues] == ["LINE_MATH"]
    assert decide_route(inv, issues) == "human_review"


def test_unknown_vendor_is_rejected(sample):
    inv = RuleExtractor().extract(sample("04-unknown-vendor.txt"))
    issues, _ = validate(inv)
    codes = {i.code for i in issues}
    assert {"VENDOR_UNKNOWN", "PO_MISSING", "SHORT_TERMS"} <= codes
    assert decide_route(inv, issues) == "reject"


def test_po_vendor_mismatch_and_overrun(sample):
    text = sample("01-small-clean.txt").replace("PO-2026-0101", "PO-2026-0102")
    issues, _ = validate(RuleExtractor().extract(text))
    assert "PO_VENDOR_MISMATCH" in {i.code for i in issues}
    big = sample("01-small-clean.txt").replace("TOTAL AMOUNT DUE: PHP 17,920.00", "TOTAL AMOUNT DUE: PHP 31,920.00")
    codes = {i.code for i in validate(RuleExtractor().extract(big))[0]}
    assert {"TOTAL_MISMATCH", "PO_EXCEEDED"} <= codes
