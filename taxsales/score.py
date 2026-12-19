"""Rule-based due-diligence flags and a rough 0-100 score.

The score is a triage heuristic, not an appraisal or legal opinion. It answers:
"Is this worth an hour of manual research?" Higher = more value relative to the
debt and more likely the deed actually transfers (fewer parties motivated to redeem).
"""
from __future__ import annotations

import re
from datetime import date, datetime

LENDER_RE = re.compile(r"\b(bank|mortgage|MERS|electronic registration|credit union|savings|federal savings|"
                       r"financial|loan|lending|servicing|trust company|fannie|freddie|N\.?A\.)\b", re.I)
FEDERAL_RE = re.compile(r"united states|internal revenue|\bIRS\b|small business administration|"
                        r"secretary of housing|department of justice", re.I)
STATE_RE = re.compile(r"department of revenue services|state of connecticut|commissioner of", re.I)
ESTATE_RE = re.compile(r"\bestate\b|\bheirs?\b|deceased|executor|executrix|administrat(or|rix)|fiduciary", re.I)
ENTITY_RE = re.compile(r"\b(LLC|L\.L\.C\.|INC\.?|INCORPORATED|CORP\.?|CORPORATION|COMPANY|CO\.|LP|LLP|LTD)\b", re.I)
ASSOC_RE = re.compile(r"association|condominium|\bcondo\b|homeowners", re.I)

FLAG_TEXT = {
    "mortgage_of_record": "Mortgage/lender notified (lender often redeems)",
    "federal_interest": "Federal interest notified (IRS/US may have a post-sale redemption right)",
    "state_interest": "State of CT interest notified",
    "estate": "Owner appears to be an estate / deceased",
    "owner_entity": "Owner is a business entity",
    "entity_inactive": "Owner entity not active with CT Secretary of the State",
    "condo": "Condo / unit (association charges may have priority)",
    "association_notified": "Association notified",
    "mobile_home": "Mobile home (often personal property, low value)",
    "vacant_land": "Vacant land",
    "multi_parcel": "Multiple parcels in one sale",
    "surviving_liens": "Liens that survive the sale (buyer must pay)",
    "owner_occupied": "Owner mailing address = property (likely occupied)",
    "absentee_owner": "Absentee owner",
    "out_of_state_owner": "Owner mails out of state",
    "flood_sfha": "In FEMA special flood hazard area",
    "waterfront": "Waterfront",
    "recent_sale": "Sold within the last 3 years",
    "no_assessor_match": "No assessor record matched (check address manually)",
    "scanned_pdf": "Notice PDF is scanned (no text); read it manually",
    "assessor_unit_approx": "Assessor match is a nearby unit, not the exact one (value is rough)",
}


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def compute_flags(prop: dict, notice: dict, personal: dict) -> list[str]:
    flags = set()
    people = " | ".join(notice.get("persons_notified") or [])
    taxpayer = personal.get("taxpayer") or ""
    cama = prop.get("enrichment", {}).get("cama") or {}
    owner = personal.get("cama_owner") or ""

    if LENDER_RE.search(people):
        flags.add("mortgage_of_record")
    if FEDERAL_RE.search(people):
        flags.add("federal_interest")
    if STATE_RE.search(people):
        flags.add("state_interest")
    if ASSOC_RE.search(people):
        flags.add("association_notified")
    if ESTATE_RE.search(taxpayer) or ESTATE_RE.search(owner) or ESTATE_RE.search(prop.get("label", "")):
        flags.add("estate")
    if ENTITY_RE.search(taxpayer or owner):
        flags.add("owner_entity")
    biz = prop.get("enrichment", {}).get("business")
    if biz and str(biz.get("status", "")).lower() not in ("active", ""):
        flags.add("entity_inactive")

    label = (prop.get("label") or "") + " " + (prop.get("address") or "")
    use = (cama.get("state_use_description") or "").lower()
    if re.search(r"\bunit\b", label, re.I) or cama.get("condo_main_id") or "condo" in use:
        flags.add("condo")
    if re.search(r"mobile\s+home|trailer", label, re.I) or "mobile" in use:
        flags.add("mobile_home")
    if re.search(r"\bacres?\b|^0\s", prop.get("address") or "", re.I) or "vac" in use or (
            cama and (_f(cama.get("living_area")) or 0) == 0 and "land" in use):
        flags.add("vacant_land")
    if re.search(r"\band\b|&", prop.get("address") or "", re.I):
        flags.add("multi_parcel")
    if notice.get("surviving_liens"):
        flags.add("surviving_liens")
    if notice.get("scanned_pdf"):
        flags.add("scanned_pdf")

    if cama:
        mail = " ".join((personal.get("mailing_address") or "").upper().split())
        loc = " ".join((cama.get("location") or "").upper().split())
        if mail and loc and (mail == loc or mail.startswith(loc)):
            flags.add("owner_occupied")
        elif mail:
            flags.add("absentee_owner")
        st = (personal.get("mailing_state") or "").upper()
        if st and st not in ("CT", "CONNECTICUT"):
            flags.add("out_of_state_owner")
        if (_f(cama.get("water_frontage_in_feet")) or 0) > 0:
            flags.add("waterfront")
        sd = cama.get("sale_date")
        if sd:
            try:
                d = datetime.strptime(sd.split()[0], "%m/%d/%Y").date()
                if (date.today() - d).days < 3 * 365:
                    flags.add("recent_sale")
            except ValueError:
                pass
        if cama.get("_unit_mismatch"):
            flags.add("assessor_unit_approx")
    elif prop.get("enrichment", {}).get("cama_attempted"):
        flags.add("no_assessor_match")

    flood = prop.get("enrichment", {}).get("flood") or {}
    if flood.get("sfha"):
        flags.add("flood_sfha")
    return sorted(flags)


def estimate_value(prop: dict) -> float | None:
    e = prop.get("enrichment", {})
    cama = e.get("cama") or {}
    assessed = _f(cama.get("assessed_total"))
    ratio = e.get("town_sales_ratio")
    if assessed and ratio and 0.2 <= ratio <= 1.3:
        return round(assessed / ratio, -3)
    appraised = _f(cama.get("appraised_total"))
    if appraised:
        return round(appraised, -3)
    if assessed:
        return round(assessed / 0.7, -3)
    return None


def score(prop: dict) -> tuple[int, str]:
    flags = set(prop.get("flags") or [])
    s = 50
    value = prop.get("est_value")
    due = prop.get("amount_due")
    if value and due:
        r = value / max(due, 1)
        s += 20 if r >= 20 else 12 if r >= 8 else 5 if r >= 3 else -10
    elif not value:
        s -= 5
    adj = {
        "mortgage_of_record": -18, "owner_occupied": -10, "federal_interest": -8, "flood_sfha": -8,
        "mobile_home": -12, "condo": -4, "surviving_liens": -6, "scanned_pdf": 0,
        "estate": 10, "entity_inactive": 10, "absentee_owner": 4, "out_of_state_owner": 4,
        "waterfront": 4, "vacant_land": 2, "no_assessor_match": -3,
    }
    for f, d in adj.items():
        if f in flags:
            s += d
    s = max(0, min(100, s))
    if "mortgage_of_record" in flags or "owner_occupied" in flags:
        verdict = "Likely redeemed (interest play)"
    elif s >= 65:
        verdict = "Deed possible: research now"
    elif s >= 45:
        verdict = "Watch"
    else:
        verdict = "Low priority"
    return s, verdict
