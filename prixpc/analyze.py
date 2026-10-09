"""Meilleur prix par poste, total de la config, variations et plus bas suivis."""
from datetime import date, timedelta

# un poste sans prix lisible garde son dernier prix connu pendant au plus ce nombre de jours
CARRY_DAYS = 7
SPARK = "▁▂▃▄▅▆▇█"


def _shift(day, n):
    return (date.fromisoformat(day) - timedelta(days=n)).isoformat()


def best_offer(products, day_rows):
    """Offre la moins chère parmi des produits équivalents, en stock de préférence.

    Renvoie None si aucune fiche n'a de prix ce jour-là ; sinon 'rupture' indique
    qu'aucune offre n'était disponible et que le prix retenu est celui d'une offre épuisée."""
    cands = []
    for p in products:
        for url in p["offers"]:
            r = day_rows.get(url)
            if r and r["price"] is not None:
                cands.append({"product": p["name"], "url": url, "merchant": r["merchant"],
                              "name": r.get("name"), "price": r["price"], "in_stock": r["in_stock"]})
    if not cands:
        return None
    available = [c for c in cands if c["in_stock"] is not False]
    best = dict(min(available or cands, key=lambda c: c["price"]))
    best["rupture"] = not available
    return best


def _carried(series, days):
    """Complète les trous d'une série {jour: prix|None} avec le dernier prix connu (≤ CARRY_DAYS)."""
    out, last = {}, None
    for d in days:
        v = series.get(d)
        if v is not None:
            last = (d, v)
            out[d] = v
        elif last and date.fromisoformat(d) - date.fromisoformat(last[0]) <= timedelta(days=CARRY_DAYS):
            out[d] = last[1]
        else:
            out[d] = None
    return out


def _at_or_before(series, day):
    keys = [d for d in series if d <= day and series[d] is not None]
    return series[max(keys)] if keys else None


def trend(series, today):
    """Variations et plus bas d'une série {jour: prix} (jours triés, today inclus)."""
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


def sparkline(values):
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    if hi - lo < 1:
        return SPARK[3] * len(values)
    return "".join(SPARK[round((v - lo) / (hi - lo) * (len(SPARK) - 1))] for v in values)


def is_notable(delta, ref, rule):
    """Variation notable : ≥ rule['eur'] €, ou ≥ rule['pct'] % (et au moins rule['min_eur'] €)."""
    if delta is None or not ref:
        return False
    a = abs(delta)
    return a >= rule["eur"] or (a >= rule["min_eur"] and a / ref * 100 >= rule["pct"])


def analyze(cfg, history, today):
    """history = {jour: {url: relevé}} ; renvoie tout ce dont le récap a besoin."""
    days = sorted(d for d in history if d <= today)
    rule = cfg["notable"]
    slots, total_series = [], {d: 0.0 for d in days}
    for slot in cfg["build"]:
        raw = {d: (best_offer(slot["products"], history[d]) or {}).get("price") for d in days}
        carried = _carried(raw, days)
        for d in days:
            total_series[d] = None if total_series[d] is None or carried[d] is None else total_series[d] + carried[d]
        best = best_offer(slot["products"], history.get(today, {}))
        yesterday = best_offer(slot["products"], history.get(_shift(today, 1), {}))
        t = trend(carried, today)
        slots.append({
            "slot": slot["slot"], "best": best, "stale": best is None and carried.get(today) is not None,
            "trend": t, "notable": is_notable(t["d1"], t["prev"], rule),
            "switched_from": (yesterday["product"] if best and yesterday
                              and yesterday["product"] != best["product"] else None),
            "ruptures": [p["name"] for p in slot["products"]
                         if all((history.get(today, {}).get(u) or {}).get("in_stock") is False for u in p["offers"])],
        })

    total = trend(total_series, today)
    last30 = [total_series[d] for d in days if d > _shift(today, 30)]
    lows30 = [(v, d) for d, v in total_series.items() if d > _shift(today, 30) and v is not None]
    low30 = min(lows30) if lows30 else None

    refs = []
    for p in cfg.get("reference", []):
        series = {d: (best_offer([p], history[d]) or {}).get("price") for d in days}
        refs.append({"name": p["name"], "best": best_offer([p], history.get(today, {})),
                     "trend": trend(series, today)})

    today_rows = history.get(today, {})
    failed = {}
    for r in today_rows.values():
        if r["error"]:
            failed[r["merchant"]] = failed.get(r["merchant"], 0) + 1
    return {
        "today": today,
        "budget": cfg["budget"],
        "slots": slots,
        "total": total,
        "spark": sparkline(last30),
        "low30": low30,
        "history_days": len(days),
        "refs": refs,
        "fetched": len(today_rows),
        "failed": failed,
        "ok": sum(1 for r in today_rows.values() if not r["error"]),
    }
