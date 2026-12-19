from conftest import FIX, make_notice_pdf

from taxsales.notice_parser import parse_notice_pdf, parse_notice_text
from taxsales.score import compute_flags, score
from taxsales.sources import cttaxsales, town_pages
from taxsales.util import parse_street_address, split_address_town


def test_listing_parse(cfg):
    html = (FIX / "upcoming_day1.html").read_text()
    items = cttaxsales.parse_listing(html, "https://cttaxsales.com/upcoming-tax-sales/", cfg)
    by_addr = {i["address"]: i for i in items}
    assert len(items) == 8
    kent = by_addr["149 Kent Hollow Road"]
    assert kent["town"] == "Kent" and kent["sale_date"] == "2027-01-19" and kent["sale_time"] == "10:00 a.m."
    assert by_addr["3 South Meadows, Unit 107C"]["town"] == "Woodbury"
    # Village name maps to its town; municipality wins over the village in the link text
    paw = by_addr["12 Example Road"]
    assert paw["town"] == "Stonington" and paw["property_town"] == "Stonington"
    assert by_addr["16 Beverly Road, Vernon and 5 Laurel Road"]["town"] == "Vernon"
    assert set(cttaxsales.upcoming_municipalities_tba(html, cfg)) == {"Winchester", "East Lyme"}


def test_empty_listing(cfg):
    assert cttaxsales.parse_listing((FIX / "empty_listing.html").read_text(), "https://x/", cfg) == []


def test_address_helpers():
    assert split_address_town("20 River Street, Vernon CT") == ("20 River Street", "Vernon")
    assert parse_street_address("70 Old Town Road, Unit 301") == {"num": "70", "street": "OLD TOWN RD", "unit": "301"}
    assert parse_street_address("9-15 John Street")["num"] == "9"
    assert parse_street_address("Mobile home at 325 Kelly Road, Trailer M68")["street"] == "KELLY RD"
    assert parse_street_address("0.11 acres on Miller Road") is None


def test_town_page_links(cfg):
    html = (FIX / "stonington_page_day2.html").read_text()
    links = town_pages.find_matching_links(html, "https://town.example/tax-collector", cfg["sources"]["keywords"])
    urls = {l["url"] for l in links}
    assert "https://town.example/files/tax-sale-march-2026.pdf" in urls          # matched via context ("View")
    assert "https://town.example/files/Notice-of-Sale-of-Real-Estate-for-Taxes-Feb-2027.pdf" in urls
    assert not any("Taxes-Due" in u for u in urls)                               # ordinary tax notice ignored
    assert not any("old-nav" in u for u in urls)                                 # nav stripped


def test_notice_pdf_parse():
    pdf = make_notice_pdf(
        "Estate of Jane Example", "12 Example Road, Pawcatuck CT",
        "10:00 a.m. on February 10, 2027, at Stonington Town Hall", "$6,412.55",
        ["Estate of Jane Example, 12 Example Road, Pawcatuck CT 06379",
         "Mortgage Electronic Registration Systems, Inc., P.O. Box 2026, Flint MI"],
        surviving="(10) Sewer lien, original principal $3,200.00, recorded at volume 900 page 12.",
    )
    n = parse_notice_pdf(pdf)
    assert n["structured"]
    assert n["amount_due"] == 6412.55 and n["amount_due_through"] == "November 30, 2026"
    assert n["taxpayer"] == "Estate of Jane Example"
    assert (n["volume"], n["page"]) == ("812", "77")
    assert n["deposit"] == 5000.0
    assert n["surviving_liens"][0]["amount"] == 3200.0
    assert any("Mortgage Electronic" in p for p in n["persons_notified"])


def test_freeform_notice():
    n = parse_notice_text("Town of Salem legal notice. 14 Main Street owes $2,300.00 and 9 Oak Road owes $812.10.")
    assert not n["structured"] and 2300.0 in n["amounts_found"]
    assert "14 Main Street" in n["addresses_found"][0]


def test_flags_and_score():
    prop = {"address": "12 Example Road", "label": "12 Example Road, Pawcatuck CT",
            "enrichment": {"cama": {"location": "12 EXAMPLE RD", "state_use_description": "Single Fam",
                                     "living_area": "1400", "sale_date": "5/1/2001 0:00"},
                           "flood": {"zone": "AE", "sfha": True}}}
    notice = {"persons_notified": ["Mortgage Electronic Registration Systems, Inc."], "surviving_liens": []}
    personal = {"taxpayer": "Estate of Jane Example", "mailing_address": "PO BOX 9", "mailing_state": "FL"}
    flags = compute_flags(prop, notice, personal)
    assert {"mortgage_of_record", "estate", "flood_sfha", "absentee_owner", "out_of_state_owner"} <= set(flags)
    prop.update(flags=flags, est_value=400000, amount_due=6000)
    s, verdict = score(prop)
    assert verdict.startswith("Likely redeemed") and 0 <= s <= 100
