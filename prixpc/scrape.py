"""Prix et disponibilité d'une fiche produit : JSON-LD schema.org, sinon microdonnées.

Amazon n'a pas de JSON-LD : sa fiche est lue à part (buybox, vendeur, frais de livraison)."""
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
MICRO_STOCK_RE = re.compile(r'itemprop=["\']availability["\'][^>]*(?:href|content)=["\']([^"\']+)', re.I)
# Jacob : « 100 Stück verfügbar » dans le bloc de livraison de la fiche (pas dans les suggestions)
JACOB_BLOCK_RE = re.compile(r'class="jacob-detail-delivery-info\b(.{0,2500})', re.S)

AMAZON_PRICE_RE = re.compile(r'"desktop_buybox_group_1":\[\{[^}]*?"priceAmount":([0-9.]+)')
AMAZON_SELLER_RE = re.compile(r'odf-feature-text-desktop-merchant-info".{0,400}?offer-display-feature-text-message">'
                              r'\s*([^<]+?)\s*<', re.S)
AMAZON_SHIP_RE = re.compile(r'data-csa-c-delivery-price="([^"]*)"')
AMAZON_WHERE_RE = re.compile(r'id="glow-ingress-line2"[^>]*>\s*([^<]*)')
AMAZON_TITLE_RE = re.compile(r'id="productTitle"[^>]*>\s*([^<]+?)\s*<')
FREE_RE = re.compile(r"gratuit|gratis|kostenlos|free", re.I)
FRANCE_RE = re.compile(r"franc|frankr", re.I)

IN_STOCK = {"instock", "limitedavailability", "onlineonly", "instoreonly"}
OUT_OF_STOCK = {"outofstock", "soldout", "discontinued", "preorder", "presale", "backorder"}

MERCHANTS = {
    "ldlc.com": "LDLC",
    "materiel.net": "Materiel.net",
    "topachat.com": "TopAchat",
    "alternate.fr": "Alternate",
    "rueducommerce.fr": "Rue du Commerce",
    "amazon.fr": "Amazon.fr",
    # étranger (livrent en France)
    "amazon.de": "Amazon.de",
    "amazon.es": "Amazon.es",
    "amazon.it": "Amazon.it",
    "jacob.de": "Jacob",
    "arlt.com": "Arlt",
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


def parse_amazon(html, domestic):
    """Offre de la buybox, retenue seulement si elle est vendue par Amazon lui-même.

    Hors Amazon.fr, la fiche doit aussi être servie pour une livraison en France : prix et frais
    de port sont alors ceux d'une commande livrée en France. Sans offre Amazon (vendeurs tiers
    seulement, indisponible), price vaut None et in_stock False : ce n'est pas une erreur."""
    if "validateCaptcha" in html or "/errors/validateCaptcha" in html:
        raise RuntimeError("captcha Amazon")
    title = AMAZON_TITLE_RE.search(html) or TITLE_RE.search(html)
    name = unescape(title.group(1)).strip() if title else ""
    none = {"name": name, "price": None, "in_stock": False, "shipping": None}
    if not domestic:
        where = AMAZON_WHERE_RE.search(html)
        if not where or not FRANCE_RE.search(where.group(1)):
            raise ParseError("fiche Amazon non servie pour une livraison en France")
    price, seller = AMAZON_PRICE_RE.search(html), AMAZON_SELLER_RE.search(html)
    if not price or not seller or not seller.group(1).startswith("Amazon"):
        return none
    if 'id="add-to-cart-button"' not in html:
        return none
    ship = AMAZON_SHIP_RE.search(html)
    shipping = None
    if ship and ship.group(1).strip():
        shipping = 0.0 if FREE_RE.search(ship.group(1)) else parse_price(ship.group(1))
    return {"name": name, "price": float(price.group(1)), "in_stock": True, "shipping": shipping}


def _stock_fallback(html, host):
    """Disponibilité quand le JSON-LD ne la donne pas : microdonnées, puis règle propre au marchand."""
    m = MICRO_STOCK_RE.search(html)
    if m and _availability(m.group(1)) is not None:
        return _availability(m.group(1))
    if host.endswith("jacob.de"):
        block = JACOB_BLOCK_RE.search(html)
        text = block.group(1) if block else ""
        n = re.search(r"(\d+)\s*Stück verfügbar", text)
        if n:
            return int(n.group(1)) > 0
        if re.search(r"sofort lieferbar", text, re.I):
            return True
        if re.search(r"nicht (?:lieferbar|verfügbar)|unbekannt|ausverkauft", text, re.I):
            return False
    return None


def parse(html, url=""):
    """Renvoie {'name', 'price', 'in_stock', 'shipping'} ; lève ParseError si aucun prix trouvé.

    in_stock vaut None quand la page ne précise pas la disponibilité ; shipping (frais de
    livraison en France) vaut None quand la fiche ne le dit pas."""
    host = urlparse(url).netloc.lower()
    if re.search(r"(^|\.)amazon\.[a-z.]+$", host):
        return parse_amazon(html, domestic=host.endswith("amazon.fr"))
    res = _parse_generic(html)
    if res["in_stock"] is None:
        res["in_stock"] = _stock_fallback(html, host)
    res["shipping"] = None
    return res


def _parse_generic(html):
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
        res = parse(http.get_text(url), url)
        res["error"] = None
        return res
    except Exception as e:  # noqa: BLE001 — une fiche cassée ne doit pas arrêter le run
        return {"name": "", "price": None, "in_stock": None, "shipping": None,
                "error": f"{type(e).__name__}: {e}"[:300]}
