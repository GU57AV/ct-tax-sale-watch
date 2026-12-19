"""Lookups against Connecticut's open data portal (data.ct.gov, Socrata API).

Datasets:
  ibe8-9i3q  2026 Connecticut Parcel and CAMA Data (assessor records, statewide)
  5mzw-sjtu  Real Estate Sales 2001-present (OPM; sale price vs. assessed value)
  n7gp-d28j  Connecticut Business Registry - Business Master
Change the IDs below when the state publishes a newer CAMA year.
"""
from __future__ import annotations

import os
import statistics
from datetime import date

from ..util import normalize_street, parse_street_address

BASE = "https://data.ct.gov/resource"
CAMA_ID = os.environ.get("CT_CAMA_DATASET", "ibe8-9i3q")
SALES_ID = "5mzw-sjtu"
BUSINESS_ID = "n7gp-d28j"

CAMA_FIELDS = [
    "pid", "location", "unit", "property_city", "owner", "co_owner", "mailing_address", "mailing_city",
    "mailing_state", "assessed_total", "appraised_total", "valuation_year", "land_acres", "zone",
    "state_use_description", "style_desc", "living_area", "number_of_bedroom", "number_of_baths", "ayb",
    "condition_description", "sale_price", "sale_date", "prior_sale_price", "prior_sale_date",
    "condo_main_id", "cama_site_link", "building_photo", "water_frontage_in_feet", "occupancy",
]


def _q(s: str) -> str:
    return s.replace("'", "''")


def _params(where: str, **extra) -> dict:
    p = {"$where": where, **extra}
    tok = os.environ.get("SOCRATA_APP_TOKEN")
    if tok:
        p["$$app_token"] = tok
    return p


def cama_lookup(http, town: str, address: str, alt_towns: list[str] | None = None) -> dict | None:
    """Find the assessor record for an address. Returns selected fields or None."""
    pa = parse_street_address(address)
    if not pa:
        return None
    first_word = pa["street"].split()[0]
    towns = [town] + [t for t in (alt_towns or []) if t != town]
    for t in towns:
        # Match on the full location string: some towns' CAMA exports leave
        # address_number/street_name blank (e.g. Vernon), but every town fills location.
        base = (f"property_city='{_q(t)}' AND "
                f"upper(location) like '{_q(pa['num'])} {_q(first_word)}%'")
        tries = [base]
        if pa.get("unit"):
            u = _q(pa["unit"].upper())
            tries.insert(0, f"{base} AND (upper(unit)='{u}' OR upper(location) like '% {u}')")
        for where in tries:
            rows = http.get_json(f"{BASE}/{CAMA_ID}.json",
                                 params=_params(where, **{"$limit": 50, "$select": ",".join(CAMA_FIELDS)}))
            if rows:
                return _best_cama(rows, pa)
    return None


def _unit_matches(r: dict, unit: str | None) -> bool:
    if not unit:
        return False
    u = unit.upper()
    return str(r.get("unit") or "").upper().strip() == u or (r.get("location") or "").upper().endswith(" " + u)


def _best_cama(rows: list[dict], pa: dict) -> dict:
    def score(r):
        s = 0
        loc = normalize_street(r.get("location") or "")
        if pa["street"] in loc:
            s += 5
        if _unit_matches(r, pa.get("unit")):
            s += 10
        if not pa.get("unit") and not r.get("unit"):
            s += 1
        return s
    best = dict(max(rows, key=score))
    best["_match_count"] = len(rows)
    if pa.get("unit") and not _unit_matches(best, pa["unit"]):
        best["_unit_mismatch"] = True  # closest record, but not the exact unit: treat values as rough
    return best


_ratio_cache: dict[str, float | None] = {}


def town_sales_ratio(http, town: str) -> float | None:
    """Median assessed/sale ratio of recent arm's-length-looking sales in the town."""
    if town in _ratio_cache:
        return _ratio_cache[town]
    min_year = date.today().year - 3
    # (decimal literals in $where trip a Socrata type error, so the ratio range is filtered below)
    where = f"town='{_q(town)}' AND listyear >= {min_year} AND saleamount >= 50000"
    rows = http.get_json(f"{BASE}/{SALES_ID}.json",
                         params=_params(where, **{"$select": "salesratio", "$limit": 5000}))
    vals = [v for v in (float(r["salesratio"]) for r in rows if r.get("salesratio")) if 0.1 < v < 1.5]
    ratio = statistics.median(vals) if len(vals) >= 15 else None
    _ratio_cache[town] = ratio
    return ratio


def sales_history(http, town: str, address: str) -> list[dict]:
    pa = parse_street_address(address)
    if not pa:
        return []
    where = f"town='{_q(town)}' AND upper(address) like '{_q(pa['num'])} {_q(pa['street'].split()[0])}%'"
    rows = http.get_json(f"{BASE}/{SALES_ID}.json", params=_params(
        where, **{"$select": "daterecorded,saleamount,assessedvalue,propertytype,geo_coordinates,address",
                  "$order": "daterecorded DESC", "$limit": 10}))
    return rows


def business_status(http, name: str) -> dict | None:
    where = f"upper(name)='{_q(name.upper().strip())}'"
    rows = http.get_json(f"{BASE}/{BUSINESS_ID}.json", params=_params(
        where, **{"$select": "name,status,sub_status,business_type,date_registration,dissolution_date",
                  "$limit": 3}))
    return rows[0] if rows else None
