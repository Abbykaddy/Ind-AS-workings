import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from datetime import date
import pytest
from streamlit.testing.v1 import AppTest
import engine


def test_weighted_average_cost_and_oversell():
    t = [dict(symbol="tcs", date="2026-04-01", side="BUY", qty=100, price=3000), dict(symbol="TCS", date="2026-06-01", side="BUY", qty=100, price=3400),
         dict(symbol="TCS", date="2026-09-01", side="SELL", qty=50, price=3600)]
    w = engine.weighted_avg_cost(t)["TCS"]
    assert (w["qty"], w["avg_cost"], w["realised_gain"]) == (150, 3200, 20000)
    with pytest.raises(ValueError):
        engine.weighted_avg_cost(t + [dict(symbol="TCS", date="2026-10-01", side="SELL", qty=500, price=1)])


def test_sales_are_processed_in_date_order_not_row_order():
    t = [dict(symbol="A", date="2026-09-01", side="SELL", qty=10, price=120), dict(symbol="A", date="2026-04-01", side="BUY", qty=10, price=100)]
    assert engine.weighted_avg_cost(t)["A"]["realised_gain"] == 200


def test_last_available_price_and_opening_fv():
    ye = date(2027, 3, 31)
    prices, dates = engine.merge_prices([(date(2027, 3, 30), {"TCS": 3100.0, "INFY": 1500.0}), (ye, {"TCS": 3200.0}), (date(2027, 4, 1), {"TCS": 9999.0})], ye)
    assert prices == {"TCS": 3200.0, "INFY": 1500.0} and dates["INFY"] == date(2027, 3, 30)
    v = engine.value_portfolio([dict(symbol="TCS", qty=10, avg_cost=3000, category="FVOCI", opening_fv=30500.0),
                                dict(symbol="INFY", qty=10, avg_cost=1400, category="FVTPL")], prices, dates)
    assert v["fvoci_gain_to_oci"] == 2000 and v["fvoci_movement_oci"] == 1500          # cumulative vs this year
    assert v["fvtpl_gain_to_pl"] == v["fvtpl_movement_pl"] == 1000                      # no opening FV: from cost


def test_exemptions():
    assert engine.lease_exemption_check(12) == "short_term" and engine.lease_exemption_check(12, purchase_option=True) is None
    assert engine.lease_exemption_check(36, 40000, 50000) == "low_value" and engine.lease_exemption_check(36, 60000, 50000) is None
    r = engine.exempt_lease_expense(dict(name="x", start=date(2026, 4, 1), term=24, pay=1000, esc=10))
    assert abs(sum(x["expense"] for x in r["rows"]) - sum(x["payment"] for x in r["rows"])) < 1e-6 and abs(r["rows"][-1]["accrual"]) < 1e-6
    y = engine.exempt_year_expense(r, date(2027, 3, 31)); assert abs(y["expense"] - 12 * r["monthly_expense"]) < 1e-6


def test_streamlit_transaction_mode_runs():
    at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "streamlit_app.py"), default_timeout=60).run()
    next(r for r in at.radio if r.label == "Holdings").set_value("Derive from purchase and sale transactions").run()
    assert not at.exception, at.exception
