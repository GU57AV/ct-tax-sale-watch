"""One daily run: fetch -> diff -> enrich -> score -> notify -> save."""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from pathlib import Path

from . import notice_parser, report
from .enrich import ctdata, geo
from .notify import Notifier, property_message
from .score import FLAG_TEXT, compute_flags, estimate_value, score
from .sources import cttaxsales, town_pages
from .store import Store, now_iso
from .util import haversine_miles

log = logging.getLogger("taxsales")
ACTIVE = ("scheduled",)


class Run:
    def __init__(self, cfg: dict, http, notifier: Notifier, root: Path, today: date | None = None,
                 enrich: bool = True):
        self.cfg, self.http, self.n, self.root = cfg, http, notifier, Path(root)
        self.today = today or date.today()
        self.enrich_on = enrich and cfg.get("enrichment", {}).get("enabled", True)
        self.store = Store(self.root / "data", cfg.get("privacy", {}).get("store_personal_details", False))
        self.alert_towns = {t.lower() for t in cfg.get("alert_towns", [])}
        self.ncfg = cfg.get("notify", {})
        self.first_run = not self.store.meta.get("initialized")
        self.personal: dict[str, dict] = {}   # in-memory only unless store_personal_details
        self.summary = {"new": [], "changed": [], "removed": [], "town_docs": [], "health": []}

    # ------------------------------------------------------------------ helpers
    def health(self, name: str, ok: bool, error: str | None = None, alert_title: str | None = None) -> None:
        h = self.store.health.setdefault(name, {})
        was_ok = h.get("ok", True)
        h["ok"] = ok
        h["last_check"] = now_iso()
        if ok:
            h["last_ok"] = h["last_check"]
            h["consecutive_failures"] = 0
            h.pop("last_error", None)
            if not was_ok and h.get("alerted"):
                self._send("Source recovered: " + name, "Back to normal.", 2, ["white_check_mark"])
                h["alerted"] = None
            return
        h["consecutive_failures"] = h.get("consecutive_failures", 0) + 1
        h["last_error"] = (error or "")[:300]
        every = self.ncfg.get("health_alert_every_days", 3)
        last = h.get("alerted")
        due = not last or (datetime.now(timezone.utc) - datetime.fromisoformat(last)).days >= every
        # Wait for 2 consecutive failures before alerting (sites have brief outages).
        if h["consecutive_failures"] >= 2 and due:
            self._send(alert_title or f"Source failing: {name}",
                       f"{error}\nFailures in a row: {h['consecutive_failures']}. Check the URL in config.yaml.",
                       3, ["warning"])
            h["alerted"] = now_iso()
        self.summary["health"].append(name)

    def _send(self, title, msg, prio=3, tags=None, click=None, actions=None):
        if not self.ncfg.get("enabled", True):
            return
        try:
            self.n.send(title, msg, prio, tags, click, actions)
        except Exception as e:  # never fail the run because a push failed
            log.warning("ntfy send failed: %s", e)

    def in_area(self, p: dict) -> bool:
        towns = {(p.get("town") or "").lower(), (p.get("property_town") or "").lower()}
        if towns & self.alert_towns:
            return True
        d = p.get("distance_mi")
        return d is not None and d <= self.cfg.get("alert_radius_miles", 0)

    # ---------------------------------------------------------------- enrichment
    def enrich(self, p: dict) -> None:
        e = p.setdefault("enrichment", {})
        errors = e.setdefault("errors", {})
        ecfg = self.cfg.get("enrichment", {})
        personal = self.personal.setdefault(p["key"], {})

        def attempt(name, fn):
            try:
                return fn()
            except Exception as ex:  # noqa: BLE001
                errors[name] = f"{type(ex).__name__}: {ex}"[:200]
                return None

        # Notice PDF
        notice = {}
        if p.get("notice_url", "").lower().endswith(".pdf"):
            data = attempt("notice_pdf", lambda: self.http.get(p["notice_url"]).content)
            if data:
                notice = attempt("notice_parse", lambda: notice_parser.parse_notice_pdf(data)) or {}
        p["amount_due"] = notice.get("amount_due") or p.get("amount_due")
        p["amount_due_through"] = notice.get("amount_due_through")
        p["deposit"] = notice.get("deposit")
        p["minimum_bid"] = notice.get("minimum_bid")
        if notice.get("volume"):
            p["deed_ref"] = f"Vol {notice['volume']} Pg {notice['page']}"
        p["surviving_liens"] = [{"amount": l.get("amount")} for l in notice.get("surviving_liens", [])]
        personal["taxpayer"] = notice.get("taxpayer")
        personal["persons_notified"] = notice.get("persons_notified", [])

        town = p.get("property_town") or p["town"]
        alt = [p["town"]] + (["Groton"] if town == "Stonington" else ["Stonington"] if town == "Groton" else [])
        if ecfg.get("cama", True):
            e["cama_attempted"] = True
            cama = attempt("cama", lambda: ctdata.cama_lookup(self.http, town, p["address"], alt))
            if cama:
                personal.update({"cama_owner": cama.pop("owner", None), "co_owner": cama.pop("co_owner", None),
                                 "mailing_address": cama.pop("mailing_address", None),
                                 "mailing_city": cama.pop("mailing_city", None),
                                 "mailing_state": cama.pop("mailing_state", None)})
                e["cama"] = cama
        if ecfg.get("sales_ratio", True):
            e["town_sales_ratio"] = attempt("sales_ratio", lambda: ctdata.town_sales_ratio(self.http, town))
        if ecfg.get("business", True):
            from .score import ENTITY_RE
            name = personal.get("taxpayer") or personal.get("cama_owner") or ""
            m = ENTITY_RE.search(name)
            if m:
                # Trim notice extras like ", c/o ..." before matching the registry.
                biz_name = name.split(" c/o ")[0].split(", c/o")[0].strip()
                e["business"] = attempt("business", lambda: ctdata.business_status(self.http, biz_name))
        if ecfg.get("flood", True) and p.get("lat") is not None:
            e["flood"] = attempt("flood", lambda: geo.flood_zone(self.http, p["lat"], p["lon"]))

        p["flags"] = compute_flags(p, notice, personal)
        p["flag_text"] = [FLAG_TEXT.get(f, f) for f in p["flags"]]
        p["est_value"] = estimate_value(p)
        p["score"], p["verdict"] = score(p)
        p["enriched_at"] = now_iso()
        if self.store.store_personal:
            p["personal"] = personal

    def locate(self, p: dict) -> None:
        if p.get("lat") is not None or not self.cfg.get("enrichment", {}).get("geocode", True):
            return
        town = p.get("property_town") or p["town"]
        try:
            ll = geo.geocode(self.http, p["address"], town)
        except Exception as ex:  # noqa: BLE001
            p.setdefault("enrichment", {}).setdefault("errors", {})["geocode"] = str(ex)[:200]
            ll = None
        if ll:
            p["lat"], p["lon"] = ll
            h = self.cfg["home"]
            p["distance_mi"] = round(haversine_miles(h["lat"], h["lon"], *ll), 1)

    # ------------------------------------------------------------------- stages
    def process_cttaxsales(self) -> None:
        if not self.cfg["sources"].get("cttaxsales", {}).get("enabled", True):
            return
        try:
            res = cttaxsales.fetch(self.http, self.cfg)
        except Exception as ex:  # noqa: BLE001
            self.health("cttaxsales", False, f"{type(ex).__name__}: {ex}", "cttaxsales.com check failed")
            return
        props = self.store.properties
        upcoming = {i["key"]: i for i in res["upcoming"]}
        postponed = {i["key"]: i for i in res["postponed"]}
        completed = {i["key"]: i for i in res["completed"]}
        prev_active = [k for k, p in props.items() if p.get("status") in ACTIVE and p.get("source") == "cttaxsales"]

        # Guard against a broken page wiping everything.
        vanished = [k for k in prev_active if k not in upcoming]
        if prev_active and (not upcoming or (len(vanished) >= 5 and len(vanished) / len(prev_active) > 0.6)):
            self.health("cttaxsales", False,
                        f"Upcoming page parsed {len(upcoming)} properties but {len(vanished)} of "
                        f"{len(prev_active)} known ones vanished; not marking them removed.",
                        "cttaxsales.com page may have changed")
            vanished = []
        else:
            self.health("cttaxsales", True)

        for key, item in upcoming.items():
            self._upsert(item)
        for key, item in {**completed, **postponed}.items():
            if key not in upcoming:
                self._upsert(item)
        for key in vanished:
            if key in postponed or key in completed:
                continue
            p = props[key]
            sd = p.get("sale_date")
            if sd and sd < self.today.isoformat():
                self._status(p, "sale_held", "Sale date passed; check the town's post-sale notice")
            else:
                self._status(p, "removed", "No longer listed (usually paid in full or bankruptcy)")

        # Towns that announced a sale with properties not posted yet.
        seen_tba = set(self.store.meta.get("tba_seen", []))
        for town in res.get("tba", []):
            tag = f"{town}|{self.today.year}"
            if town.lower() in self.alert_towns and tag not in seen_tba and not self.first_run:
                self._send(f"Tax sale announced: {town}",
                           "Listed on cttaxsales.com with date TBA. Properties usually appear 5-8 weeks before the sale.",
                           3, ["calendar"], self.cfg["sources"]["cttaxsales"]["upcoming"])
            seen_tba.add(tag)
        self.store.meta["tba_seen"] = sorted(seen_tba)

    def _status(self, p: dict, status: str, why: str) -> None:
        if p.get("status") == status:
            return
        old = p.get("status")
        p["status"] = status
        p["last_changed"] = now_iso()
        self.store.event(p["key"], status, f"{old} -> {status}: {why}")
        self.summary["removed" if status in ("removed", "completed", "sale_held") else "changed"].append(p["key"])
        if p.get("in_area") and not self.first_run:
            icon = {"removed": "x", "postponed": "hourglass", "completed": "hammer", "sale_held": "hammer",
                    "scheduled": "repeat"}.get(status, "information_source")
            self._send(f"{status.replace('_', ' ').title()}: {p['address']}, {p['town']}", why, 2, [icon],
                       p.get("notice_url"))

    def _upsert(self, item: dict) -> None:
        props = self.store.properties
        key = item["key"]
        p = props.get(key)
        if p is None:
            p = {**item, "first_seen": now_iso(), "last_changed": now_iso(), "enrichment": {}}
            props[key] = p
            self.store.event(key, "new", f"{item['status']} {item.get('sale_date')}")
            self.locate(p)
            p["in_area"] = self.in_area(p)
            if self.enrich_on and (p["in_area"] or self.ncfg.get("outside_area")):
                self.enrich(p)
            self.summary["new"].append(key)
            self._alert_new(p)
            return
        # Existing property
        p["last_seen"] = now_iso()
        if item.get("notice_url") and item["notice_url"] != p.get("notice_url"):
            p["notice_url"] = item["notice_url"]
            if p.get("in_area") and self.enrich_on:
                self.enrich(p)  # new notice = possibly new amount due / parties
        for f in ("sale_date", "sale_time", "location"):
            if item.get(f) and item[f] != p.get(f):
                old = p.get(f)
                p[f] = item[f]
                if f == "sale_date" and old:
                    self.store.event(key, "date_changed", f"{old} -> {item[f]}")
                    if p.get("in_area") and not self.first_run:
                        self._send(f"Sale date changed: {p['address']}, {p['town']}", f"{old} -> {item[f]}", 3,
                                   ["calendar"], p.get("notice_url"))
        if item["status"] != p.get("status"):
            why = {"scheduled": "Back on the upcoming list", "postponed": "Moved to postponed auctions",
                   "completed": "Listed under recently completed auctions"}.get(item["status"], "")
            self._status(p, item["status"], why)

    def _alert_new(self, p: dict) -> None:
        if self.first_run or p["status"] != "scheduled":
            return
        if not p["in_area"] and not self.ncfg.get("outside_area"):
            return
        title, msg, actions = property_message(p, self.ncfg.get("include_names", True), self.personal.get(p["key"]))
        hi = p["in_area"] and (p.get("score") or 0) >= self.ncfg.get("high_priority_score", 60)
        prio = 4 if hi else 3 if p["in_area"] else 2
        self._send("New tax sale: " + title, msg, prio, ["house"], p["notice_url"], actions)

    def process_town_pages(self) -> None:
        configured = {f"town:{p['town']}:{p['url']}" for p in self.cfg["sources"].get("town_pages") or []}
        for stale in [k for k in self.store.health if k.startswith("town:") and k not in configured]:
            del self.store.health[stale]  # page removed from config.yaml: forget its health record
        results = town_pages.fetch(self.http, self.cfg)
        docs = self.store.town_docs
        for r in results:
            name = f"town:{r['town']}:{r['url']}"
            if not r["ok"]:
                self.health(name, False, r.get("error"), f"Town page failing: {r['town']}")
                continue
            seeded = self.store.health.get(name, {}).get("last_ok") is not None
            self.health(name, True)
            for link in r["links"]:
                if link["url"] in docs:
                    docs[link["url"]]["last_seen"] = now_iso()
                    continue
                docs[link["url"]] = {"town": r["town"], "title": link["title"][:200], "page": r["url"],
                                     "first_seen": now_iso(), "last_seen": now_iso()}
                self.store.event(link["url"], "town_doc", f"{r['town']}: {link['title'][:120]}")
                if not seeded or self.first_run:
                    continue  # first look at this page: record what's there, don't alert
                self.summary["town_docs"].append(link["url"])
                msg = "" if link["context"].strip() == link["title"].strip() else link["context"][:500]
                if link["url"].lower().endswith(".pdf"):
                    try:
                        parsed = notice_parser.parse_notice_pdf(self.http.get(link["url"]).content)
                        if parsed.get("amount_due"):
                            msg += f"\nAmount due: ${parsed['amount_due']:,.0f}"
                        if parsed.get("address"):
                            msg += f"\nProperty: {parsed['address']}"
                        if parsed.get("addresses_found"):
                            msg += "\nAddresses: " + "; ".join(parsed["addresses_found"][:8])
                    except Exception as ex:  # noqa: BLE001
                        msg += f"\n(PDF not parsed: {type(ex).__name__})"
                self._send(f"New tax-sale item: {r['town']}", f"{link['title'][:150]}\n{msg}".strip(), 4,
                           ["page_facing_up"], link["url"])

    def reminders(self) -> None:
        if self.first_run:
            return
        days = set(self.ncfg.get("reminder_days", [7, 1]))
        for p in self.store.properties.values():
            if p.get("status") != "scheduled" or not p.get("in_area") or not p.get("sale_date"):
                continue
            left = (date.fromisoformat(p["sale_date"]) - self.today).days
            tag = f"{p['sale_date']}:{left}"
            if left in days and tag not in p.get("reminded", []):
                self._send(f"Sale in {left} day{'s' if left != 1 else ''}: {p['address']}, {p['town']}",
                           f"{p['sale_date']} {p.get('sale_time') or ''} at {p.get('location') or 'TBA'}\n"
                           f"Score {p.get('score', '?')}: {p.get('verdict', '')}", 3, ["alarm_clock"],
                           p.get("notice_url"))
                p.setdefault("reminded", []).append(tag)

    def run(self) -> dict:
        self.process_cttaxsales()
        self.process_town_pages()
        self.reminders()
        if self.first_run:
            area = [p for p in self.store.properties.values() if p.get("in_area") and p.get("status") == "scheduled"]
            lines = [f"{p['address']}, {p['town']} ({p.get('sale_date') or 'TBA'})" for p in
                     sorted(area, key=lambda x: x.get("sale_date") or "")][:15]
            self._send("Tax sale tracker is set up",
                       f"Tracking {len(self.store.properties)} properties statewide; {len(area)} in your area.\n"
                       + ("\n".join(lines) if lines else "None in your area right now.")
                       + f"\nWatching {len(self.store.town_docs)} existing town documents. "
                         "From now on you'll only get alerts for changes.", 3, ["tada"])
            self.store.meta["initialized"] = now_iso()
        self.store.save()
        report.write_all(self.store, self.root, self.cfg)
        return self.summary
