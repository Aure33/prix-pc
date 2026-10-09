import unittest
from datetime import datetime, timezone

from prixpc import deals, notify
from prixpc.store import Store
from tests.test_analyze import CFG, Analyze, day

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:pepper="http://www.pepper.com/rss" version="2.0"><channel>
<item><pepper:merchant name="LDLC" price="999,95€"/><title><![CDATA[Carte graphique RTX 5070 Ti Ventus]]></title>
<link>https://www.dealabs.com/bons-plans/a-1</link><pubDate>Fri, 09 Oct 2026 14:15:05 +0200</pubDate></item>
<item><title><![CDATA[Carte graphique RTX 5070 12 Go]]></title>
<link>https://www.dealabs.com/bons-plans/b-2</link><pubDate>Fri, 09 Oct 2026 13:00:00 +0200</pubDate></item>
<item><title><![CDATA[Ancien deal RTX 5070 Ti]]></title>
<link>https://www.dealabs.com/bons-plans/c-3</link><pubDate>Mon, 05 Oct 2026 10:00:00 +0200</pubDate></item>
<item><title><![CDATA[PC portable RTX 5070 Ti]]></title>
<link>https://www.dealabs.com/bons-plans/d-4</link><pubDate>Fri, 09 Oct 2026 12:00:00 +0200</pubDate></item>
</channel></rss>"""


class Deals(unittest.TestCase):
    def test_filter_keywords_age_and_exclusions(self):
        cfg = {"deals": {"feeds": ["cartes-graphiques"], "keywords": ["5070 Ti"], "exclude": ["portable"]}}
        orig = deals.http.get_text
        deals.http.get_text = lambda url: RSS
        try:
            found, errors = deals.find(cfg, now=datetime(2026, 10, 9, 18, tzinfo=timezone.utc))
        finally:
            deals.http.get_text = orig
        self.assertEqual(errors, [])
        self.assertEqual([d["url"] for d in found], ["https://www.dealabs.com/bons-plans/a-1"])
        self.assertEqual((found[0]["merchant"], found[0]["price"]), ("LDLC", "999,95€"))


class StoreDays(unittest.TestCase):
    def test_second_run_same_day_replaces(self):
        s = Store(":memory:")
        base = {"ts": 0, "slot": "CPU", "product": "R", "merchant": "M", "url": "u/1", "in_stock": True, "error": None}
        s.record("2026-10-09", [{**base, "price": 500.0}])
        s.record("2026-10-09", [{**base, "price": 480.0}])
        h = s.history(["u/1"], "2026-10-01")
        self.assertEqual(h["2026-10-09"]["u/1"]["price"], 480.0)
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM prices").fetchone()[0], 1)


class Embed(unittest.TestCase):
    def report(self):
        from prixpc import analyze
        return analyze.analyze(CFG, Analyze().history(), day(30))

    def test_formatting(self):
        self.assertEqual(notify.eur(1234.5, True), "1 234,50 €")
        self.assertEqual(notify.eur(1234.4), "1 234 €")
        self.assertEqual(notify.signed(-12, 1000), "▼12 € (−1,2 %)")
        self.assertEqual(notify.signed(None), "—")

    def test_model_name(self):
        url = "https://www.alternate.fr/NZXT/H5-Flow-v2-boîtier-midi-tower/html/product/100069460"
        self.assertEqual(notify._model("H5 Flow v2 boîtier midi tower", url), "NZXT H5 Flow v2")
        self.assertEqual(notify._model("RM850e (2024) alimentation modulaire 850 watt",
                                       "https://www.alternate.fr/Corsair/x/html/product/1"), "Corsair RM850e (2024)")
        self.assertEqual(notify._model("MSI MAG A850GL PCIE5", "https://www.ldlc.com/fiche/PB1.html"),
                         "MSI MAG A850GL PCIE5")

    def test_embed_content(self):
        e = notify.build_embed(self.report())
        self.assertIn("vendredi 30 octobre", e["title"])
        self.assertIn("**Total config : 970 €**", e["description"])
        self.assertIn("**30 € de marge**", e["description"])
        self.assertIn("Nouveau plus bas suivi", e["description"])
        names = [f["name"] for f in e["fields"]]
        self.assertIn("CPU · Ryzen", names)
        self.assertIn("PC montés équivalents (référence)", names)
        self.assertEqual(e["color"], notify.GREEN)

    def test_first_day_message(self):
        from prixpc import analyze
        rep = analyze.analyze(CFG, {day(0): Analyze().history()[day(0)]}, day(0))
        e = notify.build_embed(rep)
        self.assertIn("Premier relevé", e["description"])
        self.assertNotIn("Repère", [f["name"] for f in e["fields"]])

    def test_stays_under_discord_limits(self):
        long = [{"title": "x" * 300, "url": "https://www.dealabs.com/" + "y" * 200, "price": "1€",
                 "merchant": "M", "when": None}] * 5
        rep = self.report()
        rep["slots"] = rep["slots"] * 12
        e = notify.build_embed(rep, long)
        self.assertLessEqual(notify._size(e), 6000)
        self.assertLessEqual(len(e["fields"]), 25)
        for f in e["fields"]:
            self.assertLessEqual(len(f["value"]), 1024)
