"""Point d'entrée : python -m prixpc.main [--dry-run] [--check URL] [--search "requête"]"""
import argparse
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import yaml

from prixpc import analyze, deals, notify, scrape, search
from prixpc.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARIS = ZoneInfo("Europe/Paris")
REFERENCE_SLOT = "Référence"
MAX_CONSECUTIVE_FAILURES = 3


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


def load_config(path):
    with open(path) as f:
        cfg = yaml.safe_load(f)
    for slot in cfg["build"]:
        for p in slot["products"]:
            if not p.get("offers"):
                raise ValueError(f"config : « {p['name']} » ({slot['slot']}) n'a aucune offre")
    cfg.setdefault("reference", [])
    cfg.setdefault("notable", {"eur": 20, "pct": 5, "min_eur": 5})
    return cfg


def offers(cfg):
    """(poste, produit, url) pour chaque fiche suivie, config puis références."""
    for slot in cfg["build"]:
        for p in slot["products"]:
            for url in p["offers"]:
                yield slot["slot"], p["name"], url
    for p in cfg["reference"]:
        for url in p["offers"]:
            yield REFERENCE_SLOT, p["name"], url


def collect(cfg):
    """Lit toutes les fiches : un thread par marchand, les requêtes d'un même marchand restent espacées."""
    by_merchant = defaultdict(list)
    for slot, product, url in offers(cfg):
        by_merchant[scrape.merchant_of(url)].append((slot, product, url))

    def run(items):
        rows, failures = [], 0
        for slot, product, url in items:
            if failures >= MAX_CONSECUTIVE_FAILURES:
                # marchand qui bloque ou ne répond plus : inutile d'attendre les timeouts suivants
                res = {"name": "", "price": None, "in_stock": None,
                       "error": f"ignoré après {failures} échecs consécutifs chez ce marchand"}
            else:
                res = scrape.fetch(url)
                failures = failures + 1 if res["error"] and "ParseError" not in res["error"] else 0
            rows.append({"ts": int(time.time()), "slot": slot, "product": product,
                         "merchant": scrape.merchant_of(url), "url": url, **res})
        return rows

    with ThreadPoolExecutor(max(1, len(by_merchant))) as pool:
        return [r for rows in pool.map(run, by_merchant.values()) for r in rows]


def print_rows(rows):
    for r in rows:
        if r["error"]:
            status = f"ÉCHEC  {r['error']}"
        else:
            stock = {True: "", False: "  RUPTURE", None: "  dispo ?"}[r["in_stock"]]
            status = f"{r['price']:9.2f} €{stock}"
        print(f"  {r['slot'][:12]:<12} {r['merchant'][:15]:<15} {status}   {r['product']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="affiche le récap sans l'envoyer ni l'enregistrer")
    ap.add_argument("--check", metavar="URL", help="teste la lecture d'une fiche produit")
    ap.add_argument("--search", metavar="REQUÊTE", help="cherche un produit chez tous les marchands")
    ap.add_argument("--must", nargs="*", default=None, help="avec --search : mots obligatoires dans le nom")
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
        search.search(args.search, limit=15, must=args.must,
                      exclude=() if args.no_filter else search.DEFAULT_EXCLUDE)
        return

    cfg = load_config(args.config)
    today = datetime.now(PARIS).date().isoformat()
    rows = collect(cfg)
    print(f"[prix] {len(rows)} fiches lues le {today}")
    print_rows(rows)

    os.makedirs(os.path.dirname(args.db), exist_ok=True)
    store = Store(args.db)
    # en --dry-run, le relevé du jour sert à l'analyse puis est annulé (pas de commit)
    store.record(today, rows)
    since = (date.fromisoformat(today) - timedelta(days=60)).isoformat()
    history = store.history([u for _, _, u in offers(cfg)], since)
    report = analyze.analyze(cfg, history, today)
    found, deal_errors = deals.find(cfg)
    print(f"[dealabs] {len(found)} bon(s) plan(s)" + (f", flux KO : {deal_errors}" if deal_errors else ""))
    if not args.dry_run:
        store.commit()
    store.close()

    notify.send(notify.build_embed(report, found, deal_errors), args.dry_run)
    if report["ok"] == 0:
        print("[prix] aucune fiche lisible : marchands bloqués ou format changé", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
