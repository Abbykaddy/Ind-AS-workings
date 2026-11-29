import os, tempfile
os.environ["INDAS_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
from datetime import date
from fastapi.testclient import TestClient
import engine
from main import app

c = TestClient(app)
HEAD = dict(name="Head office", start=date(2026, 4, 1), term=36, pay=100000, esc=5, ibr=9, timing="a",
            mod_month=18, new_pay=110000, ext=12, new_ibr=9.5)


def test_lease_initial_liability_matches_web_app():
    assert abs(engine.lease_engine(HEAD)["init"] - 3336163.07) < 1


def test_lease_ends_at_zero_and_rollforward_checks():
    r = engine.lease_engine(HEAD)
    assert abs(r["rows"][-1]["cl"]) < 1e-6 and len(r["rows"]) == 48
    assert all(abs(x["check"]) < 1e-6 for x in engine.roll_forward([r], date(2027, 3, 31)))


def test_full_and_partial_termination():
    v = dict(name="V", start=date(2026, 7, 1), term=24, pay=40000, ibr=8.5, term_month=6, term_type="f", term_pay=15000)
    w = dict(name="W", start=date(2025, 10, 1), term=60, pay=250000, esc=3, ibr=10, term_month=12, term_type="p", scope=40, term_pay=50000)
    for L in (v, w):
        r = engine.lease_engine(L)
        assert abs(r["rows"][-1]["cl"]) < 1e-6 and abs(r["rows"][-1]["rcv"]) < 1e-6
        assert all(abs(x["check"]) < 1e-6 for x in engine.roll_forward([r], date(2027, 3, 31)))


def test_api_flow():
    body = {**HEAD, "start": "2026-04-01"}
    lid = c.post("/leases", json=body).json()["id"]
    assert len(c.get(f"/leases/{lid}/schedule").json()["rows"]) == 48
    rf = c.get("/leases/rollforward/2027-03-31").json()["rows"]
    assert rf and abs(rf[0]["check"]) < 1e-6
    d = c.post("/deposit/calculate", json=dict(amount=1000000, years=5, market_rate_pct=9)).json()
    assert abs(d["schedule"][-1]["closing"] - 1000000) < 1e-6
    e = c.post("/ecl/calculate", json=dict(buckets=[dict(bucket="Not due", gross=1000, rate_pct=1)], fli_pct=10)).json()
    assert abs(e["closing_provision"] - 11) < 1e-9
    assert len(c.get("/audit").json()) >= 3


def test_valuation_uses_last_available_price():
    c.post("/holdings", json=dict(symbol="tcs", qty=50, avg_cost=3300, category="FVOCI"))
    c.post("/prices/bhav?price_date=2027-03-30", files={"file": ("b.csv", "SYMBOL,SERIES,CLOSE\nTCS,EQ,3180.25\n")})
    v = c.get("/valuation/2027-03-31").json()
    assert abs(v["fvoci_gain_to_oci"] - (50 * 3180.25 - 50 * 3300)) < 1e-6
