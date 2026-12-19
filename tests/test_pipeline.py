import json
import re
import shutil
from datetime import date

import responses
from conftest import FIX, ROOT, make_notice_pdf

from taxsales.enrich import ctdata
from taxsales.notify import Notifier
from taxsales.pipeline import Run
from taxsales.util import Http

UP = "https://cttaxsales.com/upcoming-tax-sales/"
POST = "https://cttaxsales.com/postponed-tax-sales/"
DONE = "https://cttaxsales.com/recently-completed-tax-sales/"
TOWN = "https://town.example/tax-collector"


def cama_row(loc, use="Single Fam M-01", owner="EXAMPLE JANE ESTATE", mail="PO BOX 9", state="FL"):
    return {"pid": "1", "location": loc, "property_city": "Stonington", "owner": owner,
            "mailing_address": mail, "mailing_city": "NAPLES", "mailing_state": state,
            "assessed_total": "210000", "appraised_total": "300000", "state_use_description": use,
            "living_area": "1450", "land_acres": "0.5", "ayb": "1958", "style_desc": "Cape Cod",
            "sale_date": "6/1/1999 0:00", "cama_site_link": "https://gis.vgsi.com/stoningtonct/Parcel.aspx?Pid=1"}


def mock_world(rsps, day: int):
    rsps.add(responses.GET, UP, body=(FIX / f"upcoming_day{day}.html").read_text())
    rsps.add(responses.GET, POST, body=(FIX / "empty_listing.html").read_text())
    rsps.add(responses.GET, DONE, body=(FIX / "empty_listing.html").read_text())
    rsps.add(responses.GET, TOWN, body=(FIX / f"stonington_page_day{day}.html").read_text())
    # Notice PDFs for in-area test properties
    rsps.add(responses.GET, re.compile(r".*TEST-12-Example-Road.*\.pdf"), body=make_notice_pdf(
        "Estate of Jane Example", "12 Example Road, Pawcatuck CT", "10:00 a.m. on February 10, 2027",
        "$6,412.55", ["Estate of Jane Example, 12 Example Road, Pawcatuck CT"]))
    rsps.add(responses.GET, re.compile(r".*TEST-40-Sample-Lane.*\.pdf"), body=make_notice_pdf(
        "Sample Holdings, LLC", "40 Sample Lane, Stonington CT", "10:00 a.m. on February 10, 2027",
        "$18,900.00", ["Sample Holdings, LLC", "Shoreline Savings Bank, Mortgagee"]))
    rsps.add(responses.GET, re.compile(r".*TEST-7-Demo-Hill.*\.pdf"), body=make_notice_pdf(
        "Demo Ventures LLC", "7 Demo Hill, North Stonington CT", "1:00 p.m. on March 3, 2027",
        "$3,100.00", ["Demo Ventures LLC, c/o Agent, 1 Main St, Hartford CT"]))
    rsps.add(responses.GET, re.compile(r".*Notice-of-Sale-of-Real-Estate.*\.pdf"), body=make_notice_pdf(
        "Somebody", "99 Other Road, Stonington CT", "Feb 2027", "$1,000.00", ["Somebody"]))
    # Geocoder: put Stonington/North Stonington properties ~15-20 mi from East Lyme, others far away
    def geo(req):
        near = "Stonington" in req.url or "Pawcatuck" in req.url
        coords = {"x": -71.90, "y": 41.37} if near else {"x": -73.4, "y": 41.7}
        return 200, {}, json.dumps({"result": {"addressMatches": [{"coordinates": coords}]}})
    rsps.add_callback(responses.GET, re.compile(r"https://geocoding\.geo\.census\.gov/.*"), callback=geo)
    rsps.add(responses.GET, re.compile(r"https://hazards\.fema\.gov/.*"),
             json={"features": [{"attributes": {"FLD_ZONE": "X", "ZONE_SUBTY": "AREA OF MINIMAL FLOOD HAZARD",
                                                "SFHA_TF": "F", "STATIC_BFE": -9999}}]})

    def cama(req):
        u = req.url.upper()
        if "12%20EXAMPLE" in u or "12+EXAMPLE" in u:
            return 200, {}, json.dumps([cama_row("12 EXAMPLE RD")])
        if "40%20SAMPLE" in u or "40+SAMPLE" in u:
            return 200, {}, json.dumps([cama_row("40 SAMPLE LN", owner="SAMPLE HOLDINGS LLC",
                                                 mail="40 SAMPLE LN", state="CT")])
        return 200, {}, "[]"
    rsps.add_callback(responses.GET, re.compile(rf".*/resource/{ctdata.CAMA_ID}\.json.*"), callback=cama)
    rsps.add(responses.GET, re.compile(r".*/resource/5mzw-sjtu\.json.*"),
             json=[{"salesratio": str(0.5 + i / 1000)} for i in range(40)])
    rsps.add(responses.GET, re.compile(r".*/resource/n7gp-d28j\.json.*"),
             json=[{"name": "X", "status": "Dissolved", "business_type": "LLC"}])


def make_run(tmp_path, cfg, day):
    n = Notifier(dry_run=True)
    http = Http(delay=0, retries=0)
    return Run(cfg, http, n, tmp_path, today=date(2027, 1, 2)), n


def test_two_days(tmp_path, cfg):
    ctdata._ratio_cache.clear()
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        mock_world(rsps, 1)
        run, n = make_run(tmp_path, cfg, 1)
        run.run()
    props = json.loads((tmp_path / "data" / "properties.json").read_text())
    # First run: only the setup summary is sent
    assert [m["title"] for m in n.sent] == ["Tax sale tracker is set up"]
    assert "2 in your area" in n.sent[0]["message"]
    ex = next(p for p in props.values() if p["address"] == "12 Example Road")
    assert ex["in_area"] and ex["amount_due"] == 6412.55 and 400000 < ex["est_value"] < 410000
    assert "estate" in ex["flags"] and "out_of_state_owner" in ex["flags"]
    assert ex["verdict"] == "Deed possible: research now"
    sample = next(p for p in props.values() if p["address"] == "40 Sample Lane")
    assert {"mortgage_of_record", "owner_occupied", "entity_inactive"} <= set(sample["flags"])
    kent = next(p for p in props.values() if p["town"] == "Kent")
    assert not kent["in_area"] and "score" not in kent          # out of area: not researched
    # Privacy: no names or mailing addresses in committed files
    blob = (tmp_path / "data" / "properties.json").read_text()
    assert "Jane Example" not in blob and "PO BOX 9" not in blob and "SAMPLE HOLDINGS" not in blob
    assert (tmp_path / "docs" / "index.html").exists() and (tmp_path / "data" / "properties.csv").exists()

    # ---- Day 2
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        mock_world(rsps, 2)
        run, n = make_run(tmp_path, cfg, 2)
        run.run()
    titles = [m["title"] for m in n.sent]
    assert any(t.startswith("New tax sale: 7 Demo Hill, North Stonington") for t in titles), titles
    assert any(t.startswith("Removed: 40 Sample Lane") for t in titles), titles
    assert any(t.startswith("New tax-sale item: Stonington") for t in titles), titles
    assert not any("Kent" in t for t in titles)                   # out-of-area date change: silent
    props = json.loads((tmp_path / "data" / "properties.json").read_text())
    kent = next(p for p in props.values() if p["town"] == "Kent")
    assert kent["sale_date"] == "2027-01-26"
    demo = next(m for m in n.sent if m["title"].startswith("New tax sale: 7 Demo Hill"))
    assert "Taxpayer: Demo Ventures LLC" in demo["message"] and demo["click"].endswith(".pdf")
    events = (tmp_path / "data" / "events.jsonl").read_text()
    assert '"kind": "removed"' in events and '"kind": "date_changed"' in events

    # ---- Day 3: broken page must not wipe the database
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        mock_world(rsps, 2)
        rsps.replace(responses.GET, UP, body=(FIX / "empty_listing.html").read_text())
        run, n = make_run(tmp_path, cfg, 3)
        run.run()
        run, n2 = make_run(tmp_path, cfg, 3)
        run.run()
    props = json.loads((tmp_path / "data" / "properties.json").read_text())
    assert sum(p["status"] == "scheduled" for p in props.values()) >= 8
    assert not any("cttaxsales" in m["title"] for m in n.sent)        # 1st failure: quiet
    assert any("cttaxsales" in m["title"] for m in n2.sent)           # 2nd in a row: alert


def test_workflow_and_files_exist():
    assert (ROOT / ".github" / "workflows" / "daily.yml").exists()
    shutil.which("python")
