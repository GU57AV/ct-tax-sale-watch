"""Generic watcher for town websites.

Fetches each configured page, collects every link whose text or URL matches the
tax-sale keywords, and reports links not seen before. Works on WordPress, CivicPlus
and Drupal town sites without per-site code.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin, urldefrag

from bs4 import BeautifulSoup


def find_matching_links(html: str, base_url: str, keywords: str) -> list[dict]:
    pat = re.compile(keywords, re.I)
    soup = BeautifulSoup(html, "html.parser")
    for bad in soup.select("nav, header, footer, script, style"):
        bad.decompose()
    seen, out = set(), []
    for a in soup.find_all("a", href=True):
        href = urldefrag(urljoin(base_url, a["href"]))[0]
        if not href.startswith("http"):
            continue
        text = " ".join(a.get_text(" ").split())
        # Look at the link plus its surrounding block, since CivicPlus links are often just "View".
        ctx = " ".join((a.find_parent(["li", "p", "div", "tr"]) or a).get_text(" ").split())[:300]
        if not (pat.search(text) or pat.search(href) or (len(text) < 25 and pat.search(ctx))):
            continue
        if href in seen:
            continue
        seen.add(href)
        out.append({"url": href, "title": text or ctx[:120], "context": ctx})
    return out


def page_has_keyword_text(html: str, keywords: str) -> list[str]:
    """Return short snippets of page text mentioning a tax sale (for pages that inline notices)."""
    text = " ".join(BeautifulSoup(html, "html.parser").get_text(" ").split())
    snippets = []
    for m in re.finditer(keywords, text, re.I):
        s = text[max(0, m.start() - 120): m.end() + 180]
        snippets.append(s)
    return snippets[:5]


def fetch(http, cfg: dict) -> list[dict]:
    """Return one result per configured page: {town,url,ok,links,snippets,error}."""
    kw = cfg["sources"]["keywords"]
    results = []
    for page in cfg["sources"].get("town_pages") or []:
        res = {"town": page["town"], "url": page["url"], "ok": False, "links": [], "snippets": []}
        try:
            r = http.get(page["url"])
            res["links"] = find_matching_links(r.text, page["url"], kw)
            res["snippets"] = page_has_keyword_text(r.text, kw)
            res["ok"] = True
        except Exception as e:  # network/HTTP problems are reported as health issues
            res["error"] = f"{type(e).__name__}: {e}"[:300]
        results.append(res)
    return results
