"""Deterministic input checks, ledger reconciliation and the review stamp.
No LLM is involved: every check is a plain rule, so the same data always gives the same findings.
An issue is {"severity": "error" | "warning", "where": str, "message": str}. Errors should be fixed before the numbers are used."""
from datetime import date, datetime


def _i(sev, where, msg):
    return {"severity": sev, "where": where, "message": msg}


def _blank(v):
    return v is None or v == "" or (isinstance(v, float) and v != v)


def _num(v):
    try:
        return None if _blank(v) else float(v)
    except (TypeError, ValueError):
        return None


def _day(v):
    if isinstance(v, datetime): return v.date()
    if isinstance(v, date): return v
    try: return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError): return None


# ------------------------------------------------------------------ leases
def validate_leases(rows, ye=None):
    out, seen = [], set()
    for n, r in enumerate(rows, 1):
        nm = str(r.get("name") or "").strip()
        w = nm or f"Lease row {n}"
        if not nm: out.append(_i("error", w, "Lease name is missing."))
        elif nm.lower() in seen: out.append(_i("error", w, "Duplicate lease name. Names must be unique."))
        seen.add(nm.lower())
        start, term, pay, ibr, esc = _day(r.get("start")), _num(r.get("term")), _num(r.get("pay")), _num(r.get("ibr")), _num(r.get("esc"))
        exempt = r.get("exempt") in ("short_term", "low_value")
        if start is None: out.append(_i("error", w, "Commencement date is missing or not a valid date."))
        elif ye and start > ye: out.append(_i("warning", w, f"Lease starts {start:%d-%b-%Y}, after the reporting date, so it does not appear in this year's roll-forward."))
        if term is None or term <= 0 or term != int(term): out.append(_i("error", w, "Term must be a whole number of months greater than zero."))
        if pay is None or pay < 0: out.append(_i("error", w, "Monthly payment is missing or negative."))
        elif pay == 0: out.append(_i("warning", w, "Monthly payment is zero."))
        if esc is not None and not 0 <= esc <= 30: out.append(_i("warning", w, f"Annual escalation of {esc}% looks unusual."))
        if exempt:
            if r.get("exempt") == "short_term" and term and term > 12:
                out.append(_i("error", w, f"Marked short-term but the term is {int(term)} months. The short-term exemption needs 12 months or less."))
            continue
        if ibr is None: out.append(_i("error", w, "Borrowing rate (IBR) is missing."))
        elif ibr <= 0: out.append(_i("error", w, "Borrowing rate must be greater than zero."))
        elif ibr > 25 or ibr < 3: out.append(_i("warning", w, f"Borrowing rate of {ibr}% is outside the usual 3% to 25% range. Check it."))
        if (r.get("timing") or "r") not in ("a", "r"): out.append(_i("error", w, "Payment timing must be a (start of month) or r (end of month)."))
        mm, tm = _num(r.get("mod_month")), _num(r.get("term_month"))
        if mm is not None:
            if term and not 0 < mm < term: out.append(_i("error", w, f"Modification month {int(mm)} must fall inside the term (1 to {int(term) - 1}). The engine would ignore it."))
            if all(_blank(r.get(k)) for k in ("new_pay", "ext", "new_ibr")): out.append(_i("warning", w, "Modification month is set but no new payment, extension or rate is given."))
        elif any(not _blank(r.get(k)) for k in ("new_pay", "ext", "new_ibr")):
            out.append(_i("warning", w, "A modification value is entered but the modification month is blank, so it is ignored."))
        if tm is not None:
            if term and not 0 < tm < term: out.append(_i("error", w, f"Termination month {int(tm)} must fall inside the term (1 to {int(term) - 1})."))
            tt = r.get("term_type") or "f"
            if tt not in ("f", "p"): out.append(_i("error", w, "Termination type must be f (full) or p (partial)."))
            sc = _num(r.get("scope"))
            if tt == "p" and (sc is None or not 0 < sc < 100): out.append(_i("error", w, "Partial termination needs a scope reduction between 0 and 100 percent."))
            if mm is not None and tm == mm: out.append(_i("warning", w, "Modification and termination fall in the same month. They are applied together; check the order is what you intend."))
        elif not _blank(r.get("term_pay")) and _num(r.get("term_pay")): out.append(_i("warning", w, "A termination payment is entered but the termination month is blank, so it is ignored."))
        tp = _num(r.get("term_pay"))
        if tp is not None and tp < 0: out.append(_i("error", w, "Termination payment is negative."))
    return out


def validate_lease_results(results, rf_rows):
    out = []
    for L in results:
        if L["rows"] and (abs(L["rows"][-1]["cl"]) > 0.01 or abs(L["rows"][-1]["rcv"]) > 0.01):
            out.append(_i("error", L["name"], "Schedule does not end at zero liability and zero ROU asset. Review the modification and termination inputs."))
    for r in rf_rows:
        if abs(r["check"]) > 0.01: out.append(_i("error", r["lease"], f"Roll-forward does not balance (difference {r['check']:,.2f})."))
    return out


# --------------------------------------------------------------------- ECL
def validate_ecl(buckets, fli_pct=0.0, opening=0.0):
    out, seen, prev = [], set(), None
    if not buckets: return [_i("error", "ECL", "No ageing buckets entered.")]
    for b in buckets:
        w, g, r = str(b.get("bucket") or "Unnamed bucket"), _num(b.get("gross")), _num(b.get("rate_pct"))
        if w.lower() in seen: out.append(_i("warning", w, "Duplicate bucket name."))
        seen.add(w.lower())
        if g is None: out.append(_i("error", w, "Gross receivable is missing."))
        elif g < 0: out.append(_i("error", w, f"Negative balance ({g:,.2f}). Credit balances should be reclassified, not netted into an ageing bucket."))
        if r is None: out.append(_i("error", w, "Loss rate is missing."))
        elif not 0 <= r <= 100: out.append(_i("error", w, f"Loss rate {r}% must be between 0 and 100."))
        else:
            if r * (1 + (fli_pct or 0) / 100) > 100: out.append(_i("error", w, "Loss rate after the forward-looking uplift exceeds 100%."))
            if prev is not None and r < prev: out.append(_i("warning", w, f"Loss rate {r}% is lower than the previous (less overdue) bucket. Ageing buckets normally have rising rates."))
            prev = r
    if sum(_num(b.get("gross")) or 0 for b in buckets) == 0: out.append(_i("warning", "ECL", "Total gross receivable is zero."))
    if (fli_pct or 0) <= -100: out.append(_i("error", "ECL", "Forward-looking uplift of -100% or lower removes all loss."))
    if (opening or 0) < 0: out.append(_i("error", "ECL", "Opening provision cannot be negative."))
    return out


# ----------------------------------------------------------------- deposits
def validate_deposit(amount, years, rate):
    out = []
    if not amount or amount <= 0: out.append(_i("error", "Deposit", "Deposit amount must be greater than zero."))
    if not years or years <= 0: out.append(_i("error", "Deposit", "Tenure must be at least one year."))
    if rate is None or rate < 0: out.append(_i("error", "Deposit", "Market rate cannot be negative."))
    elif rate == 0: out.append(_i("warning", "Deposit", "A market rate of 0% means no discounting, so there is no prepaid rent."))
    elif rate > 25: out.append(_i("warning", "Deposit", f"Market rate of {rate}% looks high. Check it."))
    return out


# -------------------------------------------------------------- investments
def validate_holdings(holdings, prices, price_dates=None, ye=None, stale_days=7):
    out, seen = [], set()
    for h in holdings:
        s = str(h.get("symbol") or "").strip().upper()
        if not s: out.append(_i("error", "Holdings", "A holding has no symbol.")); continue
        if s in seen: out.append(_i("warning", s, "Symbol appears more than once. Combine the rows."))
        seen.add(s)
        q, c = _num(h.get("qty")), _num(h.get("avg_cost"))
        if q is None or q <= 0: out.append(_i("error", s, "Quantity must be greater than zero."))
        if c is None or c <= 0: out.append(_i("error", s, "Average cost must be greater than zero."))
        if str(h.get("category") or "").upper() not in ("FVTPL", "FVOCI"): out.append(_i("error", s, "Category must be FVTPL or FVOCI."))
        o = _num(h.get("opening_fv"))
        if o is not None and o < 0: out.append(_i("error", s, "Opening fair value is negative."))
        p = prices.get(s)
        if p is None: out.append(_i("warning", s, "No price found in the bhav copies uploaded, so it is left out of the valuation."))
        else:
            if p <= 0: out.append(_i("error", s, f"Price {p} is not positive."))
            pd_ = (price_dates or {}).get(s)
            if pd_ and ye and (ye - pd_).days > stale_days: out.append(_i("warning", s, f"Last price is from {pd_:%d-%b-%Y}, {(ye - pd_).days} days before the valuation date. Check whether the share was suspended."))
    return out


def validate_txns(txns, ye=None):
    out = []
    for n, t in enumerate(txns, 1):
        w = f"{str(t.get('symbol') or '?').upper()} transaction {n}"
        if str(t.get("side") or "").strip().upper() not in ("BUY", "SELL"): out.append(_i("error", w, "Side must be BUY or SELL."))
        if (_num(t.get("qty")) or 0) <= 0: out.append(_i("error", w, "Quantity must be greater than zero."))
        if (_num(t.get("price")) or 0) <= 0: out.append(_i("error", w, "Price must be greater than zero."))
        d = _day(t.get("date"))
        if d is None: out.append(_i("error", w, "Date is missing or invalid."))
        elif ye and d > ye: out.append(_i("warning", w, f"Dated {d:%d-%b-%Y}, after the valuation date. It is left out of the cost."))
    return out


# ------------------------------------------------------------ reconciliation
def reconcile(label, computed, ledger, tolerance=1.0):
    """Compare a computed figure with the ledger balance. ledger None or blank means not provided."""
    if _blank(ledger):
        return {"item": label, "computed": computed, "ledger": None, "difference": None, "status": "Not provided"}
    d = computed - float(ledger)
    return {"item": label, "computed": computed, "ledger": float(ledger), "difference": d, "status": "Agrees" if abs(d) <= tolerance else "DIFFERENCE"}


def reconciliation_issues(recs):
    return [_i("error", r["item"], f"Does not agree to the ledger: computed {r['computed']:,.2f}, ledger {r['ledger']:,.2f}, difference {r['difference']:,.2f}.")
            for r in recs if r["status"] == "DIFFERENCE"]


# ------------------------------------------------------------------- sign-off
def approval_stamp(prepared_by, reviewer, approved, issues):
    """Text recorded on every Excel and Word output. Approval counts only when a reviewer is named and no errors are open."""
    errs = sum(1 for i in issues if i["severity"] == "error")
    who = prepared_by or "(preparer not entered)"
    if approved and reviewer and not errs: return f"{who} | Reviewed and approved by {reviewer}"
    return f"{who} | DRAFT, not approved" + (f" ({errs} open error{'s' if errs != 1 else ''})" if errs else "")
