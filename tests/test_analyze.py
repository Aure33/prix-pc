import unittest
from datetime import date, timedelta

from prixpc import analyze

CFG = {
    "budget": 1000,
    "notable": {"eur": 20, "pct": 5, "min_eur": 5},
    "build": [
        {"slot": "CPU", "products": [{"name": "Ryzen", "offers": ["u/cpu1", "u/cpu2"]}]},
        {"slot": "GPU", "products": [{"name": "Nvidia", "offers": ["u/gpu1"]},
                                     {"name": "AMD", "offers": ["u/gpu2"]}]},
    ],
    "reference": [{"name": "PC monté", "offers": ["u/pc"]}],
}


def row(price, stock=True, merchant="M", error=None):
    return {"merchant": merchant, "price": price, "in_stock": stock, "error": error}


def day(n):
    """Jour n relatif au 30/09/2026."""
    return (date(2026, 9, 30) + timedelta(days=n)).isoformat()


class BestOffer(unittest.TestCase):
    def test_prefers_available(self):
        products = CFG["build"][1]["products"]
        best = analyze.best_offer(products, {"u/gpu1": row(500, False), "u/gpu2": row(600)})
        self.assertEqual((best["product"], best["price"], best["rupture"]), ("AMD", 600, False))

    def test_all_out_of_stock(self):
        products = CFG["build"][1]["products"]
        best = analyze.best_offer(products, {"u/gpu1": row(500, False), "u/gpu2": row(600, False)})
        self.assertEqual((best["price"], best["rupture"]), (500, True))

    def test_failed_fetches_ignored(self):
        products = CFG["build"][0]["products"]
        self.assertIsNone(analyze.best_offer(products, {"u/cpu1": row(None, None, error="HTTP 403")}))


class Analyze(unittest.TestCase):
    def history(self):
        h = {}
        for n in range(31):
            h[day(n)] = {"u/cpu1": row(400 - n), "u/cpu2": row(450),
                         "u/gpu1": row(600), "u/gpu2": row(650), "u/pc": row(1200)}
        return h

    def test_totals_and_deltas(self):
        rep = analyze.analyze(CFG, self.history(), day(30))
        t = rep["total"]
        self.assertEqual(t["now"], 370 + 600)
        self.assertEqual(t["d1"], -1)
        self.assertEqual(t["d7"], -7)
        self.assertEqual(t["d30"], -30)
        self.assertTrue(t["new_low"])
        self.assertEqual(rep["history_days"], 31)
        self.assertEqual(len(rep["spark"]), 30)
        self.assertEqual(rep["refs"][0]["best"]["price"], 1200)

    def test_first_day(self):
        h = {day(0): self.history()[day(0)]}
        rep = analyze.analyze(CFG, h, day(0))
        t = rep["total"]
        self.assertEqual(t["now"], 1000)
        self.assertIsNone(t["d1"])
        self.assertFalse(t["new_low"])
        self.assertEqual(rep["spark"], "")

    def test_slot_carried_when_fetch_fails(self):
        h = self.history()
        h[day(30)]["u/cpu1"] = row(None, None, "LDLC", "HTTP 403")
        h[day(30)]["u/cpu2"] = row(None, None, "LDLC", "HTTP 403")
        rep = analyze.analyze(CFG, h, day(30))
        cpu = rep["slots"][0]
        self.assertIsNone(cpu["best"])
        self.assertTrue(cpu["stale"])
        self.assertEqual(rep["total"]["now"], 371 + 600)
        self.assertEqual(rep["failed"], {"LDLC": 2})

    def test_notable_drop_switch_and_rupture(self):
        h = self.history()
        h[day(30)]["u/gpu1"] = row(600, False)
        h[day(30)]["u/gpu2"] = row(560)
        rep = analyze.analyze(CFG, h, day(30))
        gpu = rep["slots"][1]
        self.assertEqual(gpu["best"]["product"], "AMD")
        self.assertEqual(gpu["switched_from"], "Nvidia")
        self.assertEqual(gpu["trend"]["d1"], -40)
        self.assertTrue(gpu["notable"])
        self.assertEqual(gpu["ruptures"], ["Nvidia"])

    def test_small_move_not_notable(self):
        rule = CFG["notable"]
        self.assertFalse(analyze.is_notable(-3, 40, rule))      # 7,5 % mais seulement 3 €
        self.assertTrue(analyze.is_notable(-6, 40, rule))       # 15 % et ≥ 5 €
        self.assertFalse(analyze.is_notable(-15, 900, rule))    # 1,7 % et < 20 €
        self.assertTrue(analyze.is_notable(25, 900, rule))      # ≥ 20 €


class Sparkline(unittest.TestCase):
    def test_shape(self):
        self.assertEqual(analyze.sparkline([1, None]), "")
        self.assertEqual(analyze.sparkline([10, 10, 10]), "▄▄▄")
        self.assertEqual(analyze.sparkline([0, 100]), "▁█")
