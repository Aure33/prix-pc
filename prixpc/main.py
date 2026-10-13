"""Point d'entrée : python -m prixpc.main [--moment auto|matin|soir] [--force] [--dry-run]
                                          [--check URL] [--search "requête"]"""
import argparse
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import yaml

from prixpc import abroad, analyze, deals, notify, promos, scrape, search, slot
from prixpc.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFERENCE_SLOT = "Référence"
MAX_CONSECUTIVE_FAILURES = 3
PAGES_KEEP_DAYS = 30


def load_dotenv(path):
    """Charge un .env local (KEY=VALUE) sans écraser les variables déjà définies."""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip())


def amazon_domains(cfg):
    """Domaines Amazon de la page Étranger, d'après les marchands de la section abroad (Amazon.de -> de)."""
    shops = (cfg.get("abroad") or {}).get("shops") or {}
    return [name.split(".", 1)[1].lower() for name in shops if name.lower().startswith("amazon.")]


def load_config(path):
    with open(path) as f:
        cfg = yaml.safe_load(f)
    cfg.setdefault("abroad", {"shops": {}})
    domains = amazon_domains(cfg)
    for pid, part in cfg["parts"].items():
        for p in part["products"]:
            # un ASIN : la fiche Amazon.fr compte en France, les autres Amazon vont sur la page Étranger
            asins = p.pop("amazon", None) or []
            p["offers"] = list(p.get("offers") or []) + [f"https://www.amazon.fr/dp/{a}" for a in asins]
            p["abroad"] = list(p.get("abroad") or []) + [f"https://www.amazon.{d}/dp/{a}"
                                                          for a in asins for d in domains]
            if not p.get("offers"):
                raise ValueError(f"config : « {p['name']} » ({pid}) n'a aucune offre")
    for b in cfg["builds"]:
        unknown = [pid for pid in b["parts"] if pid not in cfg["parts"]]
        if unknown:
            raise ValueError(f"config : la config « {b['name']} » cite des pièces inconnues : {unknown}")
    cfg.setdefault("reference", [])
    return cfg


def offers(cfg):
    """(poste, produit, url) pour chaque fiche suivie, France puis étranger, sans doublon
    (une pièce partagée est lue une fois)."""
    seen = set()
    for part in cfg["parts"].values():
        for p in part["products"]:
            for url in p["offers"] + p.get("abroad", []):
                if url not in seen:
                    seen.add(url)
                    yield part["slot"], p["name"], url
    for p in cfg["reference"]:
        for url in p["offers"]:
            if url not in seen:
                seen.add(url)
                yield REFERENCE_SLOT, p["name"], url


def collect(cfg):
    """Lit toutes les fiches : un thread par marchand, les requêtes d'un même marchand restent espacées."""
    by_merchant = defaultdict(list)
    for slot_name, product, url in offers(cfg):
        by_merchant[scrape.merchant_of(url)].append((slot_name, product, url))

    def run(items):
        rows, failures = [], 0
        for slot_name, product, url in items:
            if failures >= MAX_CONSECUTIVE_FAILURES:
                # marchand qui bloque ou ne répond plus : inutile d'attendre les timeouts suivants
                res = {"name": "", "price": None, "in_stock": None, "shipping": None,
                       "error": f"ignoré après {failures} échecs consécutifs chez ce marchand"}
            else:
                res = scrape.fetch(url)
                failures = failures + 1 if res["error"] and "ParseError" not in res["error"] else 0
            rows.append({"ts": int(time.time()), "slot": slot_name, "product": product,
                         "merchant": scrape.merchant_of(url), "url": url, **res})
        return rows

    with ThreadPoolExecutor(max(1, len(by_merchant))) as pool:
        return [r for rows in pool.map(run, by_merchant.values()) for r in rows]


def print_rows(rows):
    for r in rows:
        if r["error"]:
            status = f"ÉCHEC  {r['error']}"
        elif r["price"] is None:
            status = "  pas d'offre (vendeurs tiers seulement ou indisponible)"
        else:
            stock = {True: "", False: "  RUPTURE", None: "  dispo ?"}[r["in_stock"]]
            ship = f"  + {r['shipping']:.2f} € de port" if r.get("shipping") else ""
            status = f"{r['price']:9.2f} €{stock}{ship}"
        print(f"  {r['slot'][:12]:<12} {r['merchant'][:15]:<15} {status}   {r['product']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--moment", default="auto", choices=["auto", "matin", "soir"],
                    help="auto : matin entre 8 h et 13 h, soir entre 18 h et 23 h (heure de Paris)")
    ap.add_argument("--force", action="store_true", help="refait le créneau même s'il a déjà été envoyé")
    ap.add_argument("--dry-run", action="store_true", help="affiche le récap sans l'envoyer ni l'enregistrer")
    ap.add_argument("--preview", action="store_true",
                    help="envoie un récap d'aperçu sur Discord sans l'enregistrer : ne compte ni pour le matin "
                         "ni pour le soir, pas de mention")
    ap.add_argument("--no-mention", action="store_true",
                    help="n'envoie pas de mention (et ne la compte pas comme faite) : pour les tests")
    ap.add_argument("--check", metavar="URL", help="teste la lecture d'une fiche produit")
    ap.add_argument("--search", metavar="REQUÊTE", help="cherche un produit chez tous les marchands")
    ap.add_argument("--must", nargs="*", default=None, help="avec --search : mots obligatoires dans le nom")
    ap.add_argument("--only", nargs="*", default=None, metavar="MARCHAND",
                    help="avec --search : limite la recherche à ces marchands (ex. Amazon.fr)")
    ap.add_argument("--no-filter", action="store_true",
                    help="avec --search : garde occasions, reconditionnés et PC complets")
    ap.add_argument("--config", default=os.path.join(ROOT, "config.yaml"))
    ap.add_argument("--db", default=os.path.join(ROOT, "data", "prixpc.db"))
    args = ap.parse_args()
    load_dotenv(os.path.join(ROOT, ".env"))

    if args.check:
        print(scrape.merchant_of(args.check), scrape.fetch(args.check))
        return
    if args.search:
        search.search(args.search, limit=15, must=args.must, merchants=args.only,
                      exclude=() if args.no_filter else search.DEFAULT_EXCLUDE)
        return

    now = datetime.now(slot.PARIS)
    if args.preview:
        args.no_mention = True
        moment = args.moment if args.moment != "auto" else ("soir" if now.hour >= 13 else "matin")
        print(f"[créneau] aperçu (calculé comme le récap du {moment}, non enregistré)")
    else:
        moment, reason = slot.resolve(args.db, args.moment, args.force or args.dry_run, now)
        print(f"[créneau] {reason}")
        if moment is None:
            return
    keep = not (args.dry_run or args.preview)

    cfg = load_config(args.config)
    today = now.date().isoformat()
    rows = collect(cfg)
    print(f"[prix] {len(rows)} fiches lues le {today} ({moment})")
    print_rows(rows)

    os.makedirs(os.path.dirname(args.db), exist_ok=True)
    store = Store(args.db)
    run_ts = int(time.time())
    # en --dry-run, le passage sert à l'analyse puis est annulé (pas de commit)
    store.record(run_ts, today, moment, rows)
    since = (date.fromisoformat(today) - timedelta(days=60)).isoformat()
    runs = store.runs([u for _, _, u in offers(cfg)], since)
    report = analyze.analyze(cfg, runs, today, moment)
    by_part, deal_errors = deals.lookup(cfg, report, since_ts=report["prev_run_ts"])
    analyze.add_advice(report, by_part, cfg)
    print(f"[dealabs] {sum(len(d['active']) for d in by_part.values())} deal(s) actif(s) moins cher(s), "
          f"{sum(len(d['new']) for d in by_part.values())} nouveau(x)"
          + (f", erreurs : {deal_errors}" if deal_errors else ""))
    if keep:
        store.commit()
    ab = abroad.compare(cfg, report, runs[-1]["rows"])
    print(f"[étranger] {ab['ok']}/{ab['fetched']} fiches lues, "
          f"{sum(1 for p in ab['parts'].values() if p['cheaper'])} pièce(s) moins chère(s) qu'en France")

    promo_offers = promos.collect(cfg, now)
    promos_md = promos.markdown(promo_offers, now) if promo_offers else None
    print("[codes promo] " + ", ".join(f"{m} : {len(p['useful'])} utile(s)" + (" (illisible)" if p["error"] else "")
                                         for m, p in promo_offers.items()))

    due = [] if args.no_mention else analyze.pings_due(report, store.last_ping, run_ts, cfg)
    mention_id = notify.resolve_mention_id() if due else None
    content = notify.mention_text(report, due, mention_id)
    png = None
    try:
        from prixpc import chart
        png = chart.render(report)
    except Exception as e:  # noqa: BLE001 — sans graphique, le récap part quand même
        print(f"[graphique] impossible : {type(e).__name__}: {e}", file=sys.stderr)
    if png and args.dry_run:
        path = os.path.join(os.path.dirname(args.db), notify.CHART_NAME)
        with open(path, "wb") as f:
            f.write(png)
        print(f"[graphique] {path}")
    if promos_md and args.dry_run:
        path = os.path.join(os.path.dirname(args.db), notify.PROMOS_NAME)
        with open(path, "w") as f:
            f.write(promos_md)
        print(f"[codes promo] {path}")

    embed = notify.build_embed(report, deal_errors, promos.summary(promo_offers, now), notify.abroad_line(ab))
    abroad_embed = notify.build_abroad_embed(report, ab)
    if args.preview:
        for e in (embed, abroad_embed):
            e["title"] = e["title"].rsplit(" · ", 1)[0] + " · aperçu"
    message = notify.send(embed, content, mention_id, png, args.dry_run, promos_md, [abroad_embed])
    if message and message.get("components"):
        # le pager (prixpc.pager) relit ces pages quand on clique sur ◀ ▶
        if not keep:
            store.rollback()  # aperçu : seules les pages sont gardées, pas le passage
        store.save_pages(message["id"], run_ts, [embed, abroad_embed], png, promos_md)
        store.prune_pages(run_ts - PAGES_KEEP_DAYS * 86400)
        store.commit()
    if content and keep:
        for pid, price in due:
            store.add_ping(pid, run_ts, price)
        store.commit()
    store.close()
    if report["ok"] == 0:
        print("[prix] aucune fiche lisible : marchands bloqués ou format changé", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
