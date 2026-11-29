"""Storage layer. SQLite by default (local, EXE, demo). Set DATABASE_URL=postgresql://... to use Postgres
(for example Supabase). main.py uses the same calls for both: conn().execute(sql_with_question_marks, params)."""
import json, os, re, sqlite3
from datetime import datetime

DB_PATH = os.getenv("INDAS_DB", "indas.db")
DATABASE_URL = os.getenv("DATABASE_URL")
USE_PG = bool(DATABASE_URL and DATABASE_URL.startswith(("postgres://", "postgresql://")))

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS leases(id INTEGER PRIMARY KEY AUTOINCREMENT, entity TEXT, name TEXT, start TEXT,
  term INTEGER, pay REAL, esc REAL, ibr REAL, timing TEXT, mod_month INTEGER, new_pay REAL, ext INTEGER,
  new_ibr REAL, term_month INTEGER, term_type TEXT, scope REAL, term_pay REAL);
CREATE TABLE IF NOT EXISTS deposits(id INTEGER PRIMARY KEY AUTOINCREMENT, entity TEXT, name TEXT,
  amount REAL, years INTEGER, market_rate REAL, start TEXT);
CREATE TABLE IF NOT EXISTS holdings(id INTEGER PRIMARY KEY AUTOINCREMENT, entity TEXT, symbol TEXT,
  qty REAL, avg_cost REAL, category TEXT);
CREATE TABLE IF NOT EXISTS prices(price_date TEXT, symbol TEXT, close REAL, PRIMARY KEY(price_date, symbol));
CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, "user" TEXT,
  action TEXT, detail TEXT);
"""
# Postgres version of the same schema (also kept in supabase/schema.sql with row-level security added)
PG_SCHEMA = SQLITE_SCHEMA.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY").replace(" REAL", " DOUBLE PRECISION")


class _Cur:
    def __init__(self, cur, lastrowid=None):
        self._c, self.lastrowid = cur, lastrowid
    def fetchone(self): return self._c.fetchone()
    def fetchall(self): return self._c.fetchall()
    def __iter__(self): return iter(self._c.fetchall())


class _PgConn:
    """Makes a psycopg connection behave like the sqlite3 one used by main.py."""
    def __init__(self):
        import psycopg
        from psycopg.rows import dict_row
        self._c = psycopg.connect(DATABASE_URL, row_factory=dict_row)

    @staticmethod
    def _translate(sql):
        sql = sql.replace("?", "%s")
        if re.match(r"\s*INSERT OR REPLACE INTO prices", sql, re.I):
            sql = re.sub(r"INSERT OR REPLACE INTO", "INSERT INTO", sql, flags=re.I) + \
                  " ON CONFLICT (price_date, symbol) DO UPDATE SET close = EXCLUDED.close"
        return sql

    def execute(self, sql, params=()):
        sql = self._translate(sql)
        wants_id = bool(re.match(r"\s*INSERT INTO (leases|deposits|holdings|audit_log)\b", sql, re.I))
        if wants_id: sql += " RETURNING id"
        cur = self._c.execute(sql, tuple(params))
        last = cur.fetchone()["id"] if wants_id else None
        return _Cur(cur, last)

    def executemany(self, sql, seq):
        with self._c.cursor() as cur:
            cur.executemany(self._translate(sql), [tuple(p) for p in seq])

    def __enter__(self): return self
    def __exit__(self, et, ev, tb):
        (self._c.rollback if et else self._c.commit)()
        self._c.close()


class _LiteConn:
    def __init__(self):
        self._c = sqlite3.connect(DB_PATH)
        self._c.row_factory = sqlite3.Row
    def execute(self, sql, params=()):
        cur = self._c.execute(sql, tuple(params))
        return _Cur(cur, cur.lastrowid)
    def executemany(self, sql, seq): self._c.executemany(sql, seq)
    def executescript(self, s): self._c.executescript(s)
    def __enter__(self): return self
    def __exit__(self, et, ev, tb):
        (self._c.rollback if et else self._c.commit)()
        self._c.close()


def conn():
    return _PgConn() if USE_PG else _LiteConn()


def init():
    with conn() as c:
        if USE_PG:
            for stmt in [s for s in PG_SCHEMA.split(";") if s.strip()]:
                c.execute(stmt)
        else:
            c.executescript(SQLITE_SCHEMA)


def audit(user, action, detail):
    with conn() as c:
        c.execute('INSERT INTO audit_log(ts,"user",action,detail) VALUES(?,?,?,?)',
                  (datetime.now().isoformat(timespec="seconds"), user, action, json.dumps(detail, default=str)))


def seed_demo():
    """Sample data so a fresh or restarted demo deployment has something to calculate. Runs only when the lease table is empty.
    Prices are dated 2020-01-01 so they act as the 'last available price' for any later date: DEMO ONLY, not real market prices."""
    with conn() as c:
        if c.execute("SELECT COUNT(*) AS n FROM leases").fetchone()["n"]:
            return
        leases = [
            ("demo", "Head office", "2026-04-01", 36, 100000, 5, 9, "a", 18, 110000, 12, 9.5, None, "f", None, None),
            ("demo", "Warehouse", "2025-10-01", 60, 250000, 3, 10, "r", None, None, None, None, 12, "p", 40, 50000),
            ("demo", "Vehicles", "2026-07-01", 24, 40000, 0, 8.5, "r", None, None, None, None, 6, "f", None, 15000)]
        c.executemany("INSERT INTO leases(entity,name,start,term,pay,esc,ibr,timing,mod_month,new_pay,ext,new_ibr,term_month,term_type,scope,term_pay) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", leases)
        c.executemany("INSERT INTO holdings(entity,symbol,qty,avg_cost,category) VALUES(?,?,?,?,?)",
                      [("demo", "RELIANCE", 100, 1100, "FVTPL"), ("demo", "TCS", 50, 3300, "FVOCI")])
        c.executemany("INSERT OR REPLACE INTO prices VALUES(?,?,?)", [("2020-01-01", "RELIANCE", 1245.5), ("2020-01-01", "TCS", 3180.25)])
    audit("system", "seed_demo", {"note": "demo data loaded; replace before real use"})
