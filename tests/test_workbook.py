"""Recalculates the generated workbooks in LibreOffice and checks the formulas reproduce the engine's numbers."""
import os, sys, shutil, subprocess, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from datetime import date
import pytest
from openpyxl import load_workbook
import engine, workbook, journals

SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")
pytestmark = pytest.mark.skipif(not SOFFICE, reason="LibreOffice not installed; formula recalculation test skipped")

HEAD = dict(name="Head office", start=date(2026, 4, 1), term=36, pay=100000, esc=5, ibr=9, timing="a", mod_month=18, new_pay=110000, ext=12, new_ibr=9.5)
WARE = dict(name="Warehouse", start=date(2025, 10, 1), term=60, pay=250000, esc=3, ibr=10, timing="r", term_month=12, term_type="p", scope=40, term_pay=50000)
VEH = dict(name="Vehicles", start=date(2026, 7, 1), term=24, pay=40000, ibr=8.5, timing="r", term_month=6, term_type="f", term_pay=15000)
PLAIN = dict(name="Plain", start=date(2026, 4, 1), term=36, pay=100000, esc=5, ibr=9, timing="a")
SHORT = dict(name="Short", start=date(2026, 6, 1), term=9, pay=20000, esc=0)


def recalc(data, name):
    d = tempfile.mkdtemp()
    p = os.path.join(d, name + ".xlsx"); open(p, "wb").write(data)
    out = os.path.join(d, "out"); os.mkdir(out)
    subprocess.run([SOFFICE, "--headless", "--convert-to", "xlsx", "--outdir", out, p], check=True, capture_output=True, timeout=180)
    return load_workbook(os.path.join(out, name + ".xlsx"), data_only=True)


def test_lease_workbook_formulas_match_engine():
    ye, leases = date(2027, 3, 31), [PLAIN, HEAD, WARE, VEH]
    res = [engine.lease_engine(x) for x in leases]
    ex = engine.exempt_lease_expense(SHORT)
    wb = recalc(workbook.lease_workbook(leases, res, ye, [(SHORT, ex)]), "leases")
    rf, ref = wb["Roll-forward"], engine.roll_forward(res, ye)
    keys = ["opening", "additions", "modification", "termination", "interest", "payments", "closing", "current", "non_current",
            "rou_depreciation", "rou_closing", "termination_gain_loss", "check"]
    for i, e in enumerate(ref):
        got = [rf.cell(7 + i, c).value for c in range(2, 15)]
        for k, g in zip(keys, got):
            assert abs((g or 0) - e[k]) < 0.01, (e["lease"], k, g, e[k])
    for i, x in enumerate(res):                       # each sheet ends at zero
        ws = wb.worksheets[1 + i]
        last = 14 + len(x["rows"])
        assert abs(ws[f"H{last}"].value) < 0.01 and abs(ws[f"K{last}"].value) < 0.01
    exp = engine.exempt_year_expense(ex, ye)
    row = next(r for r in range(8, 30) if rf.cell(r, 1).value == "Short")
    assert abs(rf.cell(row, 2).value - exp["expense"]) < 0.01


def test_ecl_deposit_and_share_workbooks():
    b = [dict(bucket="Not due", gross=5000000, rate_pct=0.3), dict(bucket="Over 180", gross=300000, rate_pct=60)]
    e = engine.ecl(b, 10, 150000)
    ws = recalc(workbook.ecl_workbook(b, 10, 150000), "ecl")["ECL"]
    assert abs(ws["B11"].value - e["closing_provision"]) < 0.01 and abs(ws["B13"].value - e["pl_charge"]) < 0.01
    d, dp = recalc(workbook.deposit_workbook(1000000, 5, 9), "dep")["Deposit"], engine.deposit(1000000, 5, 9)
    assert abs(d["B6"].value - dp["fair_value"]) < 0.01 and abs(d["B17"].value) < 0.01 and abs(d["B18"].value) < 0.01
    txns = [dict(symbol="TCS", date="2026-04-01", side="BUY", qty=100, price=3000), dict(symbol="TCS", date="2026-06-01", side="BUY", qty=100, price=3400),
            dict(symbol="TCS", date="2026-09-01", side="SELL", qty=50, price=3600), dict(symbol="INFY", date="2026-05-01", side="BUY", qty=10, price=1400)]
    w = engine.weighted_avg_cost(txns)
    hold = [dict(symbol=s, qty=v["qty"], avg_cost=v["avg_cost"], category=c, opening_fv=o)
            for (s, v), c, o in zip(sorted(w.items()), ["FVTPL", "FVOCI"], [None, 450000])]
    px = {"TCS": 3180.25, "INFY": 1520.1}
    v = engine.value_portfolio(hold, px)
    wb = recalc(workbook.shares_workbook(hold, px, txns=txns), "sh")
    s = wb["Valuation"]
    assert abs(s["H6"].value - v["total_market_value"]) < 0.01
    assert abs(s["B8"].value - v["fvtpl_movement_pl"]) < 0.01 and abs(s["B9"].value - v["fvoci_movement_oci"]) < 0.01
    t = wb["Weighted avg cost"]                       # rows sorted by symbol: INFY, TCS, TCS, TCS
    assert abs(t["H7"].value - w["TCS"]["avg_cost"]) < 0.01 and abs(t["I7"].value - w["TCS"]["realised_gain"]) < 0.01


def test_journals_balance_and_docx():
    ye = date(2027, 3, 31)
    res = [engine.lease_engine(x) for x in (HEAD, WARE, VEH)]
    ents = [e for r in engine.roll_forward(res, ye) for e in journals.lease_journals(r)]
    ents += journals.ecl_journals(engine.ecl([dict(bucket="a", gross=1000, rate_pct=5)], 0, 10))
    ents += journals.deposit_journals(1000000, engine.deposit(1000000, 5, 9))
    ents += journals.investment_journals(dict(fvtpl_movement_pl=-1200.0, fvoci_movement_oci=3400.0))
    assert ents and all(abs(sum(l[1] for l in e["lines"]) - sum(l[2] for l in e["lines"])) < 0.02 for e in ents)
    assert journals.to_docx("t", [("h", ents)], "me", {"a": 1})[:2] == b"PK"
