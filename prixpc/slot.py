"""Créneau du passage (matin/soir, heure de Paris) ; stdlib seule pour tourner avant le pip install.

python -m prixpc.slot --db data/prixpc.db [--moment auto|matin|soir] [--force]
Affiche le créneau à traiter, ou rien s'il n'y a rien à faire ; écrit aussi run/moment
dans $GITHUB_OUTPUT quand il existe."""
import argparse
import os
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
# GitHub ne connaît que l'UTC : le cron tire à 6 h et 7 h UTC (puis 16 h et 17 h),
# le premier tir qui tombe dans le créneau fait le travail, les autres voient qu'il est fait
WINDOWS = {"matin": (8, 13), "soir": (18, 23)}


def pick_moment(now):
    for moment, (start, end) in WINDOWS.items():
        if start <= now.hour < end:
            return moment
    return None


def moment_done(db_path, day, moment):
    if not os.path.exists(db_path):
        return False
    db = sqlite3.connect(db_path)
    try:
        return db.execute("SELECT 1 FROM runs WHERE day = ? AND moment = ?", (day, moment)).fetchone() is not None
    except sqlite3.OperationalError:  # base v1 sans table runs
        return False
    finally:
        db.close()


def resolve(db_path, requested="auto", force=False, now=None):
    """Renvoie (créneau, raison) ; créneau vaut None s'il n'y a rien à faire."""
    now = now or datetime.now(PARIS)
    moment = pick_moment(now) if requested == "auto" else requested
    if moment is None:
        return None, f"hors créneau ({now:%H:%M} à Paris)"
    if not force and moment_done(db_path, now.date().isoformat(), moment):
        return None, f"récap du {moment} déjà envoyé aujourd'hui"
    return moment, f"récap du {moment}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--moment", default="auto", choices=["auto", "matin", "soir"])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    moment, reason = resolve(args.db, args.moment, args.force)
    print(f"[créneau] {reason}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"run={'true' if moment else 'false'}\nmoment={moment or ''}\n")


if __name__ == "__main__":
    main()
