"""Recherche d'un produit chez tous les marchands, pour trouver les URL à mettre dans config.yaml."""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from prixpc import http, scrape

# (url de recherche, motif des liens de fiches, préfixe à ajouter aux liens relatifs)
ENGINES = {
    "LDLC": ("https://www.ldlc.com/recherche/{q}/", r"/fiche/PB\d+\.html", "https://www.ldlc.com"),
    "Materiel.net": ("https://www.materiel.net/recherche/{q}/", r"/produit/\d+\.html", "https://www.materiel.net"),
    "TopAchat": ("https://www.topachat.com/search/{q}", r"/pages/detail2_[^\"'#?\s]*?_ref_est_in\d+\.html",
                 "https://www.topachat.com"),
    "Alternate": ("https://www.alternate.fr/listing.xhtml?q={q}",
                  r"https://www\.alternate\.fr/[^\"'#?\s]+/html/product/\d+", ""),
    "Rue du Commerce": ("https://www.rueducommerce.fr/recherche/{q}/", r"/p/m\d+\.html",
                        "https://www.rueducommerce.fr"),
}


def product_links(html, pattern, prefix, limit):
    seen = []
    for link in re.findall(pattern, html):
        url = link if link.startswith("http") else prefix + link
        if url not in seen:
            seen.append(url)
        if len(seen) >= limit:
            break
    return seen


def _search_one(merchant, query, limit, must, exclude):
    search_url, pattern, prefix = ENGINES[merchant]
    try:
        html = http.get_text(search_url.format(q=quote(query)))
    except Exception as e:  # noqa: BLE001
        return merchant, [], f"recherche impossible : {e}"
    rows = []
    for url in product_links(html, pattern, prefix, limit):
        res = scrape.fetch(url)
        name = res["name"].lower()
        if must and not all(w.lower() in name for w in must):
            continue
        if any(w.lower() in name for w in exclude):
            continue
        rows.append((res["price"], res["in_stock"], res["name"] or res["error"], url))
    return merchant, rows, None


# occasion, reconditionné et PC complets n'ont rien à faire dans la liste d'un composant
DEFAULT_EXCLUDE = ("occasion", "reconditionn", "pc gamer", "pc de jeu", "gaming-pc", "pc professionnel")


def search(query, limit=8, must=None, merchants=None, exclude=DEFAULT_EXCLUDE):
    """Imprime, par marchand, les fiches trouvées avec leur prix (un thread par marchand)."""
    merchants = merchants or list(ENGINES)
    with ThreadPoolExecutor(len(merchants)) as pool:
        results = list(pool.map(lambda m: _search_one(m, query, limit, must, exclude), merchants))
    for merchant, rows, err in results:
        print(f"\n== {merchant} ==")
        if err:
            print(f"  {err}")
        for price, stock, name, url in sorted(rows, key=lambda r: r[0] or 1e9):
            p = f"{price:8.2f} €" if price else "     ? €"
            s = {True: "stock", False: "RUPTURE", None: "?"}[stock]
            print(f"  {p}  {s:<7}  {name[:70]}\n      {url}")
