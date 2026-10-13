import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone

from prixpc import abroad, analyze, deals, notify, pager, slot
from prixpc.store import Store, read_pages
from tests.test_analyze import CFG, day, history, runs_from

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


class Dealabs(unittest.TestCase):
    def page(self):
        with open(os.path.join(FIX, "dealabs_search.html")) as f:
            return f.read()

    def test_parse_real_search_page(self):
        found = deals.parse_search(self.page())
        self.assertEqual(len(found), 10)
        first = found[0]
        self.assertEqual((first["price"], first["merchant"], first["expired"]), (379.99, "Amazon", False))
        self.assertTrue(first["url"].startswith("https://www.dealabs.com/bons-plans/"))
        self.assertTrue(first["url"].endswith(first["id"]))

    def test_relevance_filters(self):
        cfg_deals = {"band": [0.6, 1.3], "ignore_merchants": ["AliExpress"], "exclude": ["PC Fixe"]}
        spec = {"q": "9800X3D", "must": ["9800X3D"]}
        kept = [d for d in deals.parse_search(self.page()) if deals.relevant(d, spec, cfg_deals, 433)]
        # PC complets, AliExpress et prix hors bande écartés ; restent les deals Amazon du processeur seul
        self.assertEqual(sorted(d["price"] for d in kept), [379.99, 403.9, 425.99])

    def test_normalized_words(self):
        d = {"title": "Carte graphique Radeon RX9070XT 16 Go", "merchant": "LDLC", "price": 900}
        self.assertTrue(deals.relevant(d, {"must": ["9070 XT"]}, {}, 1000))
        self.assertFalse(deals.relevant(d, {"must": ["9070"], "exclude": ["9070 XT"]}, {}, 1000))

    def test_lookup_active_low_and_new(self):
        cfg = {"deals": {"band": [0.6, 1.3], "ignore_merchants": ["AliExpress"], "exclude": ["PC Fixe"]},
               "parts": {"cpu": {"dealabs": {"q": "9800X3D", "must": ["9800X3D"]}}}}
        report = {"parts": {"cpu": {"trend": {"now": 433.0}}}}
        orig = deals.http.get_text
        deals.http.get_text = lambda url: self.page()
        try:
            out, errors = deals.lookup(cfg, report, since_ts=datetime(2026, 10, 1, tzinfo=timezone.utc).timestamp(),
                                       now=datetime(2026, 10, 9, tzinfo=timezone.utc))
        finally:
            deals.http.get_text = orig
        self.assertEqual(errors, [])
        cpu = out["cpu"]
        self.assertEqual([d["price"] for d in cpu["active"]], [379.99, 425.99])
        self.assertEqual(cpu["low"]["price"], 379.99)
        self.assertEqual([d["price"] for d in cpu["new"]], [379.99])


    def test_lookup_stops_on_antibot_403(self):
        cfg = {"deals": {}, "parts": {"a": {"dealabs": {"q": "x"}}, "b": {"dealabs": {"q": "y"}}}}
        report = {"parts": {"a": {"trend": {"now": 100.0}}, "b": {"trend": {"now": 100.0}}}}
        calls = []

        def blocked(url):
            calls.append(url)
            raise deals.http.requests.HTTPError("HTTP 403")
        orig = deals.http.get_text
        deals.http.get_text = blocked
        try:
            out, errors = deals.lookup(cfg, report)
        finally:
            deals.http.get_text = orig
        self.assertEqual(len(calls), 1)
        self.assertEqual(errors, ["bloqué par la vérification anti-robot (403)"])
        self.assertEqual(out, {})


class StoreRuns(unittest.TestCase):
    def test_migrates_v1_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "v1.db")
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE prices (ts INTEGER, day TEXT, slot TEXT, product TEXT, merchant TEXT, "
                       "url TEXT, price REAL, in_stock INTEGER, error TEXT)")
            db.execute("INSERT INTO prices VALUES (100, '2026-10-09', 'CPU', 'R', 'M', 'u/1', 433, 1, NULL)")
            db.execute("INSERT INTO prices VALUES (105, '2026-10-09', 'GPU', 'G', 'M', 'u/2', 999, 0, NULL)")
            db.commit()
            db.close()
            s = Store(path)
            runs = s.runs(["u/1", "u/2"], "2026-10-01")
            self.assertEqual([(r["ts"], r["day"], r["moment"]) for r in runs], [(100, "2026-10-09", "matin")])
            self.assertEqual(runs[0]["rows"]["u/2"]["in_stock"], False)
            self.assertTrue(s.moment_done("2026-10-09", "matin"))
            self.assertTrue(slot.moment_done(path, "2026-10-09", "matin"))
            s.close()

    def test_runs_and_pings(self):
        s = Store(":memory:")
        base = {"ts": 0, "slot": "CPU", "product": "R", "merchant": "M", "url": "u/1", "in_stock": True,
                "error": None, "name": "Ryzen"}
        s.record(10, "2026-10-09", "matin", [{**base, "price": 500.0}])
        s.record(20, "2026-10-09", "soir", [{**base, "price": 480.0}])
        runs = s.runs(["u/1"], "2026-10-01")
        self.assertEqual([r["rows"]["u/1"]["price"] for r in runs], [500.0, 480.0])
        self.assertEqual(runs[1]["rows"]["u/1"]["name"], "Ryzen")
        self.assertIsNone(s.last_ping("cpu"))
        s.add_ping("cpu", 30, 480.0)
        self.assertEqual(s.last_ping("cpu"), (30, 480.0))


class Slots(unittest.TestCase):
    def at(self, utc_hour, month):
        return datetime(2026, month, 9, utc_hour, 5, tzinfo=timezone.utc).astimezone(slot.PARIS)

    def test_both_crons_land_once_in_summer_and_winter(self):
        # été (UTC+2) : 6 h 05 UTC = 8 h 05 ; hiver (UTC+1) : 6 h 05 UTC = 7 h 05, hors créneau
        self.assertEqual(slot.pick_moment(self.at(6, 7)), "matin")
        self.assertIsNone(slot.pick_moment(self.at(6, 12)))
        self.assertEqual(slot.pick_moment(self.at(7, 12)), "matin")
        self.assertEqual(slot.pick_moment(self.at(16, 7)), "soir")
        self.assertIsNone(slot.pick_moment(self.at(16, 12)))
        self.assertEqual(slot.pick_moment(self.at(17, 12)), "soir")

    def test_resolve_skips_done_unless_forced(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "p.db")
            s = Store(path)
            s.record(1, "2026-07-09", "matin", [])
            s.commit()
            s.close()
            now = self.at(7, 7)
            self.assertIsNone(slot.resolve(path, "auto", False, now)[0])
            self.assertEqual(slot.resolve(path, "auto", True, now)[0], "matin")
            self.assertEqual(slot.resolve(path, "soir", False, now)[0], "soir")


def full_report(n=31, moment="matin"):
    rep = analyze.analyze(CFG, runs_from(history(n)), day(n - 1), moment)
    analyze.add_advice(rep, {}, {**CFG, "advice": CFG["advice"]})
    return rep


class Embed(unittest.TestCase):
    def test_formatting(self):
        self.assertEqual(notify.eur(1234.5, True), "1 234,50 €")
        self.assertEqual(notify.eur(1234.4), "1 234 €")
        self.assertEqual(notify.change(-12), "📉 12 € de moins qu'hier")
        self.assertEqual(notify.change(30, "qu'à 8 h"), "📈 30 € de plus qu'à 8 h")
        self.assertIsNone(notify.change(0.2))
        self.assertIsNone(notify.change(None))

    def test_model_name(self):
        url = "https://www.alternate.fr/NZXT/H5-Flow-v2-boîtier-midi-tower/html/product/100069460"
        self.assertEqual(notify._model("H5 Flow v2 boîtier midi tower", url), "NZXT H5 Flow v2")
        self.assertEqual(notify._model("MSI MAG A850GL PCIE5", "https://www.ldlc.com/fiche/PB1.html"),
                         "MSI MAG A850GL PCIE5")

    def test_embed_content(self):
        rep = full_report()
        e = notify.build_embed(rep)
        self.assertIn("vendredi 30 octobre · 8 h", e["title"])
        self.assertIn("✅ **A** : **970 €** — 🏆 son prix le plus bas depuis le début du suivi", e["description"])
        self.assertNotIn("budget", e["description"])
        self.assertEqual(e["fields"][0]["name"], "Conseils d'achat")
        # le CPU baisse d'un euro par jour depuis 30 jours : plus bas depuis le début, −3,9 % vs moyenne
        self.assertIn("🟡 **CPU** Ryzen", e["fields"][0]["value"])
        names = [f["name"] for f in e["fields"]]
        self.assertIn("CPU · Ryzen", names)
        self.assertIn("PC montés équivalents", names)
        self.assertEqual(e["color"], notify.GREEN)

    def test_promo_field(self):
        e = notify.build_embed(full_report(), promo_line="🎟️ 2 offres utiles : 2 chez TopAchat")
        self.assertIn({"name": "Codes promo", "value": "🎟️ 2 offres utiles : 2 chez TopAchat"}, e["fields"])
        self.assertNotIn("Codes promo", [f["name"] for f in notify.build_embed(full_report())["fields"]])

    def test_first_day_message(self):
        rep = full_report(1)
        e = notify.build_embed(rep)
        self.assertIn("Conseils d'achat à partir du 06/10", e["description"])
        self.assertNotIn("Conseils d'achat", [f["name"] for f in e["fields"]])

    def test_quiet_part_field(self):
        """Prix inchangé et égal à son plus bas : ni « hier = » ni « plus bas » ni modèle répété."""
        t = {"now": 433.0, "d1": 0.0, "low": 433.0, "low_day": "2026-10-09", "new_low": False, "n_days": 5}
        p = {"slot": "CPU", "label": "Ryzen 7 9800X3D", "trend": t, "since_morning": None, "stale": False,
             "switched_from": None, "deals": {},
             "best": {"price": 433.0, "merchant": "Alternate", "url": "u", "rupture": False,
                      "product": "Ryzen 7 9800X3D", "name": "AMD Ryzen™ 7 9800X3D socket AM5"}}
        self.assertEqual(notify._part_field(p, "matin")["value"], "**433 €** chez [Alternate](u)")
        p["trend"] = dict(t, now=450.0, d1=17.0)
        p["best"] = dict(p["best"], price=450.0, name="Sapphire Pulse", product="Radeon RX 9070 XT")
        self.assertEqual(notify._part_field(p, "matin")["value"],
                         "**450 €** chez [Alternate](u) — 📈 17 € de plus qu'hier\n"
                         "Modèle : Sapphire Pulse\nPlus bas vu : 433 € le 09/10")

    def test_stays_under_discord_limits(self):
        rep = full_report()
        many = {f"p{i}": dict(rep["parts"]["gpu_b"], id=f"p{i}") for i in range(30)}
        rep["parts"] = many
        e = notify.build_embed(rep, ["x" * 100] * 3)
        self.assertLessEqual(notify._size(e), 6000)
        self.assertLessEqual(len(e["fields"]), 25)
        for f in e["fields"]:
            self.assertLessEqual(len(f["value"]), 1024)

    def test_mention_text(self):
        rep = full_report()
        self.assertIsNone(notify.mention_text(rep, [], "42"))
        self.assertIsNone(notify.mention_text(rep, [("cpu", 370.0)], None))
        self.assertEqual(notify.mention_text(rep, [("cpu", 370.0)], "42"),
                         "<@42> 🟢 Bon moment pour acheter : CPU Ryzen (370 €)")


class Chart(unittest.TestCase):
    def test_png_from_report(self):
        from prixpc import chart
        self.assertIsNone(chart.render(full_report(1)))
        png = chart.render(full_report())
        self.assertTrue(png.startswith(b"\x89PNG"))


class Promos(unittest.TestCase):
    CFG = {"site_wide": ["livraison", "totalité du site"], "components": ["composant", "cartes graphiques", "Corsair"],
           "exclude": ["PC Gamer", "périphérique"]}

    def offers(self, now):
        from prixpc import promos
        with open(os.path.join(FIX, "poulpeo_topachat.html")) as f:
            return promos.parse(f.read(), now)

    def test_parse_real_page(self):
        from prixpc import promos
        now = datetime(2026, 10, 13, 15, tzinfo=slot.PARIS)
        offers = self.offers(now)
        self.assertEqual(len(offers), 21)  # 22 offres, moins le cashback Poulpeo
        rm850 = [o for o in offers if "RM850x" in o["name"]][0]
        self.assertTrue(rm850["is_code"])
        self.assertEqual(rm850["code_end"], "EIA")
        self.assertEqual(rm850["until"].date().isoformat(), "2026-10-18")
        self.assertTrue(rm850["url"].endswith("#offer-" + rm850["id"]))
        useful = [o["name"] for o in offers if promos.useful(o, self.CFG)]
        self.assertIn("Livraison offerte dès 100 € d'achat", useful)
        self.assertIn("50€ de réduc sur les cartes graphiques ASRock", useful)
        self.assertFalse(any("PC Gamer" in n or "Elgato" in n for n in useful))
        self.assertFalse(any("62,99" in n for n in useful))  # vitrine « dès 62,99 € », pas une réduction

    def test_expired_dropped(self):
        later = datetime(2026, 10, 20, tzinfo=slot.PARIS)
        self.assertFalse(any("RM850x" in o["name"] for o in self.offers(later)))

    def test_markdown_and_summary(self):
        from prixpc import promos
        now = datetime(2026, 10, 17, 9, tzinfo=slot.PARIS)
        offers = self.offers(now)
        res = {"TopAchat": {"useful": [o for o in offers if promos.useful(o, self.CFG)],
                            "other": [o for o in offers if not promos.useful(o, self.CFG)], "error": None, "page": "p"},
               "Alternate": {"useful": [], "other": [], "error": "HTTPError: HTTP 403", "page": "p2"}}
        md = promos.markdown(res, now)
        self.assertIn("## TopAchat", md)
        self.assertIn("⏰ **expire demain**", md)  # codes Corsair valables jusqu'au 18/10
        self.assertIn("code finissant par « …EIA »", md)
        self.assertIn("Page des offres illisible", md)
        line = promos.summary(res, now)
        self.assertIn("chez TopAchat", line)
        self.assertIn("d'ici demain", line)
        self.assertIn("illisible : Alternate", line)

    def test_clean_titles(self):
        from prixpc import promos
        self.assertEqual(promos.clean("Offre à saisir ! Frais d'envoi à domicile OFFERTS - Faut-il attendre ?"),
                         "Frais d'envoi à domicile OFFERTS")
        self.assertEqual(promos.clean("Code promo Top Achat : 50€ de réduc sur les cartes graphiques ASRock, "
                                      "n'hésitez pas à en bénéficier !"), "50€ de réduc sur les cartes graphiques ASRock")
        self.assertEqual(promos.clean("25€ de réduc sur le composant Corsair HX1000i - 1000W"),
                         "25€ de réduc sur le composant Corsair HX1000i - 1000W")


class MainSmoke(unittest.TestCase):
    """main() de bout en bout, réseau simulé : attrape les erreurs de branchement."""

    def test_dry_run_end_to_end(self):
        import sys
        from unittest import mock
        from prixpc import main as m
        cfg = m.load_config(os.path.join(os.path.dirname(FIX), "..", "config.yaml"))
        rows = [{"ts": 0, "slot": s, "product": p, "merchant": "Alternate", "url": u, "name": "Fiche",
                 "price": 100.0, "in_stock": True, "error": None} for s, p, u in m.offers(cfg)]
        sent = {}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(m, "collect", return_value=rows), \
                mock.patch.object(m.deals, "lookup", return_value=({}, [])), \
                mock.patch.object(m.promos, "collect", return_value={
                    "TopAchat": {"useful": [], "other": [], "error": None, "page": "p"}}), \
                mock.patch.object(m.notify, "send", side_effect=lambda *a, **k: sent.update(args=a)), \
                mock.patch.object(sys, "argv", ["prixpc", "--moment", "matin", "--dry-run",
                                                "--db", os.path.join(tmp, "t.db")]):
            m.main()
        embed, promos_md, pages = sent["args"][0], sent["args"][5], sent["args"][6]
        self.assertIn("8 h", embed["title"])
        self.assertIn("## TopAchat", promos_md)
        self.assertIn("🌍 Étranger", pages[0]["title"])

    def test_preview_keeps_pages_not_run(self):
        """Aperçu : le passage n'est pas enregistré, mais ses pages oui (pour les boutons)."""
        import sys
        from unittest import mock
        from prixpc import main as m
        cfg = m.load_config(os.path.join(os.path.dirname(FIX), "..", "config.yaml"))
        rows = [{"ts": 0, "slot": s, "product": p, "merchant": "Alternate", "url": u, "name": "Fiche",
                 "price": 100.0, "in_stock": True, "shipping": None, "error": None} for s, p, u in m.offers(cfg)]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(m, "collect", return_value=rows), \
                mock.patch.object(m.deals, "lookup", return_value=({}, [])), \
                mock.patch.object(m.promos, "collect", return_value={}), \
                mock.patch.object(m.notify, "send", return_value={"id": "999", "components": [{}]}), \
                mock.patch.object(sys, "argv", ["prixpc", "--preview", "--db", os.path.join(tmp, "t.db")]):
            m.main()
            db = sqlite3.connect(os.path.join(tmp, "t.db"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM prices").fetchone()[0], 0)
            rec = read_pages(os.path.join(tmp, "t.db"), "999")
            self.assertEqual(len(rec["embeds"]), 2)
            self.assertTrue(rec["embeds"][1]["title"].endswith("· aperçu"))


def _abroad_case():
    shops = {"Amazon.de": {"flag": "🇩🇪", "vat": 19, "shipping": "page", "shipping_fallback": 10},
             "Amazon.it": {"flag": "🇮🇹", "vat": 22, "shipping": "page", "shipping_fallback": 10},
             "Jacob": {"flag": "🇩🇪", "vat": 19, "shipping": 16.99}}
    cfg = {"abroad": {"min_saving_eur": 10, "min_saving_pct": 3, "shops": shops}, "parts": {
        "gpu": {"slot": "GPU", "products": [{"name": "RX 9070", "offers": ["fr/gpu"],
                                             "abroad": ["de/gpu", "it/gpu", "jacob/gpu"]}]},
        "ssd": {"slot": "SSD", "products": [{"name": "SSD 2 To", "offers": ["fr/ssd"], "abroad": ["de/ssd"]}]},
        "cpu": {"slot": "CPU", "products": [{"name": "9800X3D", "offers": ["fr/cpu"], "abroad": ["it/cpu"]}]},
        "ram": {"slot": "RAM", "products": [{"name": "32 Go", "offers": ["fr/ram"], "abroad": ["de/ram"]}]},
        "case": {"slot": "Boîtier", "products": [{"name": "H5", "offers": ["fr/case"]}]},
    }}

    def fr(price, rupture=False):
        return {"price": price, "merchant": "Alternate", "url": "u", "rupture": rupture, "product": "x"}
    report = {"parts": {"gpu": {"best": fr(800.0)}, "ssd": {"best": fr(250.0)}, "cpu": {"best": fr(418.0)},
                        "ram": {"best": fr(600.0, rupture=True)}, "case": {"best": fr(75.0)}}}

    def row(merchant, price, shipping=None, stock=True, error=None):
        return {"merchant": merchant, "price": price, "shipping": shipping, "in_stock": stock, "error": error,
                "name": "n"}
    rows = {"de/gpu": row("Amazon.de", 714.0, 6.52), "it/gpu": row("Amazon.it", 700.0, 7.0, stock=False),
            "jacob/gpu": row("Jacob", 720.0), "de/ssd": row("Amazon.de", 200.0, None),
            "it/cpu": row("Amazon.it", 436.0, 4.61), "de/ram": row("Amazon.de", None, None, stock=False),
            "fr/gpu": row("Alternate", 800.0)}
    return cfg, report, rows


class Abroad(unittest.TestCase):
    def test_landed_price_vat_and_shipping(self):
        de = {"vat": 19, "shipping": "page", "shipping_fallback": 10}
        # 19 % allemands -> 20 % français : 119 € affichés = 100 € HT = 120 € livrés en France
        self.assertEqual(abroad.landed(119.0, 5.0, de), (120.0, 5.0, 125.0))
        self.assertEqual(abroad.landed(119.0, None, de)[1], 10)  # frais absents de la fiche : forfait
        # TVA italienne plus haute : pas de baisse supposée
        self.assertEqual(abroad.landed(122.0, 0.0, {"vat": 22, "shipping": "page"}), (122.0, 0.0, 122.0))
        self.assertEqual(abroad.landed(100.0, 3.0, {"vat": 19, "shipping": 16.99})[1], 16.99)

    def test_compare_parts_and_group(self):
        cfg, report, rows = _abroad_case()
        ab = abroad.compare(cfg, report, rows)
        gpu = ab["parts"]["gpu"]
        # Amazon.it en rupture ignoré ; Amazon.de : 714/1,19×1,20 = 720 + 6,52 de port
        self.assertEqual(gpu["best"]["merchant"], "Amazon.de")
        self.assertEqual(gpu["best"]["total"], 726.52)
        self.assertTrue(gpu["cheaper"])
        ssd = ab["parts"]["ssd"]  # 201,68 + 10 (forfait) = 211,68 : 38 € de moins
        self.assertTrue(ssd["cheaper"])
        self.assertFalse(ab["parts"]["cpu"]["cheaper"])  # 440,61 € livrés > 418 €
        self.assertLess(ab["parts"]["cpu"]["saving"], 0)
        self.assertFalse(ab["parts"]["ram"]["only_abroad"])  # pas d'offre Amazon : rien à proposer
        self.assertFalse(ab["parts"]["case"]["tracked"])
        [g] = ab["groups"]  # GPU + SSD chez Amazon.de : une seule livraison (la plus chère)
        self.assertEqual(g["merchant"], "Amazon.de")
        self.assertEqual(g["shipping"], 10)
        self.assertEqual(g["saving"], round(800 - 720 + 250 - 201.68 - 10, 2))
        self.assertEqual((ab["fetched"], ab["ok"]), (6, 6))

    def test_only_abroad_when_france_is_out_of_stock(self):
        cfg, report, rows = _abroad_case()
        rows["de/ram"] = dict(rows["de/ram"], price=500.0, in_stock=True, shipping=0.0)
        ab = abroad.compare(cfg, report, rows)
        self.assertTrue(ab["parts"]["ram"]["only_abroad"])
        self.assertIsNone(ab["parts"]["ram"]["saving"])
        self.assertIn("en stock seulement à l'étranger : RAM 32 Go", notify.abroad_line(ab))

    def test_abroad_page_and_france_line(self):
        cfg, report, rows = _abroad_case()
        ab = abroad.compare(cfg, report, rows)
        line = notify.abroad_line(ab)
        self.assertTrue(line.startswith("2 pièces moins chères à l'étranger, jusqu'à 73 € d'économie"))
        self.assertTrue(line.endswith("→ bouton **Étranger ▶**"))
        e = notify.build_abroad_embed({"today": "2026-10-13", "moment": "soir"}, ab)
        self.assertEqual(e["title"], "🌍 Étranger · mardi 13 octobre · 18 h")
        names = [f["name"] for f in e["fields"]]
        self.assertEqual(names[:2], ["Moins cher qu'en France", "Commande groupée"])
        self.assertIn("🟢 **GPU** · RX 9070 : **726,52 €** livré chez 🇩🇪 [Amazon.de](de/gpu) — "
                      "73 € de moins qu'en France (800 € chez Alternate)", e["fields"][0]["value"])
        rest = e["fields"][2]
        self.assertTrue(rest["name"].startswith("Pas mieux qu'en France"))
        self.assertIn("• CPU · 9800X3D : 23 € de plus (🇮🇹 Amazon.it)", rest["value"])
        self.assertIn("RAM 32 Go", dict((f["name"], f["value"]) for f in e["fields"])["Aucune offre en stock à l'étranger"])
        self.assertIn("Garantie légale de 2 ans", e["footer"]["text"])
        self.assertLessEqual(notify._size(e), 6000)

    def test_nothing_cheaper(self):
        cfg, report, rows = _abroad_case()
        for k in ("de/gpu", "jacob/gpu", "de/ssd"):
            rows[k] = dict(rows[k], price=999.0)
        ab = abroad.compare(cfg, report, rows)
        self.assertIsNone(notify.abroad_line(ab))
        e = notify.build_abroad_embed({"today": "2026-10-13", "moment": "matin"}, ab)
        self.assertIn("Rien de moins cher qu'en France aujourd'hui.", e["description"])


class Pages(unittest.TestCase):
    def test_buttons(self):
        row = notify.buttons(1)[0]["components"]
        self.assertEqual([b["custom_id"] for b in row], ["prixpc:page:0", "prixpc:page:1"])
        self.assertEqual([b["disabled"] for b in row], [False, True])
        self.assertEqual([b["style"] for b in row], [2, 1])

    def test_store_and_pager_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.db")
            st = Store(path)
            st.save_pages(42, 1_000, [{"title": "France"}, {"title": "Étranger"}], b"PNG", "# codes")
            st.commit()
            st.close()
            rec = read_pages(path, "42")
            self.assertIsNone(read_pages(path, "43"))
        res = pager.respond(rec, "prixpc:page:1", 1_000 + 3600)
        self.assertEqual(res["embed"], {"title": "Étranger"})
        self.assertEqual(res["components"], notify.buttons(1))
        self.assertEqual([f[0] for f in res["files"]], [notify.CHART_NAME, notify.PROMOS_NAME])
        self.assertIsNone(pager.respond(rec, "autre:bouton", 1_000))
        self.assertIn("trop ancien", pager.respond(rec, "prixpc:page:0", 1_000 + 31 * 86400)["error"])
        self.assertIn("trop ancien", pager.respond(None, "prixpc:page:0", 1_000)["error"])
        self.assertIn("inconnue", pager.respond(rec, "prixpc:page:5", 1_000)["error"])

    def test_send_adds_buttons_for_bot_only(self):
        from unittest import mock
        posted = {}
        fake = lambda url, payload, files, headers: posted.update(p=payload) or {"id": "1", **payload}  # noqa: E731
        with mock.patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "t", "DISCORD_CHANNEL_ID": "c"}, clear=False), \
                mock.patch.object(notify.http, "post_multipart", side_effect=fake):
            os.environ.pop("DISCORD_WEBHOOK_URL", None)
            page2 = {"title": "Étranger", "fields": []}
            msg = notify.send({"title": "France", "fields": []}, png=b"x", extra_pages=[page2])
        self.assertEqual(msg["components"], notify.buttons(0))
        self.assertEqual(page2["image"], {"url": "attachment://prix.png"})
        with mock.patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/x"}), \
                mock.patch.object(notify.http, "post_json", side_effect=lambda u, p, h: posted.update(w=p)):
            notify.send({"title": "France", "fields": []}, extra_pages=[{"title": "É"}])
        self.assertNotIn("components", posted["w"])
