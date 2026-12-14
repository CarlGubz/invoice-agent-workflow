"""Typed data passed between agents."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str
    quantity: float
    unit_price: float
    amount: float


class Invoice(BaseModel):
    """Fields the extraction agent must return."""

    vendor_name: str = Field(description="Seller / supplier name as printed")
    vendor_tin: str | None = Field(None, description="Seller TIN, e.g. 123-456-789-000")
    invoice_number: str
    invoice_date: date
    due_date: date | None = None
    po_number: str | None = Field(None, description="Buyer purchase order number, e.g. PO-2026-0101")
    currency: str = "PHP"
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: float
    vat: float = 0.0
    total: float


class Issue(BaseModel):
    code: str
    severity: Literal["info", "warning", "error"]
    message: str


Route = Literal["auto_approve", "human_review", "reject"]
