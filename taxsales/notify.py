"""ntfy push notifications (JSON publish, so titles can hold any characters).

Environment:
  NTFY_TOPIC   required to send; a long random topic name acts as the secret
  NTFY_SERVER  default https://ntfy.sh
  NTFY_TOKEN   optional access token (for a self-hosted or reserved topic)
"""
from __future__ import annotations

import os
from urllib.parse import quote_plus

import requests


class Notifier:
    def __init__(self, dry_run: bool = False, topic: str | None = None, server: str | None = None):
        self.topic = os.environ.get("NTFY_TOPIC", "").strip() or (topic or "").strip()
        self.server = (os.environ.get("NTFY_SERVER", "").strip() or server or "https://ntfy.sh").rstrip("/")
        self.token = os.environ.get("NTFY_TOKEN", "").strip()
        self.dry_run = dry_run or not self.topic
        self.sent: list[dict] = []

    def send(self, title: str, message: str, priority: int = 3, tags: list[str] | None = None,
             click: str | None = None, actions: list[dict] | None = None) -> None:
        body = {"topic": self.topic or "(unset)", "title": title[:250], "message": message[:3900],
                "priority": priority, "tags": tags or []}
        if click:
            body["click"] = click
        if actions:
            body["actions"] = actions[:3]
        self.sent.append(body)
        if self.dry_run:
            print(f"[ntfy dry-run] p{priority} {title}\n{message}\n")
            return
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        r = requests.post(self.server, json=body, headers=headers, timeout=20)
        r.raise_for_status()


def _money(x) -> str:
    return f"${x:,.0f}" if isinstance(x, (int, float)) else "?"


def property_message(p: dict, include_names: bool, personal: dict | None) -> tuple[str, str, list[dict]]:
    e = p.get("enrichment", {})
    cama = e.get("cama") or {}
    lines = []
    when = p.get("sale_date") or "date TBA"
    if p.get("sale_time"):
        when += f" {p['sale_time']}"
    lines.append(f"Sale: {when}" + (f" at {p['location']}" if p.get("location") else ""))
    lines.append(f"Amount due: {_money(p.get('amount_due'))}  |  Est. value: {_money(p.get('est_value'))}")
    if p.get("deposit"):
        lines.append(f"Bidder deposit: {_money(p['deposit'])} certified funds (see notice for payee)")
    if cama:
        bits = [cama.get("state_use_description"), cama.get("style_desc")]
        if cama.get("living_area") and cama.get("living_area") not in ("0", "0.0"):
            bits.append(f"{float(cama['living_area']):,.0f} sf")
        if cama.get("land_acres"):
            bits.append(f"{float(cama['land_acres']):g} ac")
        if cama.get("ayb") and cama.get("ayb") not in ("0", "0.0"):
            bits.append(f"built {float(cama['ayb']):.0f}")
        lines.append(" · ".join(b for b in bits if b))
    fl = e.get("flood") or {}
    if fl.get("zone"):
        lines.append(f"Flood zone: {fl['zone']}" + (" (SFHA)" if fl.get("sfha") else ""))
    if p.get("distance_mi") is not None:
        lines.append(f"{p['distance_mi']:.0f} mi from home")
    if include_names and personal:
        if personal.get("taxpayer"):
            lines.append(f"Taxpayer: {personal['taxpayer']}")
        tp = (personal.get("taxpayer") or "").lower()
        others = [x for x in personal.get("persons_notified", []) if x and not (tp and x.lower().startswith(tp))]
        if others:
            lines.append("Notified: " + "; ".join(others[:5]))
    if p.get("flag_text"):
        lines.append("Flags: " + "; ".join(p["flag_text"]))
    lines.append(f"Score {p.get('score', '?')}/100: {p.get('verdict', '')}")
    title = f"{p['address']}, {p['town']}"
    maps = f"https://www.google.com/maps/search/?api=1&query={quote_plus(p['address'] + ', ' + p['town'] + ', CT')}"
    actions = [{"action": "view", "label": "Notice", "url": p["notice_url"]},
               {"action": "view", "label": "Map", "url": maps}]
    if cama.get("cama_site_link"):
        actions.append({"action": "view", "label": "Assessor", "url": cama["cama_site_link"]})
    return title, "\n".join(lines), actions
