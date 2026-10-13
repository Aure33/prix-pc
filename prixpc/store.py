"""Persistance SQLite : un passage (matin/soir) = un relevé de toutes les fiches."""
import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    ts INTEGER PRIMARY KEY,
    day TEXT,
    moment TEXT
);
CREATE TABLE IF NOT EXISTS prices (
    run INTEGER,
    ts INTEGER,
    day TEXT,
    slot TEXT,
    product TEXT,
    merchant TEXT,
    url TEXT,
    name TEXT,
    price REAL,
    in_stock INTEGER,
    error TEXT
);
CREATE TABLE IF NOT EXISTS pings (
    part TEXT,
    ts INTEGER,
    price REAL
);
-- pages du récap (France, Étranger) : relues par le pager quand on clique sur ◀ ▶
CREATE TABLE IF NOT EXISTS pages (
    message_id TEXT PRIMARY KEY,
    ts INTEGER,
    embeds TEXT,
    png BLOB,
    promos TEXT
);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_prices_run ON prices(run, url)")
        self.db.commit()

    def _migrate(self):
        """v1 : un relevé par jour, sans passage ni nom de fiche -> un passage « matin » par jour."""
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(prices)")}
        for col, kind in (("run", "INTEGER"), ("name", "TEXT"), ("shipping", "REAL")):
            if col not in cols:
                self.db.execute(f"ALTER TABLE prices ADD COLUMN {col} {kind}")
        orphan_days = [r["day"] for r in self.db.execute("SELECT DISTINCT day FROM prices WHERE run IS NULL")]
        for day in orphan_days:
            ts = self.db.execute("SELECT MIN(ts) FROM prices WHERE day = ?", (day,)).fetchone()[0]
            self.db.execute("INSERT OR IGNORE INTO runs (ts, day, moment) VALUES (?, ?, 'matin')", (ts, day))
            self.db.execute("UPDATE prices SET run = ? WHERE day = ? AND run IS NULL", (ts, day))

    def moment_done(self, day, moment):
        return self.db.execute("SELECT 1 FROM runs WHERE day = ? AND moment = ?", (day, moment)).fetchone() is not None

    def record(self, run_ts, day, moment, rows):
        """rows = dicts (ts, slot, product, merchant, url, name, price, in_stock, error)."""
        self.db.execute("INSERT OR REPLACE INTO runs (ts, day, moment) VALUES (?, ?, ?)", (run_ts, day, moment))
        for r in rows:
            stock = None if r["in_stock"] is None else int(bool(r["in_stock"]))
            self.db.execute(
                "INSERT INTO prices (run, ts, day, slot, product, merchant, url, name, price, in_stock, error, "
                "shipping) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_ts, r["ts"], day, r["slot"], r["product"], r["merchant"], r["url"],
                 r.get("name") or None, r["price"], stock, r["error"], r.get("shipping")))

    def runs(self, urls, since_day):
        """Passages depuis since_day, du plus ancien au plus récent :
        [{'ts', 'day', 'moment', 'rows': {url: relevé}}]."""
        out = {}
        for r in self.db.execute("SELECT ts, day, moment FROM runs WHERE day >= ? ORDER BY ts", (since_day,)):
            out[r["ts"]] = {"ts": r["ts"], "day": r["day"], "moment": r["moment"], "rows": {}}
        if not out or not urls:
            return list(out.values())
        marks = ",".join("?" * len(urls))
        q = (f"SELECT run, url, merchant, name, price, in_stock, error, shipping FROM prices "
             f"WHERE day >= ? AND url IN ({marks})")
        for row in self.db.execute(q, (since_day, *urls)):
            if row["run"] in out:
                stock = None if row["in_stock"] is None else bool(row["in_stock"])
                out[row["run"]]["rows"][row["url"]] = {
                    "merchant": row["merchant"], "name": row["name"], "price": row["price"],
                    "in_stock": stock, "error": row["error"], "shipping": row["shipping"]}
        return list(out.values())

    def last_ping(self, part):
        row = self.db.execute("SELECT ts, price FROM pings WHERE part = ? ORDER BY ts DESC LIMIT 1",
                              (part,)).fetchone()
        return (row["ts"], row["price"]) if row else None

    def add_ping(self, part, ts, price):
        self.db.execute("INSERT INTO pings (part, ts, price) VALUES (?, ?, ?)", (part, ts, price))

    def save_pages(self, message_id, ts, embeds, png=None, promos=None):
        self.db.execute("INSERT OR REPLACE INTO pages (message_id, ts, embeds, png, promos) VALUES (?, ?, ?, ?, ?)",
                        (str(message_id), ts, json.dumps(embeds, ensure_ascii=False), png, promos))

    def prune_pages(self, before_ts):
        self.db.execute("DELETE FROM pages WHERE ts < ?", (before_ts,))

    def commit(self):
        self.db.commit()

    def rollback(self):
        self.db.rollback()

    def close(self):
        self.db.close()


def read_pages(path, message_id, timeout=10):
    """Pages d'un récap, en lecture seule (le pager lit pendant que le cron peut écrire)."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=timeout)
    db.row_factory = sqlite3.Row
    try:
        row = db.execute("SELECT ts, embeds, png, promos FROM pages WHERE message_id = ?",
                         (str(message_id),)).fetchone()
    except sqlite3.OperationalError:  # table pas encore créée
        row = None
    finally:
        db.close()
    if row is None:
        return None
    return {"ts": row["ts"], "embeds": json.loads(row["embeds"]), "png": row["png"], "promos": row["promos"]}
