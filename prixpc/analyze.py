"""Meilleur prix par pièce, totaux des configs, variations et conseils d'achat."""
from datetime import date, timedelta
from statistics import mean

# une pièce sans prix lisible garde son dernier prix connu pendant au plus ce nombre de jours
CARRY_DAYS = 7
LEVELS = {"buy": "🟢", "good": "🟡", "wait": "🔴"}


def _shift(day, n):
    return (date.fromisoformat(day) - timedelta(days=n)).isoformat()


def _days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def best_offer(products, rows):
    """Offre la moins chère parmi des produits équivalents, en stock de préférence.

    Renvoie None si aucune fiche n'a de prix ; sinon 'rupture' indique qu'aucune offre
    n'était disponible et que le prix retenu est celui d'une offre épuisée."""
    cands = []
    for p in products:
        for url in p["offers"]:
            r = rows.get(url)
            if r and r["price"] is not None:
                cands.append({"product": p["name"], "url": url, "merchant": r["merchant"],
                              "name": r.get("name"), "price": r["price"], "in_stock": r["in_stock"]})
    if not cands:
        return None
    available = [c for c in cands if c["in_stock"] is not False]
    best = dict(min(available or cands, key=lambda c: c["price"]))
    best["rupture"] = not available
    return best


def _price(products, rows):
    b = best_offer(products, rows)
    return b["price"] if b else None


def daily(runs, products):
    """{jour: prix du dernier passage du jour qui en a un}."""
    out = {}
    for r in runs:
        v = _price(products, r["rows"])
        if v is not None:
            out[r["day"]] = v
    return out


def _carried(series, days):
    """Complète les trous d'une série {jour: prix|None} avec le dernier prix connu (≤ CARRY_DAYS)."""
    out, last = {}, None
    for d in days:
        v = series.get(d)
        if v is not None:
            last = (d, v)
            out[d] = v
        elif last and _days_between(last[0], d) <= CARRY_DAYS:
            out[d] = last[1]
        else:
            out[d] = None
    return out


def _at_or_before(series, day):
    keys = [d for d in series if d <= day and series[d] is not None]
    return series[max(keys)] if keys else None


def trend(series, today):
    """Variations et plus bas d'une série {jour: prix} (today inclus)."""
    past = {d: v for d, v in series.items() if d < today and v is not None}
    now = series.get(today)
    first = min(past) if past else today

    def delta(n):
        if now is None or first > _shift(today, n):
            return None
        ref = _at_or_before(past, _shift(today, n))
        return None if ref is None else now - ref

    prev = _at_or_before(past, _shift(today, 1))
    low_day = min(past, key=lambda d: (past[d], d)) if past else None
    return {
        "now": now,
        "d1": None if now is None or prev is None else now - prev,
        "prev": prev,
        "d7": delta(7),
        "d30": delta(30),
        "low": past[low_day] if low_day else None,
        "low_day": low_day,
        "new_low": bool(past) and now is not None and now < min(past.values()),
        "n_days": len(past) + (1 if now is not None else 0),
    }


def low_streak(series, today, now):
    """Depuis combien de jours le prix n'a pas été plus bas qu'aujourd'hui.

    Renvoie (jours, depuis_le_debut) ; depuis_le_debut est vrai si jamais plus bas."""
    past = [d for d in series if d < today and series[d] is not None]
    if now is None or not past:
        return 0, False
    lower = [d for d in past if series[d] < now - 0.005]
    if not lower:
        return _days_between(min(past), today), True
    return _days_between(max(lower), today) - 1, False


def is_notable(delta, ref, rule):
    """Variation notable : ≥ rule['eur'] €, ou ≥ rule['pct'] % (et au moins rule['min_eur'] €)."""
    if delta is None or not ref:
        return False
    a = abs(delta)
    return a >= rule["eur"] or (a >= rule["min_eur"] and a / ref * 100 >= rule["pct"])


def advice(series, today, rule, deals=None):
    """Conseil factuel pour une pièce : niveau buy/good/wait/None et ses raisons chiffrées."""
    now = series.get(today)
    out = {"level": None, "now": now, "deal": None, "enough": False}
    if now is None:
        return out
    past30 = [v for d, v in series.items() if _shift(today, 30) <= d < today and v is not None]
    n_days = len([v for v in series.values() if v is not None])
    days, since_start = low_streak(series, today, now)
    avg = mean(past30) if past30 else None
    low30 = min(past30) if past30 else None
    out.update({
        "days": days, "since_start": since_start, "n_days": n_days,
        "below_avg": (avg - now) / avg * 100 if avg else None,
        "above_low": (now - low30) / low30 * 100 if low30 else None,
        "low30": low30, "enough": n_days >= rule["min_days"],
    })
    cheaper = [d for d in (deals or {}).get("active", []) if d["price"] <= now * (1 - rule["deal_below"] / 100)]
    if cheaper:
        out["deal"] = min(cheaper, key=lambda d: d["price"])
        out["level"] = "buy"
    if not out["enough"]:
        return out
    below = out["below_avg"] or 0
    if days >= rule["buy_days"] and below >= rule["buy_below_avg"]:
        out["level"] = "buy"
    elif out["level"] is None and ((days >= rule["good_days"] and below >= 1) or below >= rule["good_below_avg"]):
        out["level"] = "good"
    elif out["level"] is None and (out["above_low"] or 0) >= rule["wait_above_low"]:
        out["level"] = "wait"
    return out


def analyze(cfg, runs, today, moment):
    """runs = passages (store.runs), le dernier étant celui en cours."""
    cur = runs[-1] if runs else {"ts": None, "rows": {}}
    days = sorted({r["day"] for r in runs if r["day"] <= today})
    before_today = [r for r in runs if r["day"] < today]
    morning = None
    if moment == "soir":
        mornings = [r for r in runs if r["day"] == today and r["moment"] == "matin" and r["ts"] != cur["ts"]]
        morning = mornings[-1] if mornings else None
    rule = cfg["notable"]
    users = {pid: [b["name"] for b in cfg["builds"] if pid in b["parts"]] for pid in cfg["parts"]}

    parts = {}
    for pid, spec in cfg["parts"].items():
        carried = _carried(daily(runs, spec["products"]), days)
        best = best_offer(spec["products"], cur["rows"])
        t = trend(carried, today)
        yesterday = best_offer(spec["products"], before_today[-1]["rows"]) if before_today else None
        m = _price(spec["products"], morning["rows"]) if morning else None
        parts[pid] = {
            "id": pid, "slot": spec["slot"], "label": spec["products"][0]["name"], "builds": users[pid],
            "best": best, "stale": best is None and carried.get(today) is not None,
            "series": carried, "trend": t, "morning": m,
            "since_morning": None if m is None or t["now"] is None else t["now"] - m,
            "notable": is_notable(t["d1"], t["prev"], rule),
            "switched_from": (yesterday["product"] if best and yesterday
                              and yesterday["product"] != best["product"] else None),
            "ruptures": [p["name"] for p in spec["products"]
                         if all((cur["rows"].get(u) or {}).get("in_stock") is False for u in p["offers"])],
            "advice": {"level": None, "enough": False},
            "deals": {},
        }

    builds = []
    for b in cfg["builds"]:
        series = {}
        for d in days:
            vals = [parts[pid]["series"].get(d) for pid in b["parts"]]
            series[d] = None if any(v is None for v in vals) else sum(vals)
        mvals = [parts[pid]["morning"] for pid in b["parts"]]
        t = trend(series, today)
        lows30 = [(v, d) for d, v in series.items() if d > _shift(today, 30) and v is not None]
        builds.append({
            "name": b["name"], "title": b.get("title", b["name"]), "budget": b.get("budget", cfg["budget"]),
            "parts": b["parts"], "trend": t, "series": series,
            "since_morning": (None if morning is None or t["now"] is None or any(v is None for v in mvals)
                              else t["now"] - sum(mvals)),
            "low30": min(lows30) if lows30 else None,
        })

    refs = []
    for p in cfg.get("reference", []):
        refs.append({"name": p["name"], "build": p.get("build"), "best": best_offer([p], cur["rows"]),
                     "trend": trend(daily(runs, [p]), today)})

    # les fiches étrangères ont leurs propres compteurs (page Étranger)
    fr_urls = {u for spec in cfg["parts"].values() for p in spec["products"] for u in p["offers"]}
    fr_urls |= {u for p in cfg.get("reference", []) for u in p["offers"]}
    fr_rows = [r for u, r in cur["rows"].items() if u in fr_urls]
    failed = {}
    for r in fr_rows:
        if r["error"]:
            failed[r["merchant"]] = failed.get(r["merchant"], 0) + 1
    # fiche en erreur sur ses 3 derniers passages : probablement retirée par le marchand
    dead = []
    if len(runs) >= 3:
        for pid, spec in cfg["parts"].items():
            for p in spec["products"]:
                for url in p["offers"]:
                    if all((r["rows"].get(url) or {}).get("error") for r in runs[-3:]):
                        dead.append({"slot": spec["slot"], "merchant": cur["rows"].get(url, {}).get("merchant"),
                                     "url": url})
    return {
        "today": today, "moment": moment, "history_days": len(days), "runs_count": len(runs),
        "prev_run_ts": runs[-2]["ts"] if len(runs) >= 2 else None,
        "parts": parts, "builds": builds, "refs": refs,
        "fetched": len(fr_rows), "ok": sum(1 for r in fr_rows if not r["error"]),
        "failed": failed, "dead": dead,
    }


def add_advice(report, deals_by_part, cfg):
    for pid, part in report["parts"].items():
        part["deals"] = deals_by_part.get(pid, {})
        part["advice"] = advice(part["series"], report["today"], cfg["advice"], part["deals"])


def pings_due(report, last_ping, now_ts, cfg):
    """Pièces en 🟢 qui méritent une mention : jamais mentionnées, mentionnées il y a plus
    de cooldown_h heures, ou dont le prix a encore baissé de rebound_pct % depuis."""
    rule = cfg["mention"]
    due = []
    for pid, part in report["parts"].items():
        a = part["advice"]
        if a.get("level") != "buy":
            continue
        price = a["deal"]["price"] if a.get("deal") else a["now"]
        last = last_ping(pid)
        if (last is None or now_ts - last[0] >= rule["cooldown_h"] * 3600
                or price <= last[1] * (1 - rule["rebound_pct"] / 100)):
            due.append((pid, price))
    return due
