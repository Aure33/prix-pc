"""Codes promo et offres des marchands suivis, lus sur Poulpeo, joints au récap en Markdown.

Poulpeo masque le code complet (révélé au clic, via un lien d'affiliation) : on ne donne
que sa fin et le lien qui l'affiche, sans automatiser ce clic."""
import json
import re
from datetime import datetime, timedelta

from prixpc import http

LD_RE = re.compile(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", re.S | re.I)
BLOCK_RE = re.compile(r'id="r(\d+)"')
TYPE_RE = re.compile(r'data-offer-type="([a-z_]+)"')
CODE_RE = re.compile(r'a-btnSlide__truncateCode">\s*([^<\s]+)')
# accroches marketing à retirer pour garder l'essentiel de l'offre
HOOK_RE = re.compile(r"^(?:[^!?.]{0,40}[!?]\s+)+")
PREFIX_RE = re.compile(r"^code promo [^:]{2,30}:\s*", re.I)
# fin d'accroche sans chiffre (« - Faut-il attendre ? », « , n'hésitez pas à en bénéficier ! »)
TAIL_RE = re.compile(r"(?:\s+-\s+|,\s+(?=(?:n'hésitez|profitez|c'est|le moment|retrouvez|une op|difficile|"
                     r"soulagez|dopez|ménagez|faites)))[^€%\d]*$", re.I)
# « Les cartes graphiques à partir de 62,99 € » : vitrine de prix bas, pas une réduction
SHOWCASE_RE = re.compile(r"(?:à partir de|dès)\s+\d", re.I)
NO_CODE = ("uaeb",)  # cashback Poulpeo (« 6 € crédités ») : pas une offre du marchand


def _ld_offers(page):
    for block in LD_RE.findall(page):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        for node in data.get("@graph", []) if isinstance(data, dict) else []:
            if node.get("@type") == "ItemList":
                for it in node.get("itemListElement", []):
                    if isinstance(it.get("item"), dict) and it["item"].get("@type") == "Offer":
                        yield it["item"]


def _blocks(page):
    """{id d'offre: (type, fin du code)} à partir des blocs HTML de la page."""
    starts = [(m.start(), m.group(1)) for m in BLOCK_RE.finditer(page)]
    out = {}
    for k, (pos, oid) in enumerate(starts):
        blk = page[pos:starts[k + 1][0] if k + 1 < len(starts) else len(page)]
        t, c = TYPE_RE.search(blk), CODE_RE.search(blk)
        out[oid] = (t.group(1) if t else None, c.group(1).lstrip("X") if c else None)
    return out


def clean(name):
    name = re.sub(r"\s+", " ", name).strip()
    short = PREFIX_RE.sub("", HOOK_RE.sub("", name))
    trimmed = TAIL_RE.sub("", short).rstrip(" ,")
    short = trimmed if len(trimmed) >= 15 else short
    short = short or name
    return short[0].upper() + short[1:]


def parse(page, now):
    """Offres en cours de la page Poulpeo d'un marchand, hors cashback Poulpeo."""
    blocks = _blocks(page)
    offers = []
    for o in _ld_offers(page):
        oid = str(o.get("@id", "")).rsplit("-", 1)[-1]
        kind, code_end = blocks.get(oid, (None, None))
        if kind in NO_CODE:
            continue
        try:
            until = datetime.fromisoformat(o["validThrough"])
        except (KeyError, TypeError, ValueError):
            until = None
        if until and until < now:
            continue
        offers.append({"id": oid, "name": clean(str(o.get("name", ""))), "raw": str(o.get("name", "")),
                       "until": until, "is_code": kind == "code", "code_end": code_end,
                       "url": o.get("@id") or o.get("url")})
    return offers


def _has(text, words):
    t = text.lower()
    return any(w.lower() in t for w in words)


def useful(offer, cfg_promos):
    """Offre qui peut servir pour la config : valable sur tout le site ou sur des composants."""
    text = offer["raw"]
    if _has(text, cfg_promos.get("exclude", [])):
        return False
    if _has(text, cfg_promos.get("site_wide", [])):
        return True
    if not offer["is_code"] and SHOWCASE_RE.search(text):
        return False
    return _has(text, cfg_promos.get("components", []))


def collect(cfg, now):
    """{marchand: {'useful': [...], 'other': [...], 'error': str|None}} ; ne lève jamais."""
    cfg_promos = cfg.get("promos") or {}
    out = {}
    for merchant, url in (cfg_promos.get("pages") or {}).items():
        try:
            offers = parse(http.get_text(url), now)
        except Exception as e:  # noqa: BLE001 — sans codes promo, le récap part quand même
            out[merchant] = {"useful": [], "other": [], "error": f"{type(e).__name__}: {e}"[:120], "page": url}
            continue
        offers.sort(key=lambda o: (not o["is_code"], o["until"] or datetime.max.replace(tzinfo=now.tzinfo)))
        out[merchant] = {"useful": [o for o in offers if useful(o, cfg_promos)],
                         "other": [o for o in offers if not useful(o, cfg_promos)], "error": None, "page": url}
    return out


def _until(o, now):
    if not o["until"]:
        return "sans date de fin"
    d = o["until"].date()
    if d == now.date():
        return "⏰ **expire aujourd'hui**"
    if d == now.date() + timedelta(days=1):
        return "⏰ **expire demain**"
    return f"jusqu'au {d.day:02d}/{d.month:02d}/{d.year}"


def expiring(promos, now):
    return [o for p in promos.values() for o in p["useful"]
            if o["until"] and o["until"].date() <= now.date() + timedelta(days=1)]


def markdown(promos, now):
    lines = [f"# Codes promo · {now.day:02d}/{now.month:02d}/{now.year} à {now.hour} h {now.minute:02d}", "",
             "Source : Poulpeo. Le code complet s'affiche en 1 clic sur « voir le code » "
             "(le site le masque, on ne peut donner que sa fin).",
             "", "⚠️ Vérifie toujours dans le panier : un code peut exclure la marketplace, certaines marques "
             "ou demander un montant minimum.", ""]
    for merchant, p in promos.items():
        lines += [f"## {merchant}", ""]
        if p["error"]:
            lines += [f"Page des offres illisible aujourd'hui ({p['error']}) : [voir sur Poulpeo]({p['page']})", ""]
            continue
        lines += ["### Utiles pour ta config", ""]
        if not p["useful"]:
            lines += ["Aucune offre utile en ce moment.", ""]
        for o in p["useful"]:
            kind = "🎟️ **Code**" if o["is_code"] else "🏷️ **Offre sans code**"
            end = f" · code finissant par « …{o['code_end']} »" if o["is_code"] and o["code_end"] else ""
            link = f" · [voir le code]({o['url']})" if o["is_code"] else f" · [voir l'offre]({o['url']})"
            lines.append(f"- {kind} — {o['name']} · {_until(o, now)}{end}{link}")
        lines.append("")
        if p["other"]:
            lines += [f"### Autres offres du site ({len(p['other'])})", ""]
            lines += [f"- {o['name']} ({_until(o, now).replace('**', '')})" for o in p["other"]]
            lines.append("")
    return "\n".join(lines)


def summary(promos, now):
    """Ligne courte du message Discord, ou None s'il n'y a rien à dire."""
    counts = {m: len(p["useful"]) for m, p in promos.items() if p["useful"]}
    failed = [m for m, p in promos.items() if p["error"]]
    if not counts and not failed:
        return None
    total = sum(counts.values())
    parts = [f"🎟️ {total} offre{'s' if total > 1 else ''} utile{'s' if total > 1 else ''}"
             + (" : " + ", ".join(f"{n} chez {m}" for m, n in counts.items()) if counts else "")]
    soon = expiring(promos, now)
    if soon:
        parts.append(f"⏰ {len(soon)} expire{'nt' if len(soon) > 1 else ''} d'ici demain")
    if failed:
        parts.append("illisible : " + ", ".join(failed))
    return " · ".join(parts) + "\nDétails, conditions et liens dans le fichier joint `codes-promo.md`."
