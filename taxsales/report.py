"""Writes data/properties.csv and docs/index.html (a static, filterable table for GitHub Pages)."""
from __future__ import annotations

import csv
import html
from pathlib import Path

COLUMNS = ["town", "address", "status", "sale_date", "sale_time", "amount_due", "est_value", "score",
           "verdict", "in_area", "distance_mi", "flood_zone", "flags", "notice_url", "assessor_url",
           "first_seen", "last_changed"]


def rows(properties: dict) -> list[dict]:
    out = []
    for p in properties.values():
        e = p.get("enrichment", {})
        out.append({
            "town": p.get("town"), "address": p.get("address"), "status": p.get("status"),
            "sale_date": p.get("sale_date") or "", "sale_time": p.get("sale_time") or "",
            "amount_due": p.get("amount_due") or "", "est_value": p.get("est_value") or "",
            "score": p.get("score") if p.get("score") is not None else "", "verdict": p.get("verdict") or "",
            "in_area": "yes" if p.get("in_area") else "", "distance_mi": p.get("distance_mi") or "",
            "flood_zone": (e.get("flood") or {}).get("zone") or "",
            "flags": "; ".join(p.get("flags") or []), "notice_url": p.get("notice_url"),
            "assessor_url": (e.get("cama") or {}).get("cama_site_link") or "",
            "first_seen": p.get("first_seen"), "last_changed": p.get("last_changed"),
        })
    out.sort(key=lambda r: (r["status"] != "scheduled", r["sale_date"] or "9999", r["town"] or "", r["address"] or ""))
    return out


def write_csv(properties: dict, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows(properties))


def _money(v):
    return f"${float(v):,.0f}" if v not in ("", None) else ""


def write_html(properties: dict, path: Path, meta: dict, health: dict, home: str) -> None:
    rs = rows(properties)
    trs = []
    for r in rs:
        links = f'<a href="{html.escape(r["notice_url"] or "")}">notice</a>'
        if r["assessor_url"]:
            links += f' · <a href="{html.escape(r["assessor_url"])}">assessor</a>'
        trs.append(
            f'<tr data-area="{1 if r["in_area"] else 0}" data-status="{html.escape(r["status"] or "")}">'
            f'<td>{html.escape(r["town"] or "")}</td><td>{html.escape(r["address"] or "")}</td>'
            f'<td>{html.escape(r["status"] or "")}</td><td>{html.escape(r["sale_date"])}</td>'
            f'<td class="n">{_money(r["amount_due"])}</td><td class="n">{_money(r["est_value"])}</td>'
            f'<td class="n">{r["score"]}</td><td>{html.escape(r["verdict"])}</td>'
            f'<td>{html.escape(r["flood_zone"])}</td><td class="fl">{html.escape(r["flags"])}</td>'
            f'<td>{links}</td></tr>')
    bad = [k for k, v in health.items() if not v.get("ok")]
    health_html = ("<p class='warn'>Sources failing: " + html.escape(", ".join(bad)) + "</p>") if bad else ""
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CT tax sale watch</title>
<style>
body{{font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;margin:24px;color:#1d1d1f;background:#fafaf8}}
h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#666;margin:0 0 16px}}
.controls{{display:flex;gap:16px;align-items:center;margin-bottom:12px;flex-wrap:wrap}}
input[type=search]{{padding:6px 10px;border:1px solid #ccc;border-radius:6px;min-width:240px}}
table{{border-collapse:collapse;width:100%;background:#fff}} th,td{{padding:6px 8px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}}
th{{position:sticky;top:0;background:#f2f2ef;font-weight:600}} td.n{{text-align:right;font-variant-numeric:tabular-nums}}
td.fl{{color:#555;font-size:12px;max-width:340px}} .warn{{color:#a33;font-weight:600}}
@media (prefers-color-scheme:dark){{body{{background:#161616;color:#eee}}table{{background:#1e1e1e}}th{{background:#262626}}td{{border-color:#2c2c2c}}td.fl,.sub{{color:#aaa}}a{{color:#8ab4f8}}}}
</style></head><body>
<h1>Connecticut tax sales</h1>
<p class="sub">Area: {html.escape(home)} · last run {html.escape(str(meta.get("last_run", "")))} · {len(rs)} properties tracked.
Scores are a triage heuristic, not an appraisal or legal advice.</p>{health_html}
<div class="controls"><label><input type="checkbox" id="area" checked> In my area only</label>
<label><input type="checkbox" id="sched" checked> Scheduled only</label>
<input type="search" id="q" placeholder="Filter by town, address, flag"></div>
<table><thead><tr><th>Town</th><th>Address</th><th>Status</th><th>Sale date</th><th>Due</th><th>Est. value</th>
<th>Score</th><th>Verdict</th><th>Flood</th><th>Flags</th><th>Links</th></tr></thead><tbody>
{''.join(trs)}
</tbody></table>
<script>
const area=document.getElementById('area'),sched=document.getElementById('sched'),q=document.getElementById('q');
function f(){{const t=q.value.toLowerCase();for(const r of document.querySelectorAll('tbody tr')){{
const ok=(!area.checked||r.dataset.area==='1')&&(!sched.checked||r.dataset.status==='scheduled')&&(!t||r.textContent.toLowerCase().includes(t));
r.style.display=ok?'':'none';}}}}
[area,sched,q].forEach(e=>e.addEventListener('input',f));f();
</script></body></html>
"""
    path.write_text(doc, encoding="utf-8")


def write_all(store, root: Path, cfg: dict) -> None:
    (root / "docs").mkdir(exist_ok=True)
    write_csv(store.properties, store.dir / "properties.csv")
    write_html(store.properties, root / "docs" / "index.html", store.meta, store.health, cfg["home"]["name"])
    (root / "docs" / ".nojekyll").write_text("")
