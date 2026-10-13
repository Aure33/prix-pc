"""Construction et envoi du récap Discord (8 h et 18 h)."""
import json
import os
import re
from datetime import date, timedelta

from prixpc import http

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]
GREEN, ORANGE, RED = 0x2ECC71, 0xF1C40F, 0xE74C3C
EMBED_MAX = 5900  # Discord refuse au-delà de 6000 caractères par message
CHART_NAME = "prix.png"
PROMOS_NAME = "codes-promo.md"


def eur(v, decimals=False):
    if v is None:
        return "?"
    if decimals and round(v) != v:
        s = f"{v:,.2f}".replace(",", " ").replace(".", ",")
    else:
        s = f"{v:,.0f}".replace(",", " ")
    return f"{s} €"


def pct(v):
    return f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}".replace(".", ",")


def _short_day(day):
    d = date.fromisoformat(day)
    return f"{d.day:02d}/{d.month:02d}"


def _title(day, moment):
    d = date.fromisoformat(day)
    return f"Récap prix PC · {JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} · {'8 h' if moment == 'matin' else '18 h'}"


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


def change(d, since="qu'hier"):
    """Variation en mots : « 📉 12 € de moins qu'hier » ; None si rien n'a bougé."""
    if d is None or abs(d) < 0.5:
        return None
    return f"📉 {eur(abs(d))} de moins {since}" if d < 0 else f"📈 {eur(abs(d))} de plus {since}"


def _informative(model, label):
    """Le nom de la fiche apporte-t-il quelque chose au nom du produit ? (sinon on ne le répète pas)"""
    words = lambda x: set(re.findall(r"[a-z0-9]+", x.lower()))  # noqa: E731
    return not words(label) <= words(model)


def _who(part, n_builds):
    return "toutes les configs" if len(part["builds"]) == n_builds else ", ".join(part["builds"])


def _header(rep):
    lines = []
    for b in rep["builds"]:
        t = b["trend"]
        if t["now"] is None:
            lines.append(f"**{b['title']}** : prix incomplet aujourd'hui (une pièce illisible)")
            continue
        notes = []
        if rep["history_days"] > 1:
            if t["new_low"]:
                notes.append("🏆 son prix le plus bas depuis le début du suivi")
            else:
                moves = [x for x in (change(t["d1"]), change(b["since_morning"], "qu'à 8 h")) if x]
                notes += moves or ["prix stable"]
        ok = "✅ " if t["now"] <= b["budget"] else ""
        lines.append(f"{ok}**{b['title']}** : **{eur(t['now'])}**" + (" — " + " · ".join(notes) if notes else ""))
    if rep["history_days"] < 7:
        first = date.fromisoformat(rep["today"]) + timedelta(days=7 - rep["history_days"])
        has_deals = any(p.get("deals") for p in rep["parts"].values())
        lines.append(f"\n*Conseils d'achat à partir du {first.day:02d}/{first.month:02d}, "
                     f"quand il y aura 7 jours de relevés.*"
                     + (" *Dealabs donne déjà un repère.*" if has_deals else ""))
    return "\n".join(lines)


def _advice_lines(rep):
    order = {"buy": 0, "good": 1, "wait": 2}
    n = len(rep["builds"])
    lines = []
    parts = sorted(rep["parts"].values(), key=lambda p: order.get(p["advice"].get("level"), 9))
    for p in parts:
        a, b = p["advice"], p["best"]
        level = a.get("level")
        if level is None:
            continue
        name = f"**{p['slot']}** {p['label']}"
        if a.get("deal") and level == "buy":
            d = a["deal"]
            lines.append(f"🟢 {name} : deal Dealabs [{eur(d['price'], True)} chez {d['merchant'] or '?'}]({d['url']}) "
                         f"(−{pct((a['now'] - d['price']) / a['now'] * 100)} % vs {eur(a['now'])} chez nos marchands)"
                         f" · {_who(p, n)}")
            continue
        where = f" chez [{b['merchant']}]({b['url']})" if b else ""
        if level in ("buy", "good"):
            since = ("plus bas depuis le début du suivi" if a["since_start"]
                     else f"plus bas depuis {a['days']} j")
            extra = (f", −{pct(a['below_avg'])} % vs moyenne 30 j" if (a.get("below_avg") or 0) >= 1 else "")
            icon = "🟢" if level == "buy" else "🟡"
            lines.append(f"{icon} {name} : {eur(a['now'], True)}{where} — {since}{extra} · {_who(p, n)}")
        else:
            lines.append(f"🔴 {name} : {eur(a['now'], True)} — +{pct(a['above_low'])} % au-dessus de son "
                         f"plus bas 30 j ({eur(a['low30'], True)}), mieux vaut attendre")
    if not lines:
        enough = any(p["advice"].get("enough") for p in rep["parts"].values())
        lines.append("Rien de remarquable : les prix sont dans leur moyenne." if enough
                     else "Pas encore de signal (historique trop court, aucun deal Dealabs moins cher).")
    return lines


def _part_field(p, moment):
    b, t = p["best"], p["trend"]
    if b is None:
        value = (f"Fiches illisibles aujourd'hui · dernier prix connu : {eur(t['now'])}" if p["stale"]
                 else "Fiches illisibles aujourd'hui")
        return {"name": f"{p['slot']} · {p['label']}"[:256], "value": value}
    first = f"**{eur(b['price'], True)}** chez [{b['merchant']}]({b['url']})"
    notes = [x for x in (change(t["d1"]),
                         change(p["since_morning"], "qu'à 8 h") if moment == "soir" else None) if x]
    if t["new_low"] and t["n_days"] >= 3:
        notes.insert(0, "🏆 plus bas depuis le début du suivi")
    lines = [first + (" — " + " · ".join(notes) if notes else "")]
    if b["rupture"]:
        lines.append("⚠️ en rupture chez tous les marchands suivis")
    if b.get("name"):
        model = _model(b["name"], b["url"])
        if _informative(model, b["product"]):
            lines.append(f"Modèle : {model}")
    if t["low"] is not None and t["now"] is not None and t["now"] > t["low"] * 1.01:
        d = date.fromisoformat(t["low_day"])
        lines.append(f"Plus bas vu : {eur(t['low'], True)} le {d.day:02d}/{d.month:02d}")
    low = (p.get("deals") or {}).get("low")
    if low and low["price"] < b["price"]:
        d = low["when"]
        lines.append(f"Plus bas sur Dealabs (90 j) : [{eur(low['price'], True)}]({low['url']}) "
                     f"chez {low['merchant'] or '?'} le {d.day:02d}/{d.month:02d}")
    if p["switched_from"]:
        lines.append(f"↔ moins cher aujourd'hui que {p['switched_from']}")
    return {"name": f"{p['slot']} · {b['product']}"[:256], "value": _join(lines)}


def _moves(rep):
    lines = []
    for p in rep["parts"].values():
        t, b = p["trend"], p["best"]
        if p["notable"] and b:
            pct_txt = pct(abs(t["d1"]) / t["prev"] * 100)
            lines.append(f"{change(t['d1'])} sur {p['slot']} {p['label']} ({pct_txt} %), "
                         f"maintenant {eur(b['price'], True)} chez {b['merchant']}")
        for name in p["ruptures"]:
            lines.append(f"❌ {name} : en rupture chez tous les marchands suivis")
    return lines


def _deal_lines(rep, limit=6):
    """Deals actifs moins chers et nouveaux deals, hors ceux déjà cités dans les conseils."""
    seen = {p["advice"]["deal"]["url"] for p in rep["parts"].values() if p["advice"].get("deal")}
    active, new = [], []
    for p in rep["parts"].values():
        d = p.get("deals") or {}
        for x in d.get("active", []):
            active.append((p, x))
        for x in d.get("new", []):
            new.append((p, x))
    lines = []
    for p, x in sorted(active, key=lambda px: px[1]["price"] / (px[0]["trend"]["now"] or px[1]["price"])):
        if x["url"] not in seen:
            seen.add(x["url"])
            lines.append(f"• {p['slot']} : [{x['title'][:70]}]({x['url']}) — **{eur(x['price'], True)}** "
                         f"chez {x['merchant'] or '?'} (actif, moins cher que nos marchands)")
    for p, x in new:
        if x["url"] not in seen:
            seen.add(x["url"])
            lines.append(f"• {p['slot']} : [{x['title'][:70]}]({x['url']}) — {eur(x['price'], True)} "
                         f"chez {x['merchant'] or '?'}" + (" (expiré)" if x["expired"] else " (nouveau)"))
    return lines[:limit]


def _refs(rep):
    lines = []
    totals = {b["name"]: b["trend"]["now"] for b in rep["builds"]}
    for r in rep["refs"]:
        b = r["best"]
        if not b:
            continue
        line = f"• [{r['name'][:70]}]({b['url']}) : **{eur(b['price'])}**"
        total = totals.get(r.get("build"))
        if total:
            diff = b["price"] - total
            line += f" → {eur(abs(diff))} {'de plus' if diff > 0 else 'de moins'} que la config {r['build']} en pièces"
        lines.append(line)
    return lines


def _join(lines, limit=1024):
    out, size = [], 0
    for line in lines:
        if size + len(line) + (1 if out else 0) > limit:
            break
        out.append(line)
        size += len(line) + (1 if len(out) > 1 else 0)
    return "\n".join(out)


def _size(embed):
    return (len(embed["title"]) + len(embed["description"]) + len(embed["footer"]["text"])
            + sum(len(f["name"]) + len(f["value"]) for f in embed["fields"]))


def build_embed(rep, deal_errors=(), promo_line=None, abroad_line=None):
    gaps = [b["trend"]["now"] - b["budget"] for b in rep["builds"] if b["trend"]["now"] is not None]
    best_gap = min(gaps) if gaps else None
    color = (RED if best_gap is None else GREEN if best_gap <= 0
             else ORANGE if best_gap <= 0.1 * rep["builds"][0]["budget"] else RED)
    advice = _advice_lines(rep)
    # tant que l'historique est trop court, l'en-tête dit déjà quand les conseils arrivent
    quiet = rep["history_days"] < 7 and not any(p["advice"].get("level") for p in rep["parts"].values())
    fields = [] if quiet else [{"name": "Conseils d'achat", "value": _join(advice)}]
    if abroad_line:
        fields.append({"name": "🌍 Étranger", "value": abroad_line[:1024]})
    if promo_line:
        fields.append({"name": "Codes promo", "value": promo_line[:1024]})
    fields += [_part_field(p, rep["moment"]) for p in rep["parts"].values()]
    moves = _moves(rep)
    if moves:
        fields.append({"name": "Mouvements", "value": _join(moves)})
    deals = _deal_lines(rep)
    if deals:
        fields.append({"name": "Dealabs", "value": _join(deals)})
    refs = _refs(rep)
    if refs:
        fields.append({"name": "PC montés équivalents", "value": _join(refs)})
    footer = f"Fiches lues : {rep['ok']}/{rep['fetched']}"
    if rep["failed"]:
        footer += " · échecs : " + ", ".join(f"{m} ({n})" for m, n in sorted(rep["failed"].items()))
    if rep["dead"]:
        footer += " · à remplacer (3 échecs de suite) : " + ", ".join(
            f"{d['slot']} chez {d['merchant']}" for d in rep["dead"][:5])
    if deal_errors:
        footer += " · Dealabs KO : " + ", ".join(deal_errors[:3])
    embed = {"title": _title(rep["today"], rep["moment"]), "description": _header(rep)[:4096],
             "color": color, "fields": fields[:25], "footer": {"text": footer[:2048]}}
    return _fit(embed)


def _fit(embed):
    """Allège l'embed s'il dépasse la limite : références, puis lignes Dealabs, puis détails des pièces, puis deals."""
    steps = [
        lambda f: None if f["name"] == "PC montés équivalents" else f,
        lambda f: {**f, "value": "\n".join(l for l in f["value"].split("\n") if not l.startswith("Plus bas sur Dealabs"))},
        lambda f: f if " · " not in f["name"] else {**f, "value": f["value"].split("\n")[0]},
        lambda f: None if f["name"] == "Dealabs" else f,
    ]
    for step in steps:
        if _size(embed) <= EMBED_MAX:
            break
        embed["fields"] = [x for x in (step(f) for f in embed["fields"]) if x]
    return embed


def abroad_line(ab):
    """Renvoi d'une ligne vers la page Étranger, ou None s'il n'y a rien d'intéressant."""
    cheaper = [p for p in ab["parts"].values() if p["cheaper"]]
    only = [p for p in ab["parts"].values() if p["only_abroad"]]
    bits = []
    if cheaper:
        n = len(cheaper)
        bits.append(f"{n} pièce{'s' if n > 1 else ''} moins chère{'s' if n > 1 else ''} à l'étranger, jusqu'à "
                    f"{eur(max(p['saving'] for p in cheaper))} d'économie livraison comprise")
    if only:
        bits.append("en stock seulement à l'étranger : " + ", ".join(f"{p['slot']} {p['label']}" for p in only))
    return " · ".join(bits) + " → bouton **Étranger ▶**" if bits else None


def _offer(o):
    return f"**{eur(o['total'], True)}** livré chez {o['flag']} [{o['merchant']}]({o['url']})"


def build_abroad_embed(rep, ab):
    """Page Étranger : ce qui revient moins cher livré en France, puis le reste en une ligne par pièce."""
    parts = list(ab["parts"].values())
    cheaper = sorted((p for p in parts if p["cheaper"]), key=lambda p: -p["saving"])
    lines = [f"🟢 **{p['slot']}** · {p['best']['product']} : {_offer(p['best'])} — "
             f"{eur(p['saving'])} de moins qu'en France ({eur(p['fr_price'], True)} chez {p['fr']['merchant']})"
             for p in cheaper]
    fields = [{"name": "Moins cher qu'en France", "value": _join(lines)}] if lines else []
    groups = [f"🛒 {g['flag']} **{g['merchant']}** : " + " + ".join(p["slot"] for p in g["parts"])
              + f" → {eur(g['saving'])} d'économie avec une seule livraison" for g in ab["groups"]]
    if groups:
        fields.append({"name": "Commande groupée", "value": _join(groups)})
    only = [f"🟠 **{p['slot']}** · {p['best']['product']} : en rupture en France, {_offer(p['best'])}"
            for p in parts if p["only_abroad"]]
    if only:
        fields.append({"name": "En stock seulement à l'étranger", "value": _join(only)})
    rest = []
    for p in parts:
        if p["cheaper"] or p["only_abroad"] or not p["tracked"] or p["best"] is None or p["saving"] is None:
            continue
        o, gap = p["best"], -p["saving"]
        # sans lien : une ligne courte par pièce, pour que toutes tiennent dans le champ
        rest.append(f"• {p['slot']} · {p['label']} : {eur(abs(gap))} "
                    + ("de plus" if gap >= 0 else "de moins seulement") + f" ({o['flag']} {o['merchant']})")
    if rest:
        fields.append({"name": "Pas mieux qu'en France (écart avec la France, livraison comprise)",
                       "value": _join(rest)})
    missing = [f"{p['slot']} {p['label']}" for p in parts if p["tracked"] and p["best"] is None]
    if missing:
        fields.append({"name": "Aucune offre en stock à l'étranger", "value": _join([", ".join(missing)])})

    desc = ("Prix **livrés en France** (TVA française et frais de port compris), comparés au meilleur prix "
            "des sites français.")
    if not cheaper:
        desc += "\n\nRien de moins cher qu'en France aujourd'hui."
    footer = f"Sites : {', '.join(ab['shops'])} · fiches lues : {ab['ok']}/{ab['fetched']}"
    if ab["failed"]:
        footer += " · échecs : " + ", ".join(f"{m} ({n})" for m, n in sorted(ab["failed"].items()))
    footer += " · Garantie légale de 2 ans dans toute l'UE ; un retour se fait vers le pays du vendeur."
    title = _title(rep["today"], rep["moment"]).replace("Récap prix PC", "🌍 Étranger")
    embed = {"title": title, "description": desc, "color": GREEN if cheaper else 0x95A5A6,
             "fields": fields[:25], "footer": {"text": footer[:2048]}}
    while _size(embed) > EMBED_MAX and embed["fields"]:
        embed["fields"].pop()
    return embed


PAGE_LABELS = ["◀ France", "Étranger ▶"]


def buttons(page):
    """Rangée de boutons du récap : la page affichée est en bleu et désactivée."""
    return [{"type": 1, "components": [
        {"type": 2, "style": 1 if i == page else 2, "label": label, "custom_id": f"prixpc:page:{i}",
         "disabled": i == page} for i, label in enumerate(PAGE_LABELS)]}]


def mention_text(rep, due, mention_id):
    """Ligne de mention pour les pièces passées en 🟢 (due = [(pièce, prix)])."""
    if not due or not mention_id:
        return None
    names = []
    for pid, price in due:
        p = rep["parts"][pid]
        names.append(f"{p['slot']} {p['label']} ({eur(price, True)})")
    return f"<@{mention_id}> 🟢 Bon moment pour acheter : " + ", ".join(names)


def _target():
    """Webhook si fourni, sinon bot (token + salon). Renvoie (url, headers) ou None."""
    if os.environ.get("DISCORD_WEBHOOK_URL"):
        return os.environ["DISCORD_WEBHOOK_URL"], {}
    token, channel = os.environ.get("DISCORD_BOT_TOKEN"), os.environ.get("DISCORD_CHANNEL_ID")
    if token and channel:
        return (f"https://discord.com/api/v10/channels/{channel}/messages", _bot_headers(token))
    return None


def _bot_headers(token):
    # Discord rejette (40333) les bots avec un User-Agent de navigateur
    return {"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (https://github.com/prix-pc, 1.0)"}


def resolve_mention_id():
    """DISCORD_MENTION_ID, sinon le propriétaire du serveur du salon (bot uniquement)."""
    if os.environ.get("DISCORD_MENTION_ID"):
        return os.environ["DISCORD_MENTION_ID"]
    token, channel = os.environ.get("DISCORD_BOT_TOKEN"), os.environ.get("DISCORD_CHANNEL_ID")
    if not (token and channel):
        return None
    try:
        guild = http.get_json(f"https://discord.com/api/v10/channels/{channel}", _bot_headers(token)).get("guild_id")
        return http.get_json(f"https://discord.com/api/v10/guilds/{guild}", _bot_headers(token)).get("owner_id")
    except Exception as e:  # noqa: BLE001 — sans mention, le récap part quand même
        print(f"[notify] propriétaire du serveur introuvable : {e}")
        return None


def attach_chart(embeds):
    """Le graphique s'affiche dans l'embed de chaque page (sinon Discord le montre en vrac sous l'autre page)."""
    for e in embeds:
        e["image"] = {"url": f"attachment://{CHART_NAME}"}


def send(embed, content=None, mention_id=None, png=None, dry_run=False, promos_md=None, extra_pages=()):
    """Envoie le récap ; avec extra_pages (bot uniquement), ajoute les boutons ◀ ▶.
    Renvoie le message créé (dict de l'API) ou None."""
    payload = {"embeds": [embed], "allowed_mentions": {"users": [mention_id]} if mention_id else {"parse": []}}
    if content:
        payload["content"] = content
    files = []
    if png:
        attach_chart([embed, *extra_pages])
        files.append((CHART_NAME, png, "image/png"))
    if promos_md:
        files.append((PROMOS_NAME, promos_md.encode("utf-8"), "text/markdown"))
    if files:
        payload["attachments"] = [{"id": i, "filename": name} for i, (name, _, _) in enumerate(files)]
    target = _target()
    # un webhook ne peut pas porter de boutons : les pages ne marchent qu'avec le bot
    if extra_pages and (dry_run or (target and "Authorization" in target[1])):
        payload["components"] = buttons(0)
    if dry_run or not target:
        if not dry_run:
            print("[notify] ni webhook ni bot+salon configuré : affichage seulement")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        for page in extra_pages:
            print(json.dumps(page, ensure_ascii=False, indent=2))
        return None
    url, headers = target
    if files:
        return http.post_multipart(url, payload, files, headers)
    return http.post_json(url, payload, headers)
