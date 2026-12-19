import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = Path(__file__).parent / "fixtures"


def make_notice_pdf(taxpayer, address, when, amount, persons, surviving="", deposit="$5,000.00") -> bytes:
    """Build a PDF laid out like a cttaxsales § 12-157 notice (test data only)."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    lines = [
        "NOTICE OF TAX SALE (TEST FIXTURE)",
        "LEVYING MUNICIPALITY: Town of Stonington",
        f"DELINQUENT TAXPAYER: {taxpayer}",
        f"ADDRESS OF REAL ESTATE: {address}",
        "PROPERTY BOUNDARIES: See Volume 812 Page 77 of the land records",
        f"TIME AND PLACE OF SALE: {when}",
        f"TOTAL AMOUNT DUE: {amount} through November 30, 2026",
        "SURVIVING ENCUMBRANCES:",
        "(1) Easements of record and the rights of the delinquent taxpayer under statute.",
        *([surviving] if surviving else []),
        "PERSONS TO WHOM THIS NOTICE IS SENT:",
        *persons,
        "AUCTION NOTICES:",
        f"Bidders must bring a deposit of {deposit} in certified funds.",
    ]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 750
    for line in lines:
        c.drawString(50, y, line)
        y -= 16
    c.save()
    return buf.getvalue()


@pytest.fixture
def cfg():
    from taxsales.util import load_config
    c = load_config(ROOT / "config.yaml")
    c["sources"]["town_pages"] = [{"town": "Stonington", "url": "https://town.example/tax-collector"}]
    return c
