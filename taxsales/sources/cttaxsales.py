"""Parser for cttaxsales.com (Pullman & Comley) auction listing pages.

Each auction block on the page looks like:

    <hr>
    <p>MUNICIPALITY: Town of Vernon<br>AUCTION DATE: 10:00 a.m. on February 4, 2027<br>
       LOCATION: Vernon Town Hall, ...</p>
    <p><a href=".../20-River-Street-Vernon-CT.pdf">20 River Street, Vernon CT</a><br>...</p>
    <hr>
"""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from dateutil import parser as dparser

from ..util import canonical_town, property_key, split_address_town

DATE_RE = re.compile(r"([A-Z][a-z]+\.?\s+\d{1,2},\s*\d{4})")
TIME_RE = re.compile(r"(\d{1,2}(?::\d{2})?\s*[ap]\.?\s*m\.?)", re.I)
FIELD_RE = re.compile(r"^\s*(MUNICIPALITY|AUCTION DATE|LOCATION)\s*:\s*(.*)$", re.I)


class ParseError(Exception):
    pass


def parse_sale_date(text: str | None) -> tuple[str | None, str | None]:
    if not text or "TBA" in text.upper():
        return None, None
    d = DATE_RE.search(text)
    t = TIME_RE.search(text)
    iso = None
    if d:
        try:
            iso = dparser.parse(d.group(1).replace(".", "")).date().isoformat()
        except (ValueError, OverflowError):
            iso = None
    return iso, (t.group(1) if t else None)


def parse_listing(html: str, base_url: str, cfg: dict, status: str = "scheduled") -> list[dict]:
    """Return one dict per property link found on a cttaxsales listing page."""
    soup = BeautifulSoup(html, "html.parser")
    content = soup.select_one(".entry-content") or soup.body or soup
    chunks = re.split(r"<hr\s*/?>", str(content), flags=re.I)
    out: list[dict] = []
    for chunk in chunks:
        part = BeautifulSoup(chunk, "html.parser")
        fields: dict[str, str] = {}
        for line in part.get_text("\n").split("\n"):
            m = FIELD_RE.match(line.replace("\xa0", " "))
            if m:
                fields[m.group(1).upper()] = " ".join(m.group(2).split())
        if "MUNICIPALITY" not in fields:
            continue
        municipality = fields["MUNICIPALITY"]
        sale_iso, sale_time = parse_sale_date(fields.get("AUCTION DATE"))
        muni_town = canonical_town(municipality, cfg)
        for a in part.find_all("a", href=True):
            text = " ".join(a.get_text(" ").split())
            if not text:
                continue
            href = urljoin(base_url, a["href"])
            addr, addr_town = split_address_town(text)
            town = muni_town or canonical_town(addr_town, cfg) or "Unknown"
            out.append({
                "key": property_key(town, addr),
                "town": town,
                "property_town": canonical_town(addr_town, cfg),
                "address": addr,
                "label": text,
                "municipality": municipality,
                "sale_date": sale_iso,
                "sale_time": sale_time,
                "sale_date_text": fields.get("AUCTION DATE"),
                "location": fields.get("LOCATION"),
                "notice_url": href,
                "source": "cttaxsales",
                "status": status,
            })
    return out


def upcoming_municipalities_tba(html: str, cfg: dict) -> list[str]:
    """Municipalities announced with 'AUCTION DATE: TBA' (sale coming, properties not posted yet)."""
    soup = BeautifulSoup(html, "html.parser")
    text = (soup.select_one(".entry-content") or soup).get_text("\n")
    towns = []
    for block in re.split(r"MUNICIPALITY\s*:", text, flags=re.I)[1:]:
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        if not lines:
            continue
        rest = " ".join(lines[1:3]).upper()
        if "TBA" in rest:
            towns.append(canonical_town(lines[0], cfg))
    return [t for t in towns if t]


def fetch(http, cfg: dict) -> dict:
    """Fetch all three cttaxsales pages. Raises on failure of the upcoming page."""
    src = cfg["sources"]["cttaxsales"]
    result = {"upcoming": [], "postponed": [], "completed": [], "tba": [], "errors": {}}
    r = http.get(src["upcoming"])
    if "MUNICIPALITY" not in r.text.upper() and "upcoming" not in r.text.lower():
        raise ParseError("upcoming page did not look like a cttaxsales listing")
    result["upcoming"] = parse_listing(r.text, src["upcoming"], cfg, "scheduled")
    result["tba"] = upcoming_municipalities_tba(r.text, cfg)
    for kind, status in (("postponed", "postponed"), ("completed", "completed")):
        try:
            rr = http.get(src[kind])
            result[kind] = parse_listing(rr.text, src[kind], cfg, status)
        except Exception as e:  # optional pages
            result["errors"][kind] = str(e)
    result["fetched_on"] = date.today().isoformat()
    return result
