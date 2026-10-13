import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone

from prixpc import analyze, deals, notify, slot
from prixpc.store import Store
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
        embed, promos_md = sent["args"][0], sent["args"][5]
        self.assertIn("8 h", embed["title"])
        self.assertIn("## TopAchat", promos_md)
