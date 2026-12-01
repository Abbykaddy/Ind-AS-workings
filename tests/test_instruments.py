"""Financial instruments: amortised cost at EIR, CCPS split, loans given below market rate.
The checks do not repeat the engine's own method. They use a separate rate solver, closed-form present values,
and cross-checks against the existing deposit working and the Excel formulas."""
import os, sys, shutil, subprocess, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ.setdefault("INDAS_DB", os.path.join(tempfile.mkdtemp(), "t.db"))
from datetime import date
import pytest
from fastapi.testclient import TestClient
import engine, workbook

S = date(2026, 4, 1)


def secant_irr(flows, guess=0.05):
    """Independent IRR: secant method on the cash-flow vector flows[0] (negative), flows[1..n]."""
    f = lambda r: sum(c / (1 + r) ** k for k, c in enumerate(flows))
    a, b = guess, guess + 0.01
    for _ in range(200):
        fa, fb = f(a), f(b)
        if abs(fb - fa) < 1e-18: break
        a, b = b, b - fb * (b - a) / (fb - fa)
        if abs(b - a) < 1e-14: break
    return b


def balanced(lines):
    return abs(sum(j["dr"] for j in lines) - sum(j["cr"] for j in lines)) < 0.005


# ---------------------------------------------------------------- borrowings, debentures, preference shares
def test_eir_with_processing_fee_matches_independent_irr():
    r = engine.borrowing_eir(1_000_000, 10, 36, S, fee=20_000)
    assert r["initial_carrying"] == 980_000
    irr = secant_irr([-980_000, 100_000, 100_000, 1_100_000])
    assert abs(r["period_rate"] - irr) < 1e-10 and abs(r["eir_nominal_pct"] - 10.8158) < 0.0001
    assert abs(r["total_interest"] - (3 * 100_000 + 1_000_000 - 980_000)) < 1e-6          # coupons plus the fee spread
    assert abs(r["rows"][-1]["closing"]) < 1e-6 and r["rows"][0]["opening"] == 980_000


def test_first_year_figures_by_hand():
    r = engine.borrowing_eir(1_000_000, 10, 36, S, fee=20_000)
    i1 = 980_000 * r["period_rate"]
    assert abs(r["rows"][0]["interest"] - i1) < 1e-6 and abs(r["rows"][0]["closing"] - (980_000 + i1 - 100_000)) < 1e-6
    assert abs(r["rows"][0]["amortisation"] - (i1 - 100_000)) < 1e-6                       # fee amortised in year 1 = about 5,689


def test_no_fee_par_borrowing_eir_equals_coupon():
    r = engine.borrowing_eir(1_000_000, 9, 24, S)
    assert abs(r["eir_nominal_pct"] - 9) < 1e-9 and all(abs(x["interest"] - x["cash_interest"]) < 1e-6 for x in r["rows"])


@pytest.mark.parametrize("repay", ["bullet", "equal_principal", "emi"])
@pytest.mark.parametrize("freq", [1, 3, 6, 12])
@pytest.mark.parametrize("start", [date(2026, 4, 1), date(2026, 7, 15), date(2026, 1, 31)])
def test_every_structure_closes_to_nil_and_ties(repay, freq, start):
    r = engine.borrowing_eir(5_000_000, 9.5, 60, start, freq, repay, fee=40_000, redemption_premium_pct=2, issue_price_pct=99, kind="debenture")
    assert abs(r["rows"][-1]["closing"]) < 1e-5
    assert abs(sum(x["principal"] for x in r["rows"]) - 5_000_000) < 1e-6
    assert abs(r["total_interest"] - (r["total_cash"] - r["initial_carrying"])) < 1e-5
    assert all(abs(f["check"]) < 1e-5 for f in r["fy"])                                    # PV method and accrual method agree
    assert abs(sum(f["interest"] for f in r["fy"]) - r["total_interest"]) < 1e-5
    assert abs(r["fy"][-1]["closing"]) < 1e-6
    assert all(abs(f["current"] + f["non_current"] - f["closing"]) < 1e-5 and f["current"] >= -1e-9 for f in r["fy"])
    assert balanced(r["journal"])


def test_emi_instalments_are_equal():
    r = engine.borrowing_eir(2_500_000, 11, 48, date(2026, 4, 10), 1, "emi")
    rc = 0.11 / 12
    emi = 2_500_000 * rc / (1 - (1 + rc) ** -48)
    assert all(abs(x["cash_total"] - emi) < 1e-4 for x in r["rows"])


def test_year_end_balance_is_accrued_not_stale():
    r = engine.borrowing_eir(1_000_000, 10, 36, S, fee=20_000)
    fy1 = r["fy"][0]                                      # year end 31 March 2027, one day before the first coupon
    assert abs(fy1["closing"] - 980_000 * (1 + r["period_rate"]) ** (364 / 365)) < 1e-6
    assert abs(fy1["current"] - 100_000 / (1 + r["period_rate"]) ** (1 / 365)) < 1e-6      # the coupon due next day is current
    assert abs(fy1["interest"] - (fy1["closing"] - 980_000)) < 1e-6


def test_discount_premium_and_redemption_premium():
    r = engine.borrowing_eir(1_000_000, 8, 36, S, issue_price_pct=98, redemption_premium_pct=5, fee_pct=1)
    assert abs(r["initial_carrying"] - (980_000 - 10_000)) < 1e-6 and abs(r["rows"][-1]["cash_total"] - (80_000 + 1_050_000)) < 1e-6
    assert r["eir_nominal_pct"] > 8
    irr = secant_irr([-970_000, 80_000, 80_000, 1_130_000])
    assert abs(r["period_rate"] - irr) < 1e-10


def test_preference_shares_are_labelled_as_liability_with_dividend_as_finance_cost():
    r = engine.borrowing_eir(10_000_000, 8, 60, S, kind="preference_shares", fee=100_000)
    assert "financial liability" in r["journal"][1]["account"] and any("dividend" in n.lower() for n in r["notes"])
    assert engine.borrowing_eir(1, 1, 12, S, kind="debenture")["journal"][1]["account"].startswith("Redeemable debentures")


@pytest.mark.parametrize("bad", [dict(principal=0), dict(principal=100, term_months=10, freq_months=3), dict(principal=100, freq_months=2),
                                 dict(principal=100, coupon_pct=-1), dict(principal=100, repayment="weekly")])
def test_borrowing_rejects_bad_inputs(bad):
    args = dict(principal=100, coupon_pct=5, term_months=12, start=S, freq_months=12, repayment="bullet"); args.update(bad)
    with pytest.raises(ValueError):
        engine.borrowing_eir(**args)


# ---------------------------------------------------------------------------------------- CCPS
def test_ccps_split_matches_closed_form():
    r = engine.ccps_split(100_000_000, 0.01, 36, 12, S)
    pv = sum(10_000 / 1.12 ** k for k in (1, 2, 3))
    assert abs(r["liability_component"] - pv) < 1e-6 and abs(r["equity_component"] - (100_000_000 - pv)) < 1e-6
    assert abs(r["eir_nominal_pct"] - 12) < 1e-9 and abs(r["rows"][-1]["closing"]) < 1e-6
    assert abs(r["rows"][-1]["opening"] * 1.12 - 10_000) < 1e-6                           # liability is exactly the last coupon before it


def test_ccps_costs_shared_pro_rata_and_conversion_entry():
    r = engine.ccps_split(100_000_000, 0.01, 36, 12, S, transaction_cost=500_000, shares=1_000_000, face_per_share=10)
    liab = sum(10_000 / 1.12 ** k for k in (1, 2, 3))
    assert abs(r["liability_component"] - (liab - 500_000 * liab / 100_000_000)) < 1e-6
    assert abs(r["liability_component"] + r["equity_component"] - (100_000_000 - 500_000)) < 1e-6
    assert r["eir_nominal_pct"] > 12 and abs(r["rows"][-1]["closing"]) < 1e-6
    assert abs(r["share_capital"] - 10_000_000) < 1e-9 and abs(r["share_capital"] + r["securities_premium"] - r["equity_component"]) < 1e-6
    assert balanced(r["journal"]) and balanced(r["conversion_journal"])
    assert abs(r["journal"][0]["dr"] - 99_500_000) < 1e-9


def test_ccps_with_no_equity_component_is_refused():
    with pytest.raises(ValueError, match="no equity component"):
        engine.ccps_split(100, 20, 120, 10, S)


def test_ccps_warns_when_share_capital_exceeds_equity():
    r = engine.ccps_split(100_000_000, 0.01, 36, 12, S, shares=20_000_000, face_per_share=10)
    assert r["warnings"] and r["securities_premium"] < 0


def test_ccps_quarterly_coupons():
    r = engine.ccps_split(50_000_000, 6, 36, 12, S, freq_months=3)
    rm = 0.03
    assert abs(r["liability_component"] - sum(50_000_000 * 0.015 / (1 + rm) ** k for k in range(1, 13))) < 1e-4
    assert all(abs(f["check"]) < 1e-5 for f in r["fy"])


# --------------------------------------------------------------------------- loans given below market
def test_interest_free_loan_equals_existing_deposit_working():
    l, d = engine.concessional_loan(1_000_000, 0, 10, 36, S), engine.deposit(1_000_000, 3, 10)
    assert abs(l["fair_value"] - d["fair_value"]) < 1e-6 and abs(l["difference"] - d["prepaid_rent"]) < 1e-6
    for a, b in zip(l["rows"], d["schedule"]):
        assert abs(a["interest"] - b["interest"]) < 1e-6                                   # same interest each year
    assert all(abs(a["closing"] - b["closing"]) < 1e-6 for a, b in zip(l["rows"][:2], d["schedule"][:2]))
    assert abs(l["rows"][-1]["closing"]) < 1e-6 and abs(d["schedule"][-1]["closing"] - 1_000_000) < 1e-6   # deposit table shows the balance before repayment


def test_loan_with_some_interest_present_value_by_hand():
    l = engine.concessional_loan(5_000_000, 4, 11, 36, S)
    fv = 200_000 / 1.11 + 200_000 / 1.11 ** 2 + 5_200_000 / 1.11 ** 3
    assert abs(l["fair_value"] - fv) < 1e-6 and abs(l["difference"] - (5_000_000 - fv)) < 1e-6
    assert abs(l["rows"][0]["interest"] - fv * 0.11) < 1e-6 and abs(l["rows"][0]["cash_interest"] - 200_000) < 1e-9
    assert abs(l["rows"][-1]["closing"]) < 1e-6


def test_borrower_type_decides_the_day_one_entry():
    sub = engine.concessional_loan(1_000_000, 0, 10, 36, S, borrower="subsidiary")
    emp = engine.concessional_loan(1_000_000, 0, 10, 36, S, borrower="employee")
    exp = engine.concessional_loan(1_000_000, 0, 10, 36, S, borrower="other_expense")
    pre = engine.concessional_loan(1_000_000, 0, 10, 36, S, borrower="other_prepaid")
    for r in (sub, emp, exp, pre):
        assert balanced(r["journal"]) and abs(r["journal"][0]["dr"] - r["fair_value"]) < 1e-9 and abs(r["journal"][-1]["cr"] - 1_000_000) < 1e-9
    assert "Investment in subsidiary" in sub["journal"][1]["account"] and "Prepaid employee" in emp["journal"][1]["account"]
    assert "profit and loss" in exp["journal"][1]["account"] and "benefit_amortisation" not in sub["rows"][0] and "benefit_amortisation" not in exp["rows"][0]
    for r in (emp, pre):
        assert abs(sum(x["benefit_amortisation"] for x in r["rows"]) - r["difference"]) < 1e-6 and abs(r["rows"][-1]["benefit_closing"]) < 1e-6
        assert abs(sum(f["benefit_amortisation"] for f in r["fy"]) - r["difference"]) < 1e-6 and abs(r["fy"][-1]["benefit_closing"]) < 1e-6


def test_loan_year_end_figures_tie():
    r = engine.concessional_loan(12_000_000, 3, 10, 60, date(2026, 8, 20), 3, "equal_principal", "employee")
    assert all(abs(f["check"]) < 1e-5 for f in r["fy"]) and abs(r["fy"][-1]["closing"]) < 1e-6
    assert abs(sum(f["interest"] for f in r["fy"]) - r["total_interest"]) < 1e-5


@pytest.mark.parametrize("contract,market", [(10, 10), (12, 10)])
def test_loan_not_below_market_is_refused(contract, market):
    with pytest.raises(ValueError, match="not below the market rate"):
        engine.concessional_loan(1_000_000, contract, market, 36, S)


def test_month_end_dates_do_not_drift():
    r = engine.borrowing_eir(100_000, 12, 6, date(2026, 8, 31), 1)
    assert [x["date"].day for x in r["rows"]] == [30, 31, 30, 31, 31, 28]                 # 31 Aug start: Sep, Oct, Nov, Dec, Jan, Feb


# ----------------------------------------------------------------------------------------- API and files
c = TestClient(__import__("main").app)


def test_api_endpoints_and_validation():
    b = c.post("/instruments/borrowing", json=dict(principal=1_000_000, coupon_pct=10, term_months=36, start="2026-04-01", fee=20_000))
    assert b.status_code == 200 and abs(b.json()["eir_nominal_pct"] - 10.8158) < 0.0001 and b.json()["rows"][0]["date"] == "2027-04-01"
    k = c.post("/instruments/ccps", json=dict(proceeds=100_000_000, coupon_pct=0.01, term_months=36, market_rate_pct=12, start="2026-04-01"))
    assert k.status_code == 200 and abs(k.json()["liability_component"] + k.json()["equity_component"] - 100_000_000) < 1e-6
    l = c.post("/instruments/loan-given", json=dict(amount=1_000_000, market_rate_pct=10, term_months=36, start="2026-04-01"))
    assert l.status_code == 200 and abs(l.json()["difference"] - 248_685.2) < 0.01
    assert c.post("/instruments/loan-given", json=dict(amount=1, contract_rate_pct=12, market_rate_pct=10, term_months=12, start="2026-04-01")).status_code == 422
    assert c.post("/instruments/borrowing", json=dict(principal=-1, coupon_pct=1, term_months=12, start="2026-04-01")).status_code == 422
    assert c.post("/instruments/borrowing", json=dict(principal=1, coupon_pct=1, term_months=10, freq_months=3, start="2026-04-01")).status_code == 422
    assert c.post("/instruments/borrowing", json=dict(principal=1, coupon_pct=1, term_months=12, start="2026-04-01", kind="loan")).status_code == 422
    actions = [a["action"] for a in c.get("/audit?limit=50").json()]
    assert {"borrowing_eir", "ccps_split", "loan_given"} <= set(actions)


def test_mcp_tools_return_dates_as_text():
    pytest.importorskip("mcp")
    import mcp_server
    out = mcp_server.below_market_loan_given(1_000_000, 0, 10, 36, "2026-04-01", borrower="employee")
    assert out["schedule"][0]["date"] == "2027-04-01" and abs(out["difference"] - 248_685.2) < 0.01 and out["journal_day1"][0]["account"] == "Loan at fair value"


SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")


@pytest.mark.skipif(not SOFFICE, reason="LibreOffice not installed")
@pytest.mark.parametrize("res", [engine.borrowing_eir(1_000_000, 10, 36, S, fee=20_000), engine.ccps_split(1e8, 0.01, 36, 12, S, transaction_cost=5e5),
                                 engine.concessional_loan(1e6, 2, 10, 36, S, borrower="employee"),
                                 engine.borrowing_eir(5e6, 9.5, 60, date(2026, 7, 15), 3, "equal_principal", fee_pct=1, redemption_premium_pct=2, kind="debenture")])
def test_excel_formulas_reproduce_the_engine(res):
    from openpyxl import load_workbook
    d = tempfile.mkdtemp(); p = os.path.join(d, "w.xlsx"); open(p, "wb").write(workbook.instrument_workbook(res, "Test", [("Amount", 1.0)], "CA"))
    out = os.path.join(d, "o"); os.mkdir(out)
    subprocess.run([SOFFICE, "--headless", "--convert-to", "xlsx", "--outdir", out, p], check=True, capture_output=True, timeout=180)
    wb = load_workbook(os.path.join(out, "w.xlsx"), data_only=True); ws = wb["Working"]
    rows = [r for r in ws.iter_rows(values_only=True) if isinstance(r[0], int)]
    assert len(rows) == len(res["rows"])
    for got, want in zip(rows, res["rows"]):
        assert abs(got[4] - want["interest"]) < 0.01 and abs(got[9] - want["closing"]) < 0.01          # interest and closing recomputed by Excel
    checks = [r[1] for r in ws.iter_rows(values_only=True) if r[0] and str(r[0]).startswith("Check")]
    assert checks and all(abs(v) < 0.01 for v in checks)
    fy = [r for r in wb["Financial years"].iter_rows(min_row=4, max_row=3 + len(res["fy"]), values_only=True)]
    assert all(abs(r[-1]) < 0.01 for r in fy)
    assert not [c.coordinate for s in wb for row in s.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("#")]


# ------------------------------------------------------------------ save and load of inputs (Streamlit)
import datetime as _dt
import io as _io
import zipfile as _zf

_WRAP = """
import streamlit as st
exec(open('streamlit_app.py', encoding='utf-8').read(), globals())
st.session_state['_zip'] = inputs_zip()
"""


def _app():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_string(_WRAP, default_timeout=120)


def _by_key(at, key):
    for kind in ("text_input", "number_input", "selectbox", "date_input", "checkbox", "radio"):
        for w in getattr(at, kind):
            if w.key == key:
                return w
    raise KeyError(key)


def test_inputs_round_trip():
    at = _app().run()
    assert not at.exception
    _by_key(at, "prepared_by").set_value("CA Test")
    _by_key(at, "b_amt").set_value(2500000.0)
    _by_key(at, "b_kind").set_value("Redeemable debentures")
    _by_key(at, "l_mr").set_value(11.5)
    _by_key(at, "l_bw").set_value("Employee: prepaid benefit, written off over the term")
    _by_key(at, "c_start").set_value(_dt.date(2026, 7, 15))
    _by_key(at, "ye_l").set_value(_dt.date(2027, 3, 31))
    at.run()
    assert not at.exception
    data = at.session_state["_zip"]
    names = _zf.ZipFile(_io.BytesIO(data)).namelist()
    assert "settings.csv" in names and "leases.csv" in names

    fresh = _app().run()
    fresh.sidebar.file_uploader[0].upload("saved.zip", data, "application/zip").run()
    assert not fresh.exception
    assert not fresh.sidebar.error, [e.value for e in fresh.sidebar.error]
    assert _by_key(fresh, "prepared_by").value == "CA Test"
    assert _by_key(fresh, "b_amt").value == 2500000.0
    assert _by_key(fresh, "b_kind").value == "Redeemable debentures"
    assert _by_key(fresh, "l_mr").value == 11.5
    assert _by_key(fresh, "l_bw").value.startswith("Employee")
    assert _by_key(fresh, "c_start").value == _dt.date(2026, 7, 15)


def test_load_rejects_bad_files():
    at = _app().run()
    at.sidebar.file_uploader[0].upload("junk.csv", b"foo,bar\n1,2\n", "text/csv").run()
    assert not at.exception
    assert any("not recognised" in e.value for e in at.sidebar.error)
    at2 = _app().run()
    at2.sidebar.file_uploader[0].upload("bad.zip", b"not a zip", "application/zip").run()
    assert not at2.exception
    assert any("not a valid ZIP" in e.value for e in at2.sidebar.error)


def test_load_single_csv_with_commas_and_day_first_dates():
    csv = ("﻿Name,Start,Term,Pay,Esc,IBR,Timing\n"
           "Office A,15/04/2026,36,\"1,20,000\",5,9.5,a\n").encode("utf-8")
    at = _app().run()
    at.sidebar.file_uploader[0].upload("leases.csv", csv, "text/csv").run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    assert not at.sidebar.error, [e.value for e in at.sidebar.error]
    assert any("leases (1 rows)" in s.value for s in at.sidebar.success)


def test_share_and_ecl_tables_round_trip():
    at = _app().run()
    _by_key(at, "hold_mode").set_value("Derive from purchase and sale transactions")
    at.run()
    assert not at.exception
    data = at.session_state["_zip"]
    names = _zf.ZipFile(_io.BytesIO(data)).namelist()
    assert {"ecl.csv", "transactions.csv", "classification.csv"} <= set(names), names
    fresh = _app().run()
    fresh.sidebar.file_uploader[0].upload("all.zip", data, "application/zip").run()
    assert not fresh.exception, [str(e.value)[:300] for e in fresh.exception]
    assert not fresh.sidebar.error, [e.value for e in fresh.sidebar.error]
    assert _by_key(fresh, "hold_mode").value == "Derive from purchase and sale transactions"
    ok = [s.value for s in fresh.sidebar.success][0]
    assert "transactions" in ok and "ecl" in ok and "leases" in ok
    # second save after load gives the same table contents
    again = _zf.ZipFile(_io.BytesIO(fresh.session_state["_zip"]))
    assert again.read("transactions.csv") == _zf.ZipFile(_io.BytesIO(data)).read("transactions.csv")
