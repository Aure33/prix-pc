"""Persistance SQLite : un passage (matin/soir) = un relevé de toutes les fiches."""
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
        for col, kind in (("run", "INTEGER"), ("name", "TEXT")):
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
                "INSERT INTO prices (run, ts, day, slot, product, merchant, url, name, price, in_stock, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_ts, r["ts"], day, r["slot"], r["product"], r["merchant"], r["url"],
                 r.get("name") or None, r["price"], stock, r["error"]))

    def runs(self, urls, since_day):
        """Passages depuis since_day, du plus ancien au plus récent :
        [{'ts', 'day', 'moment', 'rows': {url: relevé}}]."""
        out = {}
        for r in self.db.execute("SELECT ts, day, moment FROM runs WHERE day >= ? ORDER BY ts", (since_day,)):
            out[r["ts"]] = {"ts": r["ts"], "day": r["day"], "moment": r["moment"], "rows": {}}
        if not out or not urls:
            return list(out.values())
        marks = ",".join("?" * len(urls))
        q = (f"SELECT run, url, merchant, name, price, in_stock, error FROM prices "
             f"WHERE day >= ? AND url IN ({marks})")
        for row in self.db.execute(q, (since_day, *urls)):
            if row["run"] in out:
                stock = None if row["in_stock"] is None else bool(row["in_stock"])
                out[row["run"]]["rows"][row["url"]] = {
                    "merchant": row["merchant"], "name": row["name"], "price": row["price"],
                    "in_stock": stock, "error": row["error"]}
        return list(out.values())

    def last_ping(self, part):
        row = self.db.execute("SELECT ts, price FROM pings WHERE part = ? ORDER BY ts DESC LIMIT 1",
                              (part,)).fetchone()
        return (row["ts"], row["price"]) if row else None

    def add_ping(self, part, ts, price):
        self.db.execute("INSERT INTO pings (part, ts, price) VALUES (?, ?, ?)", (part, ts, price))

    def commit(self):
        self.db.commit()

    def close(self):
        self.db.close()
