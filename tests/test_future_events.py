"""Current / non-current split must use the lease terms known at the reporting date.
A modification or termination that only takes effect after the reporting date has not happened yet."""
from datetime import date

import engine

BASE = dict(name="Head office", start=date(2026, 4, 1), term=36, pay=100000.0, esc=5.0, ibr=9.0, timing="a")
MOD = dict(mod_month=18, new_pay=110000.0, ext=12, new_ibr=9.5)          # takes effect Oct 2027
TERM = dict(term_month=20, term_type="f", scope=None, term_pay=0.0)      # takes effect Nov 2027


def rf(lease, ye):
    return engine.roll_forward([engine.lease_engine(lease)], ye)[0]


def test_future_modification_does_not_distort_current_portion():
    ye = date(2027, 3, 31)                      # modification is 6 months after this date
    with_mod, without = rf({**BASE, **MOD}, ye), rf(BASE, ye)
    assert without["current"] > 0
    for k in ("closing", "current", "non_current", "interest", "payments", "rou_closing"):
        assert abs(with_mod[k] - without[k]) < 1e-6, k
    assert abs(with_mod["current"] + with_mod["non_current"] - with_mod["closing"]) < 1e-6
    assert abs(with_mod["check"]) < 1e-6


def test_future_termination_does_not_distort_current_portion():
    ye = date(2027, 3, 31)
    with_t, without = rf({**BASE, **TERM}, ye), rf(BASE, ye)
    for k in ("closing", "current", "non_current"):
        assert abs(with_t[k] - without[k]) < 1e-6, k
    assert with_t["termination"] == 0 and with_t["termination_gain_loss"] == 0


def test_event_inside_the_year_is_still_recognised():
    ye = date(2028, 3, 31)                      # modification (Oct 2027) is now inside the year
    with_mod, without = rf({**BASE, **MOD}, ye), rf(BASE, ye)
    assert abs(with_mod["modification"]) > 1000
    assert abs(with_mod["closing"] - without["closing"]) > 1000
    assert abs(with_mod["check"]) < 1e-6
    assert abs(with_mod["current"] + with_mod["non_current"] - with_mod["closing"]) < 1e-6


def test_current_is_never_negative_or_above_closing_for_any_year_end():
    for lease in (BASE, {**BASE, **MOD}, {**BASE, **TERM}, {**BASE, **MOD, **TERM}):
        res = engine.lease_engine(lease)
        for y in (2026, 2027, 2028, 2029):
            out = engine.roll_forward([res], date(y, 3, 31))
            for r in out:
                assert -1e-6 <= r["current"] <= r["closing"] + 1e-6, (lease.get("mod_month"), lease.get("term_month"), y, r["current"], r["closing"])
                assert abs(r["check"]) < 1e-6


def test_results_without_inputs_still_work():
    res = engine.lease_engine({**BASE, **MOD}); res.pop("input")
    assert engine.roll_forward([res], date(2027, 3, 31))      # old results (no stored inputs) fall back to the plain schedule
