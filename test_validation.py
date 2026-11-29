import os, sys, shutil, subprocess, io
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from datetime import date
import pytest
from streamlit.testing.v1 import AppTest
import engine, validation as v, journals

APP = os.path.join(os.path.dirname(__file__), "..", "streamlit_app.py")
sev = lambda issues, s: [i for i in issues if i["severity"] == s]


def test_lease_rules():
    ok = dict(name="A", start=date(2026, 4, 1), term=36, pay=100000, ibr=9, timing="a")
    assert not v.validate_leases([ok], date(2027, 3, 31))
    bad = [dict(ok, mod_month=40), dict(ok, name="B", term_month=5, term_type="p"), dict(ok, name="C", ibr=None), dict(ok, name="D", start=None),
           dict(ok, name="E", exempt="short_term"), dict(ok, name="A")]
    msgs = " | ".join(i["where"] + ": " + i["message"] for i in sev(v.validate_leases(bad), "error"))
    for needle in ("Modification month 40", "Partial termination needs", "C: Borrowing rate", "D: Commencement", "E: Marked short-term", "Duplicate lease name"):
        assert needle in msgs, needle


def test_ecl_and_deposit_and_holding_rules():
    e = v.validate_ecl([dict(bucket="a", gross=-5, rate_pct=2), dict(bucket="b", gross=10, rate_pct=150), dict(bucket="c", gross=10, rate_pct=1)], 10, -1)
    assert len(sev(e, "error")) == 3 and any("lower than the previous" in i["message"] for i in e)
    assert sev(v.validate_deposit(0, 5, 9), "error") and not v.validate_deposit(1000, 5, 9)
    h = v.validate_holdings([dict(symbol="X", qty=0, avg_cost=10, category="FVTPL"), dict(symbol="Y", qty=1, avg_cost=1, category="FVTPL")],
                            {"Y": 5.0}, {"Y": date(2027, 3, 10)}, date(2027, 3, 31))
    assert any("Quantity" in i["message"] for i in h) and any("No price" in i["message"] for i in h) and any("days before" in i["message"] for i in h)
    t = v.validate_txns([dict(symbol="A", date=date(2027, 5, 1), side="BUY", qty=1, price=1), dict(symbol="A", date=date(2026, 5, 1), side="HOLD", qty=1, price=1)], date(2027, 3, 31))
    assert len(t) == 2


def test_reconcile_and_stamp():
    assert v.reconcile("x", 100.0, None)["status"] == "Not provided"
    assert v.reconcile("x", 100.0, "100.4")["status"] == "Agrees" and v.reconcile("x", 100.0, 90)["status"] == "DIFFERENCE"
    assert v.reconciliation_issues([v.reconcile("x", 100.0, 90)])[0]["severity"] == "error"
    err = [dict(severity="error", where="a", message="m")]
    assert "Reviewed and approved by R" in v.approval_stamp("P", "R", True, [])
    assert "DRAFT" in v.approval_stamp("P", "R", True, err) and "DRAFT" in v.approval_stamp("P", "", True, []) and "DRAFT" in v.approval_stamp("P", "R", False, [])


def test_lease_maturity_and_disclosure_in_docx():
    ye = date(2027, 3, 31)
    res = [engine.lease_engine(dict(name="A", start=date(2026, 4, 1), term=84, pay=1000, esc=0, ibr=9, timing="r"))]
    m = engine.lease_maturity(res, ye)
    assert m["within_1_year"] == 12000 and m["1_to_5_years"] == 48000 and m["over_5_years"] == 12000 and m["total_undiscounted"] == 84000 - 12000
    rf = engine.roll_forward(res, ye)
    data = journals.to_docx("t", [("h", [])], "p", None, None, journals.lease_disclosure(rf, m))
    from docx import Document
    text = "\n".join(c.text for t in Document(io.BytesIO(data)).tables for r in t.rows for c in r.cells)
    assert "maturity" in "".join(p.text for p in Document(io.BytesIO(data)).paragraphs) and "Total undiscounted lease payments" in text


def test_app_ledger_mismatch_blocks_approval():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.sidebar.text_input[0].set_value("Ankur"); at.sidebar.text_input[1].set_value("CA Sharma"); at.sidebar.checkbox[0].set_value(True)
    at.run()
    assert any("approved by CA Sharma" in c.value for c in at.caption)
    at.text_input(key="lg_ll").set_value("1"); at.run()                       # ledger far from computed
    assert not at.exception and any("DRAFT, not approved" in c.value for c in at.caption) and any("Does not agree" in e.value for e in at.error)


@pytest.mark.skipif(not shutil.which("node"), reason="Node not installed")
def test_apps_script_logic():
    r = subprocess.run(["node", os.path.join(os.path.dirname(__file__), "..", "apps_script", "test_logic.js")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
