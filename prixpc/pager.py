"""Bot qui change la page du récap quand on clique sur ◀ France / Étranger ▶ : python -m prixpc.pager

Tourne en continu (service systemd prixpc-pager). Il ne calcule rien : prixpc.main enregistre les
deux pages, le graphique et le fichier des codes promo au moment de l'envoi, le pager les remet
dans le message. Les fichiers sont renvoyés à chaque changement de page pour que le graphique
reste dans l'embed affiché."""
import io
import os
import re
import sys
import time

from prixpc import notify
from prixpc.store import read_pages

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE_RE = re.compile(r"^prixpc:page:(\d+)$")
MAX_AGE_DAYS = 30


def respond(record, custom_id, now_ts):
    """Réponse à un clic, sans dépendre de discord.py.

    None si le bouton n'est pas le nôtre ; {'error': texte} à afficher à la seule personne
    qui a cliqué ; sinon {'page', 'embed', 'components', 'files': [(nom, octets, type)]}."""
    m = PAGE_RE.match(custom_id or "")
    if not m:
        return None
    if record is None or now_ts - record["ts"] > MAX_AGE_DAYS * 86400:
        return {"error": "Ce récap est trop ancien pour changer de page : regarde le dernier récap."}
    page = int(m.group(1))
    if page >= len(record["embeds"]):
        return {"error": "Page inconnue."}
    files = []
    if record["png"]:
        files.append((notify.CHART_NAME, bytes(record["png"]), "image/png"))
    if record["promos"]:
        files.append((notify.PROMOS_NAME, record["promos"].encode("utf-8"), "text/markdown"))
    return {"page": page, "embed": record["embeds"][page], "components": notify.buttons(page), "files": files}


def _view(discord, components):
    view = discord.ui.View(timeout=None)
    for b in components[0]["components"]:
        view.add_item(discord.ui.Button(
            label=b["label"], custom_id=b["custom_id"], disabled=b["disabled"],
            style=discord.ButtonStyle.primary if b["style"] == 1 else discord.ButtonStyle.secondary))
    view.stop()  # vue « terminée » : discord.py ne la garde pas, les clics passent par on_interaction
    return view


def main():
    import discord

    from prixpc.main import load_dotenv

    load_dotenv(os.path.join(ROOT, ".env"))
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        sys.exit("[pager] DISCORD_BOT_TOKEN manquant")
    db_path = os.environ.get("PRIXPC_DB", os.path.join(ROOT, "data", "prixpc.db"))
    # les clics arrivent sans aucun intent privilégié
    client = discord.Client(intents=discord.Intents.none())

    @client.event
    async def on_ready():
        print(f"[pager] connecté ({client.user}), base {db_path}", flush=True)

    @client.event
    async def on_interaction(it):
        if it.type != discord.InteractionType.component or it.message is None:
            return
        custom_id = (it.data or {}).get("custom_id", "")
        try:
            res = respond(read_pages(db_path, it.message.id), custom_id, time.time())
        except Exception as e:  # noqa: BLE001 — base occupée ou illisible : on le dit au lieu d'échouer en silence
            print(f"[pager] lecture impossible : {type(e).__name__}: {e}", flush=True)
            res = {"error": "Impossible de charger cette page pour le moment, réessaie dans un instant."}
        if res is None:
            return
        if "error" in res:
            await it.response.send_message(res["error"], ephemeral=True)
            return
        await it.response.edit_message(
            embed=discord.Embed.from_dict(res["embed"]),
            attachments=[discord.File(io.BytesIO(data), filename=name) for name, data, _ in res["files"]],
            view=_view(discord, res["components"]))
        print(f"[pager] message {it.message.id} : page {res['page']} pour {it.user}", flush=True)

    client.run(token)


if __name__ == "__main__":
    main()
