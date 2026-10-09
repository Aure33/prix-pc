import unittest
from datetime import date, timedelta

from prixpc import analyze

ADVICE = {"min_days": 7, "buy_days": 14, "buy_below_avg": 5, "good_days": 7, "good_below_avg": 3,
          "wait_above_low": 5, "deal_below": 5}
CFG = {
    "budget": 1000,
    "notable": {"eur": 20, "pct": 5, "min_eur": 5},
    "advice": ADVICE,
    "mention": {"cooldown_h": 72, "rebound_pct": 2},
    "parts": {
        "cpu": {"slot": "CPU", "products": [{"name": "Ryzen", "offers": ["u/cpu1", "u/cpu2"]}]},
        "gpu_a": {"slot": "GPU", "products": [{"name": "Radeon", "offers": ["u/gpu1"]}]},
        "gpu_b": {"slot": "GPU", "products": [{"name": "Nvidia", "offers": ["u/gpu2"]},
                                              {"name": "Nvidia bis", "offers": ["u/gpu3"]}]},
    },
    "builds": [
        {"name": "A", "parts": ["cpu", "gpu_a"]},
        {"name": "B", "parts": ["cpu", "gpu_b"], "budget": 1100},
    ],
    "reference": [{"name": "PC monté", "build": "A", "offers": ["u/pc"]}],
}


def row(price, stock=True, merchant="M", error=None):
    return {"merchant": merchant, "name": "Fiche", "price": price, "in_stock": stock, "error": error}


def day(n):
    """Jour n relatif au 30/09/2026."""
    return (date(2026, 9, 30) + timedelta(days=n)).isoformat()


def runs_from(days_rows, moment="matin"):
    """{jour: {url: relevé}} -> passages (un par jour)."""
    return [{"ts": 1000 + i, "day": d, "moment": moment, "rows": rows}
            for i, (d, rows) in enumerate(sorted(days_rows.items()))]


def history(n=31):
    return {day(k): {"u/cpu1": row(400 - k), "u/cpu2": row(450), "u/gpu1": row(600),
                     "u/gpu2": row(650), "u/gpu3": row(700), "u/pc": row(1200)} for k in range(n)}


class BestOffer(unittest.TestCase):
    def test_prefers_available(self):
        products = CFG["parts"]["gpu_b"]["products"]
        best = analyze.best_offer(products, {"u/gpu2": row(500, False), "u/gpu3": row(600)})
        self.assertEqual((best["product"], best["price"], best["rupture"]), ("Nvidia bis", 600, False))

    def test_all_out_of_stock(self):
        products = CFG["parts"]["gpu_b"]["products"]
        best = analyze.best_offer(products, {"u/gpu2": row(500, False), "u/gpu3": row(600, False)})
        self.assertEqual((best["price"], best["rupture"]), (500, True))


class Builds(unittest.TestCase):
    def test_totals_and_deltas(self):
        rep = analyze.analyze(CFG, runs_from(history()), day(30), "matin")
        a, b = rep["builds"]
        self.assertEqual(a["trend"]["now"], 370 + 600)
        self.assertEqual(b["trend"]["now"], 370 + 650)
        self.assertEqual(b["budget"], 1100)
        self.assertEqual(a["trend"]["d1"], -1)
        self.assertEqual(a["trend"]["d7"], -7)
        self.assertEqual(a["trend"]["d30"], -30)
        self.assertTrue(a["trend"]["new_low"])
        self.assertEqual(rep["parts"]["cpu"]["builds"], ["A", "B"])
        self.assertEqual(rep["refs"][0]["build"], "A")

    def test_first_run(self):
        rep = analyze.analyze(CFG, runs_from({day(0): history()[day(0)]}), day(0), "matin")
        self.assertEqual(rep["builds"][0]["trend"]["now"], 1000)
        self.assertIsNone(rep["builds"][0]["trend"]["d1"])
        self.assertEqual(rep["history_days"], 1)

    def test_part_carried_when_fetch_fails(self):
        h = history()
        h[day(30)]["u/cpu1"] = row(None, None, "LDLC", "HTTP 403")
        h[day(30)]["u/cpu2"] = row(None, None, "LDLC", "HTTP 403")
        rep = analyze.analyze(CFG, runs_from(h), day(30), "matin")
        cpu = rep["parts"]["cpu"]
        self.assertIsNone(cpu["best"])
        self.assertTrue(cpu["stale"])
        self.assertEqual(rep["builds"][0]["trend"]["now"], 371 + 600)
        self.assertEqual(rep["failed"], {"LDLC": 2})

    def test_switch_rupture_and_notable(self):
        h = history()
        h[day(30)]["u/gpu2"] = row(650, False)
        h[day(30)]["u/gpu3"] = row(610)
        rep = analyze.analyze(CFG, runs_from(h), day(30), "matin")
        gpu = rep["parts"]["gpu_b"]
        self.assertEqual(gpu["best"]["product"], "Nvidia bis")
        self.assertEqual(gpu["switched_from"], "Nvidia")
        self.assertEqual(gpu["trend"]["d1"], -40)
        self.assertTrue(gpu["notable"])
        self.assertEqual(gpu["ruptures"], ["Nvidia"])

    def test_evening_since_morning(self):
        h = history(2)
        runs = runs_from(h)
        evening_rows = dict(h[day(1)], **{"u/gpu1": row(580)})
        runs.append({"ts": 5000, "day": day(1), "moment": "soir", "rows": evening_rows})
        rep = analyze.analyze(CFG, runs, day(1), "soir")
        self.assertEqual(rep["parts"]["gpu_a"]["since_morning"], -20)
        self.assertEqual(rep["builds"][0]["since_morning"], -20)
        self.assertEqual(rep["builds"][0]["trend"]["now"], 399 + 580)
        self.assertIsNone(rep["builds"][1]["since_morning"] or None)

    def test_dead_offers_after_three_failed_runs(self):
        h = history(3)
        for d in h.values():
            d["u/gpu3"] = row(None, None, "TopAchat", "HTTP 404")
        rep = analyze.analyze(CFG, runs_from(h), day(2), "matin")
        self.assertEqual([d["url"] for d in rep["dead"]], ["u/gpu3"])


def series(values, end=30):
    """Liste de prix des jours end-len+1 .. end."""
    start = end - len(values) + 1
    return {day(start + i): v for i, v in enumerate(values)}


class Advice(unittest.TestCase):
    def test_low_streak(self):
        s = series([100, 90, 95, 96, 92])
        self.assertEqual(analyze.low_streak(s, day(30), 92), (2, False))   # 90 il y a 3 jours
        self.assertEqual(analyze.low_streak(s, day(30), 85)[1], True)

    def test_buy_when_long_low_and_below_average(self):
        s = series([100] * 20 + [92])
        a = analyze.advice(s, day(30), ADVICE)
        self.assertEqual(a["level"], "buy")
        self.assertTrue(a["since_start"])
        self.assertAlmostEqual(a["below_avg"], 8.0)

    def test_good_and_wait_and_flat(self):
        self.assertEqual(analyze.advice(series([100] * 8 + [98]), day(30), ADVICE)["level"], "good")
        self.assertEqual(analyze.advice(series([100] * 8 + [97]), day(30), ADVICE)["level"], "good")
        self.assertEqual(analyze.advice(series([90] + [100] * 8), day(30), ADVICE)["level"], "wait")
        # prix plat : ni bon moment ni mauvais
        self.assertIsNone(analyze.advice(series([100] * 20), day(30), ADVICE)["level"])

    def test_not_enough_history_but_deal(self):
        s = series([100, 100])
        self.assertIsNone(analyze.advice(s, day(30), ADVICE)["level"])
        deal = {"active": [{"price": 90, "merchant": "Amazon", "url": "d"}]}
        a = analyze.advice(s, day(30), ADVICE, deal)
        self.assertEqual((a["level"], a["deal"]["price"]), ("buy", 90))
        small = {"active": [{"price": 97, "merchant": "Amazon", "url": "d"}]}
        self.assertIsNone(analyze.advice(s, day(30), ADVICE, small)["level"])


class Pings(unittest.TestCase):
    def report(self, price=92):
        rep = analyze.analyze(CFG, runs_from(history(2)), day(1), "matin")
        for p in rep["parts"].values():
            p["advice"] = {"level": None}
        rep["parts"]["cpu"]["advice"] = {"level": "buy", "now": price, "deal": None}
        return rep

    def test_cooldown_and_rebound(self):
        now = 1_000_000
        self.assertEqual(analyze.pings_due(self.report(), lambda p: None, now, CFG), [("cpu", 92)])
        recent = lambda p: (now - 3600, 92)  # noqa: E731
        self.assertEqual(analyze.pings_due(self.report(), recent, now, CFG), [])
        self.assertEqual(analyze.pings_due(self.report(89), recent, now, CFG), [("cpu", 89)])
        old = lambda p: (now - 73 * 3600, 92)  # noqa: E731
        self.assertEqual(analyze.pings_due(self.report(), old, now, CFG), [("cpu", 92)])
