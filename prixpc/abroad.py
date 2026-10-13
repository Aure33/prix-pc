"""Page Étranger : meilleure offre livrée en France chez des marchands de l'UE, comparée au prix France.

Prix livré = max(prix affiché, prix HT × 1,20) + livraison. Un marchand de l'UE facture la TVA
du pays de livraison (20 % en France) : on corrige vers le haut une TVA d'origine plus basse
(Allemagne 19 %) mais on ne suppose jamais de baisse (Italie 22 %, Espagne 21 %), Amazon
prévenant seulement que « la TVA peut varier au paiement ». Une économie n'est donc jamais surestimée."""

FR_VAT = 20


def landed(price, shipping, shop):
    """(prix TVA française, frais de port retenus, total livré) pour une offre du marchand `shop`."""
    vat = shop.get("vat", FR_VAT)
    base = max(price, price / (1 + vat / 100) * (1 + FR_VAT / 100))
    rule = shop.get("shipping", 0)
    if rule == "page":
        ship = shipping if shipping is not None else shop.get("shipping_fallback", 0)
    else:
        ship = float(rule or 0)
    return round(base, 2), round(ship, 2), round(base + ship, 2)


def _offers(spec, rows, shops):
    out = []
    for p in spec["products"]:
        for url in p.get("abroad", []):
            r = rows.get(url)
            shop = shops.get(r["merchant"]) if r else None
            if not shop or r["error"] or r["price"] is None or r["in_stock"] is False:
                continue
            base, ship, total = landed(r["price"], r.get("shipping"), shop)
            out.append({"product": p["name"], "url": url, "merchant": r["merchant"], "flag": shop.get("flag", ""),
                        "name": r.get("name"), "price": r["price"], "base": base, "shipping": ship, "total": total})
    return out


def compare(cfg, report, rows):
    """Comparaison pièce par pièce et commandes groupées.

    rows = relevés du passage en cours ({url: relevé}). Renvoie
    {'parts': {pièce: {...}}, 'groups': [...], 'fetched', 'ok', 'failed'}."""
    rule = cfg.get("abroad") or {}
    shops = rule.get("shops") or {}
    parts = {}
    for pid, spec in cfg["parts"].items():
        fr = report["parts"][pid]["best"]
        cands = _offers(spec, rows, shops)
        best = min(cands, key=lambda o: o["total"]) if cands else None
        fr_price = fr["price"] if fr and not fr["rupture"] else None
        saving = round(fr_price - best["total"], 2) if best and fr_price else None
        cheaper = (saving is not None and saving >= rule.get("min_saving_eur", 10)
                   and saving / fr_price * 100 >= rule.get("min_saving_pct", 3))
        parts[pid] = {"id": pid, "slot": spec["slot"], "label": spec["products"][0]["name"],
                      "best": best, "fr": fr, "fr_price": fr_price, "saving": saving, "cheaper": cheaper,
                      # en rupture partout en France mais disponible à l'étranger
                      "only_abroad": best is not None and (fr is None or fr["rupture"]),
                      "tracked": any(p.get("abroad") for p in spec["products"])}

    # plusieurs pièces moins chères chez le même marchand : une seule livraison pour la commande
    by_shop = {}
    for p in parts.values():
        if p["cheaper"]:
            by_shop.setdefault(p["best"]["merchant"], []).append(p)
    groups = []
    for merchant, items in by_shop.items():
        if len(items) < 2:
            continue
        ship = max(p["best"]["shipping"] for p in items)
        saving = round(sum(p["fr_price"] - p["best"]["base"] for p in items) - ship, 2)
        groups.append({"merchant": merchant, "flag": items[0]["best"]["flag"], "parts": items,
                       "shipping": ship, "saving": saving})

    abroad_urls = {u for spec in cfg["parts"].values() for p in spec["products"] for u in p.get("abroad", [])}
    mine = [r for u, r in rows.items() if u in abroad_urls]
    failed = {}
    for r in mine:
        if r["error"]:
            failed[r["merchant"]] = failed.get(r["merchant"], 0) + 1
    return {"parts": parts, "groups": sorted(groups, key=lambda g: -g["saving"]),
            "fetched": len(mine), "ok": sum(1 for r in mine if not r["error"]), "failed": failed,
            "shops": list(shops)}

