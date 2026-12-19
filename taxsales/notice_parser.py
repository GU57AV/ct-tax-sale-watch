"""Extract fields from a § 12-157 tax sale notice PDF.

cttaxsales.com notices use labeled sections:
LEVYING MUNICIPALITY, DELINQUENT TAXPAYER, ADDRESS OF REAL ESTATE, PROPERTY BOUNDARIES,
TIME AND PLACE OF SALE, TOTAL AMOUNT DUE, SURVIVING ENCUMBRANCES,
PERSONS TO WHOM THIS NOTICE IS SENT, AUCTION NOTICES.
Other towns' notices are free-form; for those we fall back to regex extraction.
"""
from __future__ import annotations

import io
import re

LABELS = [
    "LEVYING MUNICIPALITY",
    "DELINQUENT TAXPAYER",
    "ADDRESS OF REAL ESTATE",
    "PROPERTY BOUNDARIES",
    "TIME AND PLACE OF SALE",
    "TOTAL AMOUNT DUE",
    "SURVIVING ENCUMBRANCES",
    "PERSONS TO WHOM THIS NOTICE IS SENT",
    "AUCTION NOTICES",
]
_LABEL_ALT = "|".join(re.escape(l).replace(r"\ ", r"\s+") for l in LABELS)
SECTION_RE = re.compile(rf"(?P<label>{_LABEL_ALT})\s*:?\s*(?P<body>.*?)(?=(?:{_LABEL_ALT})\s*:?|\Z)", re.S)  # labels are upper case; body text
# often repeats phrases like "the delinquent taxpayer" in lower case, so stay case-sensitive.
MONEY_RE = re.compile(r"\$\s?([\d,]+(?:\.\d{2})?)")
VOLPAGE_RE = re.compile(r"Vol(?:ume|\.)?\s*(\d+)\s*,?\s*(?:at\s+)?P(?:age|g\.?)\s*(\d+)", re.I)
THROUGH_RE = re.compile(r"through\s+([A-Z][a-z]+\.?\s+\d{1,2},\s*\d{4})")


def pdf_text(data: bytes) -> str:
    import pdfplumber

    parts = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
    return "\n".join(parts)


def money(s: str | None) -> float | None:
    if not s:
        return None
    m = MONEY_RE.search(s)
    return float(m.group(1).replace(",", "")) if m else None


def _clean(s: str) -> str:
    return " ".join(s.split()).strip(" :;,")


def _split_people(body: str) -> list[str]:
    lines = [l.strip(" •-–\t") for l in body.splitlines()]
    people = [l for l in lines if len(l) > 3 and not re.fullmatch(r"[\d\W]+", l)]
    return people[:40]


def parse_notice_text(text: str) -> dict:
    sections = {}
    for m in SECTION_RE.finditer(text):
        label = " ".join(m.group("label").upper().split())
        sections.setdefault(label, m.group("body").strip())

    out: dict = {"parsed_labels": sorted(sections), "structured": len(sections) >= 4}
    if sections.get("DELINQUENT TAXPAYER"):
        out["taxpayer"] = _clean(sections["DELINQUENT TAXPAYER"])
    if sections.get("ADDRESS OF REAL ESTATE"):
        out["address"] = _clean(sections["ADDRESS OF REAL ESTATE"])
    if sections.get("LEVYING MUNICIPALITY"):
        out["municipality"] = _clean(sections["LEVYING MUNICIPALITY"])
    if sections.get("TIME AND PLACE OF SALE"):
        out["time_and_place"] = _clean(sections["TIME AND PLACE OF SALE"])
    due_body = sections.get("TOTAL AMOUNT DUE", "")
    out["amount_due"] = money(due_body)
    th = THROUGH_RE.search(due_body)
    out["amount_due_through"] = th.group(1) if th else None

    vp = VOLPAGE_RE.search(sections.get("PROPERTY BOUNDARIES", "") or text)
    if vp:
        out["volume"], out["page"] = vp.group(1), vp.group(2)

    surv = sections.get("SURVIVING ENCUMBRANCES", "")
    out["surviving_encumbrances_text"] = _clean(surv)[:2000]
    # Town / sewer / other liens that survive the sale and must be paid by the buyer.
    out["surviving_liens"] = [
        {"text": _clean(s)[:300], "amount": money(s)}
        for s in re.split(r"\(\d+\)", surv)
        if re.search(r"\blien\b", s, re.I) and MONEY_RE.search(s)
    ]
    out["persons_notified"] = _split_people(sections.get("PERSONS TO WHOM THIS NOTICE IS SENT", ""))

    auction = sections.get("AUCTION NOTICES", "")
    dep = re.search(r"deposit[^$]{0,120}(\$\s?[\d,]+(?:\.\d{2})?)", auction or text, re.I)
    out["deposit"] = money(dep.group(1)) if dep else None
    mb = re.search(r"minimum\s+bid[^$]{0,60}(\$\s?[\d,]+(?:\.\d{2})?)", auction or text, re.I)
    out["minimum_bid"] = money(mb.group(1)) if mb else None

    if not out["structured"]:
        # Free-form notice (e.g. a town's own multi-property legal notice).
        amounts = [float(a.replace(",", "")) for a in MONEY_RE.findall(text)]
        out["amounts_found"] = amounts[:50]
        out["addresses_found"] = re.findall(
            r"\b\d{1,5}[A-Z]?\s+(?:[A-Z][a-z]+\s){1,4}(?:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Lane|Ln|Court|Ct|Place|Pl|Way|Trail|Hwy|Highway|Turnpike|Tpke|Boulevard|Blvd|Terrace|Circle)\b\.?",
            text,
        )[:50]
    return out


def parse_notice_pdf(data: bytes) -> dict:
    text = pdf_text(data)
    if len(text.strip()) < 40:
        return {"structured": False, "scanned_pdf": True, "text_chars": len(text)}
    res = parse_notice_text(text)
    res["text_chars"] = len(text)
    return res
