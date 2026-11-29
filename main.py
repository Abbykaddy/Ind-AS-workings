"""Ind AS workings API.  Run:  uvicorn main:app --reload   then open /docs"""
import csv, io, os, secrets
from datetime import date
from typing import Optional
from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import db, engine

app = FastAPI(title="Ind AS Workings API", version="1.1")
API_KEY = os.getenv("INDAS_API_KEY")  # admin key; leave unset for local use only
# Optional lower-privilege keys: viewer = read and calculate, preparer = also add data, admin = also delete and read the audit log
KEYS = {k: r for k, r in ((API_KEY, "admin"), (os.getenv("INDAS_PREPARER_KEY"), "preparer"), (os.getenv("INDAS_VIEWER_KEY"), "viewer")) if k}
RANK = {"viewer": 1, "preparer": 2, "admin": 3}
if os.getenv("INDAS_REQUIRE_KEY") == "1" and not API_KEY:
    # Public deployments set INDAS_REQUIRE_KEY=1 so the API can never start open to the internet.
    raise RuntimeError("INDAS_REQUIRE_KEY=1 but INDAS_API_KEY is not set. Refusing to start without a key.")
ORIGINS = [o.strip() for o in os.getenv("INDAS_CORS_ORIGINS", "").split(",") if o.strip()]
if ORIGINS:  # browsers may call the API only from these front-end addresses (for example your Lovable site)
    app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["*"], allow_headers=["*"])
db.init()
if os.getenv("INDAS_SEED") == "demo":
    db.seed_demo()


def _role_of(key):
    for k, r in KEYS.items():
        if secrets.compare_digest((key or "").encode(), k.encode()): return r
    return None


def need(role):
    """Dependency factory: the caller's key must carry at least `role`. With no keys configured (local use) everything is open."""
    def dep(x_api_key: Optional[str] = Header(None), x_user: str = Header("anonymous")):
        if KEYS:
            have = _role_of(x_api_key)
            if have is None: raise HTTPException(401, "Invalid or missing X-API-Key header")
            if RANK[have] < RANK[role]: raise HTTPException(403, f"This key has the '{have}' role; '{role}' is required")
        return x_user
    return dep


user = need("viewer")
preparer = need("preparer")
admin = need("admin")


class LeaseIn(BaseModel):
    entity: str = "default"
    name: str
    start: date
    term: int
    pay: float
    esc: float = 0
    ibr: float
    timing: str = "r"
    mod_month: Optional[int] = None
    new_pay: Optional[float] = None
    ext: Optional[int] = None
    new_ibr: Optional[float] = None
    term_month: Optional[int] = None
    term_type: str = "f"
    scope: Optional[float] = None
    term_pay: Optional[float] = None


class Bucket(BaseModel):
    bucket: str
    gross: float
    rate_pct: float


class EclIn(BaseModel):
    buckets: list[Bucket]
    fli_pct: float = 0
    opening_provision: float = 0


class DepositIn(BaseModel):
    amount: float
    years: int
    market_rate_pct: float


class HoldingIn(BaseModel):
    entity: str = "default"
    symbol: str
    qty: float
    avg_cost: float
    category: str = "FVTPL"


def _lease_dict(row):
    d = dict(row)
    d["start"] = date.fromisoformat(d["start"])
    return d


def _serialise(results):
    for L in results:
        L.pop("input", None)   # engine keeps the inputs for the roll-forward; the API does not echo them
        for r in L["rows"]: r["d"] = r["d"].isoformat()
    return results


@app.get("/health")
def health():
    return {"status": "ok"}


# ---- leases
@app.post("/leases")
def add_lease(L: LeaseIn, u: str = Depends(preparer)):
    v = L.model_dump(); v["start"] = v["start"].isoformat()
    with db.conn() as c:
        cur = c.execute(f"INSERT INTO leases({','.join(v)}) VALUES({','.join('?' * len(v))})", list(v.values()))
        lid = cur.lastrowid
    db.audit(u, "add_lease", {"id": lid, **v})
    return {"id": lid}


@app.get("/leases")
def list_leases(entity: Optional[str] = None, u: str = Depends(user)):
    with db.conn() as c:
        q, a = ("SELECT * FROM leases WHERE entity=?", [entity]) if entity else ("SELECT * FROM leases", [])
        return [dict(r) for r in c.execute(q, a)]


@app.delete("/leases/{lid}")
def delete_lease(lid: int, u: str = Depends(admin)):
    with db.conn() as c:
        c.execute("DELETE FROM leases WHERE id=?", (lid,))
    db.audit(u, "delete_lease", {"id": lid})
    return {"deleted": lid}


@app.get("/leases/{lid}/schedule")
def lease_schedule(lid: int, u: str = Depends(user)):
    with db.conn() as c:
        row = c.execute("SELECT * FROM leases WHERE id=?", (lid,)).fetchone()
    if not row: raise HTTPException(404, "Lease not found")
    return _serialise([engine.lease_engine(_lease_dict(row))])[0]


@app.get("/leases/rollforward/{year_end}")
def lease_rollforward(year_end: date, entity: Optional[str] = None, u: str = Depends(user)):
    with db.conn() as c:
        q, a = ("SELECT * FROM leases WHERE entity=?", [entity]) if entity else ("SELECT * FROM leases", [])
        results = [engine.lease_engine(_lease_dict(r)) for r in c.execute(q, a)]
    out = engine.roll_forward(results, year_end)
    db.audit(u, "lease_rollforward", {"year_end": year_end, "entity": entity, "leases": len(out)})
    return {"year_end": year_end, "rows": out}


@app.post("/leases/calculate")
def lease_calculate(L: LeaseIn, u: str = Depends(user)):
    """Calculate without saving."""
    return _serialise([engine.lease_engine(L.model_dump())])[0]


# ---- ECL and deposits
@app.post("/ecl/calculate")
def ecl_calc(b: EclIn, u: str = Depends(user)):
    res = engine.ecl([x.model_dump() for x in b.buckets], b.fli_pct, b.opening_provision)
    db.audit(u, "ecl", {"closing": res["closing_provision"], "fli": b.fli_pct})
    return res


@app.post("/deposit/calculate")
def deposit_calc(d: DepositIn, u: str = Depends(user)):
    res = engine.deposit(d.amount, d.years, d.market_rate_pct)
    db.audit(u, "deposit", d.model_dump())
    return res


# ---- shares
@app.post("/holdings")
def add_holding(h: HoldingIn, u: str = Depends(preparer)):
    with db.conn() as c:
        cur = c.execute("INSERT INTO holdings(entity,symbol,qty,avg_cost,category) VALUES(?,?,?,?,?)",
                        (h.entity, h.symbol.upper(), h.qty, h.avg_cost, h.category.upper()))
    db.audit(u, "add_holding", h.model_dump())
    return {"id": cur.lastrowid}


@app.get("/holdings")
def list_holdings(entity: Optional[str] = None, u: str = Depends(user)):
    with db.conn() as c:
        q, a = ("SELECT * FROM holdings WHERE entity=?", [entity]) if entity else ("SELECT * FROM holdings", [])
        return [dict(r) for r in c.execute(q, a)]


@app.post("/prices/bhav")
async def upload_bhav(price_date: date, file: UploadFile, u: str = Depends(preparer)):
    """Upload an NSE bhav copy CSV (SYMBOL/CLOSE or TckrSymb/ClsPric columns)."""
    rows = list(csv.reader(io.StringIO((await file.read()).decode("utf-8-sig"))))
    H = [h.strip().upper() for h in rows[0]]
    pick = lambda names: next((i for i, h in enumerate(H) if h in names), -1)
    si, ci, sr = pick({"SYMBOL", "TCKRSYMB"}), pick({"CLOSE", "CLSPRIC", "CLOSE_PRICE"}), pick({"SERIES", "SCTYSRS"})
    if si < 0 or ci < 0: raise HTTPException(400, "Symbol or close column not found in header")
    n = 0
    with db.conn() as c:
        for r in rows[1:]:
            if sr >= 0 and r[sr].strip() != "EQ": continue
            try: p = float(r[ci])
            except ValueError: continue
            c.execute("INSERT OR REPLACE INTO prices VALUES(?,?,?)", (price_date.isoformat(), r[si].strip().upper(), p))
            n += 1
    db.audit(u, "upload_bhav", {"date": price_date, "rows": n})
    return {"loaded": n}


@app.get("/valuation/{val_date}")
def valuation(val_date: date, entity: Optional[str] = None, u: str = Depends(user)):
    """Values holdings at val_date; uses the last available price on or before that date."""
    with db.conn() as c:
        q, a = ("SELECT * FROM holdings WHERE entity=?", [entity]) if entity else ("SELECT * FROM holdings", [])
        holdings = [dict(r) for r in c.execute(q, a)]
        prices = {}
        for h in holdings:
            r = c.execute("SELECT close FROM prices WHERE symbol=? AND price_date<=? ORDER BY price_date DESC LIMIT 1",
                          (h["symbol"], val_date.isoformat())).fetchone()
            if r: prices[h["symbol"]] = r["close"]
    res = engine.value_portfolio(holdings, prices)
    db.audit(u, "valuation", {"date": val_date, "total_mv": res["total_market_value"]})
    return res


@app.get("/audit")
def audit_log(limit: int = 100, u: str = Depends(admin)):
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]


# ---- built-in web page (same address as the API, so no CORS set-up is needed)
_STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/app/")


if os.path.isdir(_STATIC):
    app.mount("/app", StaticFiles(directory=_STATIC, html=True), name="app")
