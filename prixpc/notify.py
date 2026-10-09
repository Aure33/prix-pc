"""Construction et envoi du récap Discord quotidien."""
import json
import os
import re
from datetime import date

from prixpc import http

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]
GREEN, ORANGE, RED = 0x2ECC71, 0xF1C40F, 0xE74C3C
EMBED_MAX = 5900  # Discord refuse au-delà de 6000 caractères par embed


def eur(v, decimals=False):
    if v is None:
        return "?"
    if decimals and round(v) != v:
        s = f"{v:,.2f}".replace(",", " ").replace(".", ",")
    else:
        s = f"{v:,.0f}".replace(",", " ")
    return f"{s} €"


def signed(d, ref=None):
    """▼12 € (−0,6 %) / ▲30 € / = ; None -> —."""
    if d is None:
        return "—"
    if abs(d) < 0.5:
        return "="
    s = f"{'▼' if d < 0 else '▲'}{eur(abs(d))}"
    if ref:
        s += f" ({'−' if d < 0 else '+'}{abs(d) / ref * 100:.1f} %)".replace(".", ",")
    return s


def _short_day(day):
    d = date.fromisoformat(day)
    return f"{d.day:02d}/{d.month:02d}"


def _title(day):
    d = date.fromisoformat(day)
    return f"Récap prix PC · {JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"


def _header(rep):
    t, budget = rep["total"], rep["budget"]
    if t["now"] is None:
        return "**Total config : incomplet** (un poste n'a aucun prix lisible, voir plus bas)"
    gap = t["now"] - budget
    lines = [f"**Total config : {eur(t['now'])}** · budget {eur(budget)} → "
             + (f"**{eur(-gap)} de marge**" if gap <= 0 else f"**+{eur(gap)}** au-dessus")]
    if rep["history_days"] <= 1:
        lines.append("Premier relevé : l'historique se construit, les variations arrivent dès demain.")
        return "\n".join(lines)
    lines.append(f"Hier {signed(t['d1'], t['prev'])} · 7 j {signed(t['d7'])} · 30 j {signed(t['d30'])}")
    if t["new_low"]:
        lines.append(f"🏆 **Nouveau plus bas suivi** (le précédent : {eur(t['low'])} le {_short_day(t['low_day'])})")
    elif t["low"] is not None:
        lines.append(f"Plus bas suivi : {eur(t['low'])} le {_short_day(t['low_day'])}")
    if rep["spark"]:
        lines.append(f"`{rep['spark']}` ({min(rep['history_days'], 30)} j)")
    return "\n".join(lines)


def _model(name, url=""):
    """Nom de la fiche sans le suffixe de catégorie, avec la marque quand le marchand l'omet."""
    name = re.sub(r",?\s+(carte mère socket \w+|carte graphique|boîtier midi tower|refroidisseur cpu|"
                  r"alimentation modulaire.*|mémoire vive|processeur|ssd)\s*$", "", name.strip(), flags=re.I)
    # Alternate met la marque dans l'URL (alternate.fr/<Marque>/...) mais pas dans le nom
    m = re.match(r"https://www\.alternate\.fr/([^/]+)/", url)
    if m:
        brand = m.group(1).replace("-", " ")
        if brand.lower() not in name.lower():
            name = f"{brand} {name}"
    return name[:80]


def _slot_field(s):
    b, t = s["best"], s["trend"]
    if b is None:
        value = (f"Aucune fiche lisible aujourd'hui · dernier prix connu {eur(t['now'])}" if s["stale"]
                 else "Aucune fiche lisible aujourd'hui")
        return {"name": s["slot"], "value": value}
    parts = [f"**{eur(b['price'], True)}** chez [{b['merchant']}]({b['url']})"]
    if b["rupture"]:
        parts[0] += " ⚠️ rupture partout"
    if b.get("name"):
        parts[0] += f"\n{_model(b['name'], b['url'])}"
    if t["d1"] is not None:
        parts.append(f"hier {signed(t['d1'])}")
    if t["low"] is not None:
        parts.append("🏆 plus bas suivi" if t["new_low"] else f"plus bas {eur(t['low'], True)}")
    value = " · ".join(parts)
    if s["switched_from"]:
        value += f"\n↔ passe devant {s['switched_from']}"
    return {"name": f"{s['slot']} · {b['product']}"[:256], "value": value[:1024]}


def _signals(rep):
    lines = []
    for s in rep["slots"]:
        t, b = s["trend"], s["best"]
        if s["notable"] and b:
            arrow = "🔻" if t["d1"] < 0 else "🔺"
            lines.append(f"{arrow} {s['slot']} : {signed(t['d1'], t['prev'])} → {eur(b['price'], True)} chez {b['merchant']}")
        if t["new_low"] and t["n_days"] >= 3:
            lines.append(f"🏆 {s['slot']} : plus bas depuis le début du suivi")
        for name in s["ruptures"]:
            lines.append(f"❌ {name} : en rupture chez tous les marchands suivis")
    return lines


def _landmark(rep):
    """Constat (pas une prédiction) : où en est le total par rapport à son plus bas sur 30 jours."""
    t, low30 = rep["total"], rep["low30"]
    if rep["history_days"] < 7 or t["now"] is None or not low30:
        return None
    low, day = low30
    if t["now"] <= low:
        return "Le total est à son plus bas des 30 derniers jours."
    pct = f"{(t['now'] - low) / low * 100:.1f}".replace(".", ",")
    return f"Le total est à +{pct} % de son plus bas sur 30 jours ({eur(low)} le {_short_day(day)})."


def _refs(rep):
    lines, total = [], rep["total"]["now"]
    for r in rep["refs"]:
        b = r["best"]
        if not b:
            continue
        line = f"• [{r['name'][:70]}]({b['url']}) : **{eur(b['price'])}** chez {b['merchant']}"
        if r["trend"]["d1"]:
            line += f" ({signed(r['trend']['d1'])})"
        if total:
            diff = b["price"] - total
            line += f" → {eur(abs(diff))} {'de plus' if diff > 0 else 'de moins'} que la config en pièces"
        lines.append(line)
    return lines


def build_embed(rep, deals=(), deal_errors=()):
    t, budget = rep["total"], rep["budget"]
    color = RED if t["now"] is None or t["now"] > budget * 1.1 else ORANGE if t["now"] > budget else GREEN
    fields = [_slot_field(s) for s in rep["slots"]]
    signals = _signals(rep)
    if signals:
        fields.append({"name": "Signaux du jour", "value": "\n".join(signals)[:1024]})
    landmark = _landmark(rep)
    if landmark:
        fields.append({"name": "Repère", "value": landmark})
    refs = _refs(rep)
    if refs:
        fields.append({"name": "PC montés équivalents (référence)", "value": "\n".join(refs)[:1024]})
    if deals:
        lines = [f"• [{d['title'][:90]}]({d['url']})" + (f" — {d['price']}" if d["price"] else "")
                 + (f" chez {d['merchant']}" if d["merchant"] else "") for d in deals]
        fields.append({"name": "Bons plans Dealabs (24 h)", "value": "\n".join(lines)[:1024]})
    footer = f"Fiches lues : {rep['ok']}/{rep['fetched']}"
    if rep["failed"]:
        footer += " · échecs : " + ", ".join(f"{m} ({n})" for m, n in sorted(rep["failed"].items()))
    if deal_errors:
        footer += " · Dealabs KO : " + ", ".join(deal_errors)
    embed = {"title": _title(rep["today"]), "description": _header(rep)[:4096], "color": color,
             "fields": fields[:25], "footer": {"text": footer[:2048]}}
    return _fit(embed)


def _size(embed):
    return (len(embed["title"]) + len(embed["description"]) + len(embed["footer"]["text"])
            + sum(len(f["name"]) + len(f["value"]) for f in embed["fields"]))


def _fit(embed):
    """Retire les sections facultatives (deals, puis références) si l'embed dépasse la limite."""
    for optional in ("Bons plans Dealabs (24 h)", "PC montés équivalents (référence)"):
        if _size(embed) <= EMBED_MAX:
            break
        embed["fields"] = [f for f in embed["fields"] if f["name"] != optional]
    return embed


def _target():
    """Webhook si fourni, sinon bot (token + salon). Renvoie (url, headers) ou None."""
    if os.environ.get("DISCORD_WEBHOOK_URL"):
        return os.environ["DISCORD_WEBHOOK_URL"], {}
    token, channel = os.environ.get("DISCORD_BOT_TOKEN"), os.environ.get("DISCORD_CHANNEL_ID")
    if token and channel:
        return (f"https://discord.com/api/v10/channels/{channel}/messages",
                # Discord rejette (40333) les bots avec un User-Agent de navigateur
                {"Authorization": f"Bot {token}",
                 "User-Agent": "DiscordBot (https://github.com/prix-pc, 1.0)"})
    return None


def send(embed, dry_run=False):
    target = _target()
    if dry_run or not target:
        if not dry_run:
            print("[notify] ni webhook ni bot+salon configuré : affichage seulement")
        print(json.dumps(embed, ensure_ascii=False, indent=2))
        return
    url, headers = target
    http.post_json(url, {"embeds": [embed]}, headers)
