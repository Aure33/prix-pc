"""Prix et disponibilité d'une fiche produit : JSON-LD schema.org, sinon microdonnées."""
import json
import re
from html import unescape
from urllib.parse import urlparse

from prixpc import http

LD_RE = re.compile(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', re.S | re.I)
META_PRICE_RE = [
    re.compile(r'<meta[^>]*itemprop=["\']price["\'][^>]*content=["\']([^"\']+)', re.I),
    re.compile(r'<meta[^>]*property=["\']product:price:amount["\'][^>]*content=["\']([^"\']+)', re.I),
]
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)

IN_STOCK = {"instock", "limitedavailability", "onlineonly", "instoreonly"}
OUT_OF_STOCK = {"outofstock", "soldout", "discontinued", "preorder", "presale", "backorder"}

MERCHANTS = {
    "ldlc.com": "LDLC",
    "materiel.net": "Materiel.net",
    "topachat.com": "TopAchat",
    "alternate.fr": "Alternate",
    "rueducommerce.fr": "Rue du Commerce",
}


class ParseError(Exception):
    pass


def merchant_of(url):
    host = urlparse(url).netloc.lower()
    for domain, name in MERCHANTS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return host


def parse_price(value):
    """'1 234,56 €', '539.95', 433.0, '1.234,56' -> float ; None si illisible ou nul."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    s = re.sub(r"[^\d,.]", "", str(value))
    if not s:
        return None
    if "," in s and "." in s:
        # le dernier séparateur est la décimale
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if v > 0 else None


def _availability(value):
    """True / False / None (inconnu) à partir d'une URL ou d'un nom schema.org."""
    if not value:
        return None
    key = str(value).rstrip("/").rsplit("/", 1)[-1].lower()
    if key in IN_STOCK:
        return True
    if key in OUT_OF_STOCK:
        return False
    return None


def _nodes(data):
    """Tous les dictionnaires d'un JSON-LD, en descendant dans les listes et @graph."""
    if isinstance(data, list):
        for d in data:
            yield from _nodes(d)
    elif isinstance(data, dict):
        yield data
        if "@graph" in data:
            yield from _nodes(data["@graph"])


def _types(node):
    t = node.get("@type", [])
    return {x.lower() for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)}


def _offers(product):
    """Liste de (prix, dispo) pour un nœud Product."""
    raw = product.get("offers")
    out = []
    for o in _nodes(raw) if raw else []:
        types = _types(o)
        if "aggregateoffer" in types:
            price = parse_price(o.get("lowPrice") or o.get("price"))
        else:
            price = parse_price(o.get("price"))
            if price is None and isinstance(o.get("priceSpecification"), dict):
                price = parse_price(o["priceSpecification"].get("price"))
        currency = o.get("priceCurrency")
        if price is not None and currency in (None, "", "EUR"):
            out.append((price, _availability(o.get("availability"))))
    return out


def _load_ld(raw):
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # certains sites laissent des retours à la ligne bruts dans les chaînes
        try:
            return json.loads(re.sub(r"[\r\n\t]+", " ", raw))
        except json.JSONDecodeError:
            return None


def parse(html):
    """Renvoie {'name', 'price', 'in_stock'} ; lève ParseError si aucun prix trouvé.

    in_stock vaut None quand la page ne précise pas la disponibilité."""
    for block in LD_RE.findall(html):
        data = _load_ld(unescape(block) if "&quot;" in block else block)
        if data is None:
            continue
        for node in _nodes(data):
            types = _types(node)
            if not types & {"product", "productgroup"}:
                continue
            offers = _offers(node)
            if not offers:
                continue
            # plusieurs offres (marketplace) : la moins chère parmi celles disponibles
            available = [o for o in offers if o[1] is not False] or offers
            price, stock = min(available, key=lambda o: o[0])
            return {"name": str(node.get("name") or "").strip(), "price": price, "in_stock": stock}
    for rx in META_PRICE_RE:
        m = rx.search(html)
        if m and parse_price(m.group(1)):
            title = TITLE_RE.search(html)
            return {"name": unescape(title.group(1)).strip() if title else "",
                    "price": parse_price(m.group(1)), "in_stock": None}
    title = TITLE_RE.search(html)
    hint = unescape(title.group(1)).strip()[:80] if title else "sans titre"
    raise ParseError(f"aucun prix sur la page ({hint})")


def fetch(url):
    """Télécharge et lit une fiche. Ne lève jamais : renvoie un dict avec 'error' en cas d'échec."""
    try:
        res = parse(http.get_text(url))
        res["error"] = None
        return res
    except Exception as e:  # noqa: BLE001 — une fiche cassée ne doit pas arrêter le run
        return {"name": "", "price": None, "in_stock": None, "error": f"{type(e).__name__}: {e}"[:300]}
