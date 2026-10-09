"""Persistance SQLite : un relevé de prix par fiche et par jour (heure de Paris)."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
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
CREATE INDEX IF NOT EXISTS idx_prices_day ON prices(day, url);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def record(self, day, rows):
        """rows = dicts (ts, slot, product, merchant, url, name, price, in_stock, error).

        Un second run le même jour remplace le relevé de chaque fiche au lieu de le doubler."""
        for r in rows:
            self.db.execute("DELETE FROM prices WHERE day = ? AND url = ?", (day, r["url"]))
            stock = None if r["in_stock"] is None else int(bool(r["in_stock"]))
            self.db.execute(
                "INSERT INTO prices (ts, day, slot, product, merchant, url, name, price, in_stock, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (r["ts"], day, r["slot"], r["product"], r["merchant"], r["url"], r.get("name") or None,
                 r["price"], stock, r["error"]))

    def history(self, urls, since_day):
        """{day: {url: row}} pour les fiches demandées, depuis since_day inclus."""
        out = {}
        marks = ",".join("?" * len(urls))
        q = (f"SELECT day, url, merchant, name, price, in_stock, error FROM prices "
             f"WHERE day >= ? AND url IN ({marks}) ORDER BY day")
        for row in self.db.execute(q, (since_day, *urls)):
            stock = None if row["in_stock"] is None else bool(row["in_stock"])
            out.setdefault(row["day"], {})[row["url"]] = {
                "merchant": row["merchant"], "name": row["name"], "price": row["price"],
                "in_stock": stock, "error": row["error"]}
        return out

    def commit(self):
        self.db.commit()

    def close(self):
        self.db.close()
