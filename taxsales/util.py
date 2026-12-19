"""Shared helpers: config, HTTP session, address normalization, distance."""
from __future__ import annotations

import math
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "ct-tax-sale-watch/1.0 (personal research tool; daily schedule)"


def load_config(path: str | os.PathLike | None = None) -> dict:
    with open(path or ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


class Http:
    """requests wrapper with a polite per-host delay, retries and timeouts."""

    def __init__(self, delay: float = 1.5, timeout: int = 30, retries: int = 2):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = USER_AGENT
        self.delay, self.timeout, self.retries = delay, timeout, retries
        self._last: dict[str, float] = {}

    def _wait(self, url: str) -> None:
        host = urlparse(url).netloc
        gap = time.monotonic() - self._last.get(host, 0)
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last[host] = time.monotonic()

    def get(self, url: str, **kw) -> requests.Response:
        err: Exception | None = None
        for attempt in range(self.retries + 1):
            self._wait(url)
            try:
                r = self.s.get(url, timeout=self.timeout, **kw)
                if r.status_code >= 500 or r.status_code == 429:
                    raise requests.HTTPError(f"{r.status_code} from {url}")
                r.raise_for_status()
                return r
            except requests.RequestException as e:  # noqa: PERF203
                err = e
                time.sleep(2 * (attempt + 1))
        raise err  # type: ignore[misc]

    def get_json(self, url: str, **kw):
        return self.get(url, **kw).json()


# ---------------------------------------------------------------- addresses

SUFFIXES = {
    "STREET": "ST", "ROAD": "RD", "AVENUE": "AVE", "DRIVE": "DR", "LANE": "LN",
    "COURT": "CT", "PLACE": "PL", "BOULEVARD": "BLVD", "TERRACE": "TER",
    "CIRCLE": "CIR", "TRAIL": "TRL", "HIGHWAY": "HWY", "TURNPIKE": "TPKE",
    "PARKWAY": "PKWY", "POINT": "PT", "EXTENSION": "EXT", "SQUARE": "SQ",
    "HEIGHTS": "HTS", "CROSSING": "XING", "COVE": "CV",
}
DIRS = {"NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W"}

TOWN_SUFFIX_RE = re.compile(r",?\s*(?:in\s+)?([A-Za-z .'-]+?)\s*,?\s*(?:CT|Connecticut)\.?\s*(?:\d{5})?\s*$", re.I)


def split_address_town(text: str) -> tuple[str, str | None]:
    """'20 River Street, Vernon CT' -> ('20 River Street', 'Vernon')."""
    text = " ".join(text.split())
    m = TOWN_SUFFIX_RE.search(text)
    if not m:
        return text.strip(" ,"), None
    town = m.group(1).strip()
    addr = text[: m.start()].strip(" ,")
    # "16 Beverly Road, Vernon and 5 Laurel Road, Bolton CT": keep the whole thing as address
    return addr or text, town


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def property_key(town: str, address: str) -> str:
    return f"{slug(town)}|{slug(normalize_street(address))}"


def normalize_street(addr: str) -> str:
    """Uppercase, abbreviate suffixes/directions, drop punctuation."""
    a = re.sub(r"[.,#]", " ", addr.upper())
    words = [SUFFIXES.get(w, DIRS.get(w, w)) for w in a.split()]
    return " ".join(words)


ADDR_RE = re.compile(r"^\s*(?P<num>\d+[A-Z]?(?:-\d+[A-Z]?)?)\s+(?P<street>[^,]+?)(?:\s*,?\s*(?:Unit|Apt|#)\s*(?P<unit>[\w-]+))?\s*(?:,|$|\s+a/k/a|\s+and\s)", re.I)


def parse_street_address(addr: str) -> dict | None:
    """'70 Old Town Road, Unit 301' -> {'num':'70','street':'OLD TOWN RD','unit':'301'}."""
    clean = re.sub(r"^(mobile home at|land at)\s+", "", addr.strip(), flags=re.I)
    m = ADDR_RE.match(clean + ",")
    if not m:
        return None
    num = m.group("num").upper()
    if "-" in num:  # 9-15 John Street -> first number for lookup
        num = num.split("-")[0]
    unit = m.group("unit")
    if not unit:
        um = re.search(r"\b(?:Unit|Apt)\s*([\w-]+)", clean, re.I)
        unit = um.group(1) if um else None
    return {"num": num, "street": normalize_street(m.group("street")), "unit": unit}


def haversine_miles(lat1, lon1, lat2, lon2) -> float:
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def canonical_town(name: str | None, cfg: dict) -> str | None:
    if not name:
        return None
    n = " ".join(name.split()).strip(" ,")
    n = re.sub(r"^(Town|City|Borough)\s+of\s+", "", n, flags=re.I)
    m = re.search(r"\(([^)]+)\)", n)  # "Woodlake Tax District (Woodbury)"
    if m:
        n = m.group(1)
    aliases = {k.lower(): v for k, v in (cfg.get("village_aliases") or {}).items()}
    n = aliases.get(n.lower(), n)
    return n.title() if n.isupper() else n
