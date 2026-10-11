"""Deals Dealabs par pièce : recherche du site, lue dans les données JSON de la page.

Dealabs voit aussi Amazon, Cdiscount, Fnac… que le script ne peut pas lire en direct."""
import html
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus

from prixpc import http

SEARCH = "https://www.dealabs.com/search?q={}"
# Dealabs retrouve le deal par son numéro (301 vers l'URL complète) : lien court, embed plus léger
DEAL_URL = "https://www.dealabs.com/bons-plans/deal-{}"
VUE_RE = re.compile(r"data-vue3='([^']*)'|data-vue3=\"([^\"]*)\"")


def parse_search(page):
    """Deals d'une page de recherche : titre, prix, date, expiré, marchand, température, lien."""
    deals = []
    for a, b in VUE_RE.findall(page):
        try:
            data = json.loads(html.unescape(a or b))
        except (json.JSONDecodeError, TypeError):
            continue
        t = (data.get("props") or {}).get("thread") if isinstance(data, dict) else None
        if not t or t.get("type") != "Deal" or not t.get("price") or t.get("isLocal"):
            continue
        try:
            when = datetime.fromtimestamp(int(t["publishedAt"]), timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        deals.append({
            "id": str(t.get("threadId")),
            "title": str(t.get("title") or "").strip(),
            "price": float(t["price"]),
            "when": when,
            "expired": bool(t.get("isExpired")),
            "merchant": (t.get("merchant") or {}).get("merchantName"),
            "temperature": t.get("temperature"),
            "url": DEAL_URL.format(t.get("threadId")),
        })
    return deals


def _norm(s):
    """« RX 9070 XT » et « RX9070XT » doivent se correspondre : minuscules, sans espaces ni tirets."""
    return re.sub(r"[\s_\-]+", "", s.lower())


def relevant(deal, spec, cfg_deals, ref_price):
    title = _norm(deal["title"])
    if not all(_norm(w) in title for w in spec.get("must", [])):
        return False
    if any(_norm(w) in title for w in list(spec.get("exclude", [])) + list(cfg_deals.get("exclude", []))):
        return False
    if deal["merchant"] in cfg_deals.get("ignore_merchants", []):
        return False
    lo, hi = cfg_deals.get("band", [0.6, 1.3])
    # hors de la bande : PC complet, accessoire, autre capacité… même si le titre correspond
    return ref_price is None or lo * ref_price <= deal["price"] <= hi * ref_price


def lookup(cfg, report, since_ts=None, now=None):
    """Par pièce : deals actifs moins chers que notre meilleur prix, plus bas vu sur la
    période d'historique, nouveaux deals depuis le passage précédent. Renvoie (par_pièce, erreurs)."""
    cfg_deals = cfg.get("deals") or {}
    now = now or datetime.now(timezone.utc)
    since = (datetime.fromtimestamp(since_ts, timezone.utc) if since_ts else now - timedelta(hours=24))
    oldest = now - timedelta(days=cfg_deals.get("history_days", 90))
    out, errors = {}, []
    blocked = False
    for pid, part in report["parts"].items():
        specs = cfg["parts"][pid].get("dealabs")
        if not specs or blocked:
            continue
        ref = part["trend"]["now"]
        found = {}
        # une pièce peut avoir plusieurs recherches (ex. « RX 9070 » sans XT, ou « RTX 5070 » sans Ti)
        for spec in specs if isinstance(specs, list) else [specs]:
            try:
                page = http.get_text(SEARCH.format(quote_plus(spec["q"])))
            except Exception as e:  # noqa: BLE001 — Dealabs indisponible : le récap part quand même
                if "403" in str(e):
                    # vérification anti-robot (Cloudflare) sur l'IP : inutile d'insister ce passage-ci
                    errors.append("bloqué par la vérification anti-robot (403)")
                    blocked = True
                    break
                errors.append(f"{spec['q']}: {type(e).__name__}")
                continue
            for d in parse_search(page):
                if d["when"] >= oldest and relevant(d, spec, cfg_deals, ref):
                    found[d["id"]] = d
        if blocked:
            break
        deals = sorted(found.values(), key=lambda d: d["price"])
        out[pid] = {
            "active": [d for d in deals if not d["expired"] and (ref is None or d["price"] < ref)],
            "low": deals[0] if deals else None,
            "new": sorted((d for d in deals if d["when"] > since), key=lambda d: d["when"], reverse=True),
        }
    return out, errors
