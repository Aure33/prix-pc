"""Bons plans Dealabs : flux RSS par groupe, filtrés par mots-clés."""
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from prixpc import http

FEED = "https://www.dealabs.com/rss/groupe/{}"
PEPPER = "{http://www.pepper.com/rss}merchant"


def parse_feed(xml_text):
    items = []
    for it in ET.fromstring(xml_text).iter("item"):
        merchant = it.find(PEPPER)
        try:
            when = parsedate_to_datetime(it.findtext("pubDate"))
        except (TypeError, ValueError):
            when = None
        items.append({
            "title": (it.findtext("title") or "").strip(),
            "url": (it.findtext("link") or "").strip(),
            "when": when,
            "merchant": merchant.get("name") if merchant is not None else None,
            "price": merchant.get("price") if merchant is not None else None,
        })
    return items


def _matches(title, keywords):
    t = title.lower()
    # « 5070 Ti » ne doit pas matcher « 5070 » seul : mot-clé entier, bornes de mot
    return any(re.search(r"(?<![\w])" + re.escape(k.lower()) + r"(?![\w])", t) for k in keywords)


def find(cfg, now=None, max_items=5):
    """Deals des dernières `hours` heures dont le titre contient un mot-clé suivi.

    Renvoie (deals, erreurs) ; une erreur de flux ne fait jamais échouer le run."""
    dcfg = cfg.get("deals") or {}
    if not dcfg.get("feeds"):
        return [], []
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(hours=dcfg.get("hours", 26))
    seen, deals, errors = set(), [], []
    for feed in dcfg["feeds"]:
        try:
            items = parse_feed(http.get_text(FEED.format(feed)))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{feed}: {type(e).__name__}")
            continue
        for it in items:
            if it["url"] in seen or not it["when"] or it["when"] < since:
                continue
            if any(_matches(it["title"], [x]) for x in dcfg.get("exclude", [])):
                continue
            if _matches(it["title"], dcfg["keywords"]):
                seen.add(it["url"])
                deals.append(it)
    deals.sort(key=lambda d: d["when"], reverse=True)
    return deals[:max_items], errors
