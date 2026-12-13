"""Batch invoice runner."""
from __future__ import annotations
from datetime import date
from .engine import prorate_cents, split_invoice_cents


def generate_batch_summary(invoices: list[dict]) -> dict:
    totals = [
        sum(split_invoice_cents(prorate_cents(inv["monthly_cents"], inv["start"], inv["end"]), inv["weights"]))
        for inv in invoices
    ]
    return {
        "count": len(totals),
        "total_cents": sum(totals),
        "avg_cents": sum(totals) / len(totals),
    }
