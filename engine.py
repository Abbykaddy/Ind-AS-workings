"""Pure calculation engine for Ind AS workings. No database or web code here."""
import calendar
from datetime import date


def md(d, k):
    """First day of the month k months after d."""
    i = d.year * 12 + d.month - 1 + k
    return date(i // 12, i % 12 + 1, 1)


# ---------------------------------------------------------------- Ind AS 116
def lease_engine(L):
    """L keys: name, start (date), term, pay, esc, ibr, timing ('a'/'r'),
    mod_month, new_pay, ext, new_ibr, term_month, term_type ('f'/'p'), scope, term_pay"""
    n, adv, e = int(L["term"]), (L.get("timing") or "r") == "a", (L.get("esc") or 0) / 100
    d0 = L["start"]

    def mk(N, p0, rate):
        r = (1 + rate / 100) ** (1 / 12) - 1
        pay = lambda k: p0 * (1 + e) ** ((k - 1) // 12)
        pv = sum(pay(k) / (1 + r) ** (k - 1 if adv else k) for k in range(1, N + 1))
        return {"r": r, "pay": pay, "pv": pv, "N": N}

    st = {"sg": mk(n, L["pay"], L["ibr"]), "kc": 0, "pend": 0.0, "scl": 1.0}
    st["op"] = st["rcv"] = st["sg"]["pv"]
    st["dep"] = st["rcv"] / n
    init, rows, mod, stop = st["op"], [], 0.0, False

    def run(K):
        for _ in range(K):
            st["kc"] += 1
            sg, op = st["sg"], st["op"]
            p = sg["pay"](st["kc"])
            i = (op - p) * sg["r"] if adv else op * sg["r"]
            cl = op - p + i
            st["rcv"] -= st["dep"]
            rows.append(dict(d=md(d0, len(rows)), op=op, i=i, p=p, cl=cl, dep=st["dep"],
                             rcv=st["rcv"], adj=st["pend"], tm=0.0, rt=0.0, gl=0.0, tp=0.0, r=sg["r"]))
            st["pend"], st["op"] = 0.0, cl

    ev = []
    tmo, mm = int(L.get("term_month") or 0), int(L.get("mod_month") or 0)
    if 0 < tmo < n: ev.append((tmo, "t"))
    if 0 < mm < n: ev.append((mm, "m"))
    ev.sort(key=lambda x: x[0])
    for m, t in ev:
        if stop: break
        rem = st["sg"]["N"] - st["kc"]
        if m < len(rows) or m >= len(rows) + rem: continue
        if m > len(rows): run(m - len(rows))
        if t == "m":
            N2 = st["sg"]["N"] - st["kc"] + max(int(L.get("ext") or 0), 0)
            B = mk(N2, L.get("new_pay") or L["pay"] * st["scl"], L.get("new_ibr") or L["ibr"])
            dd = B["pv"] - st["op"]
            mod += dd; st["pend"] = dd; st["op"] = B["pv"]
            st["rcv"] = max(st["rcv"] + dd, 0); st["dep"] = st["rcv"] / N2
            st["sg"], st["kc"] = B, 0
        else:
            R = rows[-1]
            q = min(max(L.get("scope") or 0, 0), 100) / 100 if L.get("term_type") == "p" else 1.0
            Lq, U = R["cl"] * q, R["rcv"] * q
            R.update(tm=Lq, rt=U, tp=L.get("term_pay") or 0, gl=Lq - U - (L.get("term_pay") or 0))
            R["cl"] -= Lq; R["rcv"] -= U
            st["op"], st["rcv"] = R["cl"], R["rcv"]
            if q >= 1: stop = True
            else:
                st["scl"] *= 1 - q
                old = st["sg"]
                st["sg"] = {"r": old["r"], "pay": (lambda k, o=old, q=q: o["pay"](k) * (1 - q)), "N": old["N"]}
                st["dep"] = st["rcv"] / (old["N"] - st["kc"])
    if not stop: run(st["sg"]["N"] - st["kc"])
    return {"name": L["name"], "rows": rows, "init": init, "mod": mod, "input": dict(L)}


def _close_at(rows, d):
    c = 0.0
    for r in rows:
        if r["d"] <= d: c = r["cl"]
        else: break
    return c


def _rows_known_at(res, ye):
    """Schedule as it stood at date ye: events (modification, termination) that take effect after ye are left out."""
    inp = res.get("input")
    if not inp: return res["rows"]
    n, d0 = int(inp["term"]), inp["start"]
    mm, tmo = int(inp.get("mod_month") or 0), int(inp.get("term_month") or 0)
    L2, changed = dict(inp), False
    if 0 < mm < n and md(d0, mm) > ye:            # modification shows in the row dated md(d0, mm)
        for k in ("mod_month", "new_pay", "ext", "new_ibr"): L2[k] = None
        changed = True
    if 0 < tmo < n and md(d0, tmo - 1) > ye:      # termination shows in the row dated md(d0, tmo - 1)
        for k in ("term_month", "scope", "term_pay"): L2[k] = None
        L2["term_type"] = "f"
        changed = True
    return lease_engine(L2)["rows"] if changed else res["rows"]


def roll_forward(results, ye):
    """Year roll-forward per lease for the 12 months ending ye (a date)."""
    fs, y2 = date(ye.year - 1, ye.month, ye.day), date(ye.year + 1, ye.month, ye.day)
    out = []
    for L in results:
        rows = L["rows"]
        if not rows or rows[0]["d"] > ye: continue
        w = [r for r in rows if fs < r["d"] <= ye]
        s = lambda k: sum(r[k] for r in w)
        # Current / non-current split uses the terms known at ye: a modification or termination that only takes
        # effect after ye has not happened yet, so it must not move the liability due within the next 12 months.
        o, cl, nc = _close_at(rows, fs), _close_at(rows, ye), _close_at(_rows_known_at(L, ye), y2)
        past = [r for r in rows if r["d"] <= ye]
        add = L["init"] if rows[0]["d"] > fs else 0.0
        out.append(dict(lease=L["name"], opening=o, additions=add, modification=s("adj"),
                        termination=-s("tm"), interest=s("i"), payments=s("p"), closing=cl,
                        current=cl - nc, non_current=nc, rou_depreciation=s("dep"),
                        rou_closing=past[-1]["rcv"] if past else 0.0, termination_gain_loss=s("gl"), termination_rou=s("rt"), termination_payment=s("tp"),
                        check=o + add + s("adj") - s("tm") + s("i") - s("p") - cl))
    return out



def lease_exemption_check(term_months, asset_value=None, low_value_threshold=None, purchase_option=False):
    """Ind AS 116.5 recognition exemptions. Returns 'short_term', 'low_value' or None.
    Short-term: lease term of 12 months or less with no purchase option.
    Low-value: asset value (when new) at or below a threshold YOU set; the standard gives no rupee figure."""
    if term_months <= 12 and not purchase_option:
        return "short_term"
    if low_value_threshold and asset_value is not None and asset_value <= low_value_threshold:
        return "low_value"
    return None


def exempt_lease_expense(L):
    """Exempt lease: no liability or ROU asset. Payments are expensed straight-line over the term (Ind AS 116.6).
    L keys: name, start, term, pay, esc. Returns rows of month, payment, expense and cumulative accrual (prepaid if negative)."""
    n, e = int(L["term"]), (L.get("esc") or 0) / 100
    pays = [L["pay"] * (1 + e) ** ((k - 1) // 12) for k in range(1, n + 1)]
    exp, acc, rows = sum(pays) / n, 0.0, []
    for k, p in enumerate(pays):
        acc += exp - p
        rows.append(dict(d=md(L["start"], k), payment=p, expense=exp, accrual=acc))
    return {"name": L["name"], "rows": rows, "monthly_expense": exp, "total": sum(pays)}


def exempt_year_expense(res, ye):
    fs = date(ye.year - 1, ye.month, ye.day)
    w = [r for r in res["rows"] if fs < r["d"] <= ye]
    return dict(lease=res["name"], expense=sum(r["expense"] for r in w), paid=sum(r["payment"] for r in w))

def lease_maturity(results, ye):
    """Undiscounted lease payments falling due after the year-end, for the Ind AS 116.58 maturity analysis.
    Buckets: within one year, one to five years, over five years."""
    y1, y5 = date(ye.year + 1, ye.month, ye.day), date(ye.year + 5, ye.month, ye.day)
    a = b = c = 0.0
    for L in results:
        for r in L["rows"]:
            if r["d"] <= ye: continue
            if r["d"] <= y1: a += r["p"]
            elif r["d"] <= y5: b += r["p"]
            else: c += r["p"]
    return {"within_1_year": a, "1_to_5_years": b, "over_5_years": c, "total_undiscounted": a + b + c}


# ------------------------------------------------------------------- ECL
def ecl(buckets, fli_pct=0.0, opening_provision=0.0):
    """buckets: list of {bucket, gross, rate_pct}. Rates are scaled by (1 + fli/100)."""
    u, rows = 1 + fli_pct / 100, []
    for b in buckets:
        r = b["rate_pct"] * u
        rows.append({**b, "adjusted_rate_pct": r, "ecl": b["gross"] * r / 100})
    total = sum(r["ecl"] for r in rows)
    return {"rows": rows, "gross": sum(b["gross"] for b in buckets), "closing_provision": total,
            "pl_charge": total - opening_provision}


# ---------------------------------------------------------- Ind AS 109 deposit
def deposit(amount, years, market_rate_pct):
    i = market_rate_pct / 100
    fv = amount / (1 + i) ** years
    pre, am = amount - fv, (amount - fv) / years
    op, po, sched = fv, amount - fv, []
    for k in range(1, years + 1):
        it = op * i
        sched.append(dict(year=k, opening=op, interest=it, closing=op + it,
                          prepaid_opening=po, rent_expense=am, prepaid_closing=po - am))
        op, po = op + it, po - am
    return {"fair_value": fv, "prepaid_rent": pre, "annual_rent_expense": am, "schedule": sched}


# --------------------------------------------------------- share valuation
def weighted_avg_cost(txns):
    """Moving weighted average cost per symbol, processed in date order.
    txns: list of {symbol, date, side ('BUY'/'SELL'), qty, price}. Sales are taken out at the running average cost.
    Returns {symbol: {qty, avg_cost, cost, realised_gain}}. Raises ValueError if a sale exceeds the quantity held."""
    out = {}
    order = sorted(enumerate(txns), key=lambda x: (str(x[1]["date"])[:10], x[0]))
    for _, t in order:
        sym, q, p = t["symbol"].strip().upper(), float(t["qty"]), float(t["price"])
        o = out.setdefault(sym, dict(qty=0.0, cost=0.0, realised_gain=0.0))
        if str(t["side"]).strip().upper().startswith("B"):
            o["qty"] += q; o["cost"] += q * p
        else:
            if q > o["qty"] + 1e-9:
                raise ValueError(f"{sym}: sale of {q:g} on {str(t['date'])[:10]} exceeds the {o['qty']:g} held")
            avg = o["cost"] / o["qty"]
            o["realised_gain"] += q * (p - avg)
            o["qty"] -= q; o["cost"] -= q * avg
    return {k: dict(qty=v["qty"], avg_cost=(v["cost"] / v["qty"] if v["qty"] > 1e-9 else 0.0),
                    cost=v["cost"] if v["qty"] > 1e-9 else 0.0, realised_gain=v["realised_gain"]) for k, v in out.items()}


def merge_prices(dated_prices, ye):
    """dated_prices: list of (date, {symbol: close}). For each symbol uses the latest price on or before ye,
    so a symbol with no trade on the year-end date gets its last available price.
    Returns (prices, price_dates)."""
    prices, dates = {}, {}
    for d, pr in sorted(dated_prices, key=lambda x: x[0]):
        if d > ye: continue
        for sym, p in pr.items():
            prices[sym], dates[sym] = p, d
    return prices, dates


def value_portfolio(holdings, prices, price_dates=None):
    """holdings: {symbol, qty, avg_cost, category, opening_fv (optional)}; prices: {symbol: close}.
    gain_loss is cumulative (market value less cost). movement is the change for the year:
    market value less opening_fv when given, otherwise the same as gain_loss.
    FVTPL movement goes to P&L; FVOCI equity movement goes to OCI."""
    rows, missing, pl, oci, pl_m, oci_m = [], [], 0.0, 0.0, 0.0, 0.0
    for h in holdings:
        p = prices.get(h["symbol"].upper())
        if p is None: missing.append(h["symbol"]); continue
        cost, mv = h["qty"] * h["avg_cost"], h["qty"] * p
        g = mv - cost
        ofv = h.get("opening_fv")
        m = g if (ofv is None or ofv != ofv) else mv - ofv
        if h["category"].upper() == "FVOCI": oci += g; oci_m += m
        else: pl += g; pl_m += m
        row = {**h, "price": p, "cost": cost, "market_value": mv, "gain_loss": g, "movement": m}
        if price_dates: row["price_date"] = price_dates.get(h["symbol"].upper())
        rows.append(row)
    return {"rows": rows, "missing_prices": missing, "fvtpl_gain_to_pl": pl, "fvoci_gain_to_oci": oci,
            "fvtpl_movement_pl": pl_m, "fvoci_movement_oci": oci_m,
            "total_cost": sum(r["cost"] for r in rows), "total_market_value": sum(r["market_value"] for r in rows)}


def parse_bhav(text):
    """Parse a bhav copy CSV (SYMBOL/CLOSE or TckrSymb/ClsPric). Returns {symbol: close}; only EQ series if a series column exists."""
    import csv, io
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    H = [h.strip().upper() for h in rows[0]]
    pick = lambda names: next((i for i, h in enumerate(H) if h in names), -1)
    si, ci, sr = pick({"SYMBOL", "TCKRSYMB"}), pick({"CLOSE", "CLSPRIC", "CLOSE_PRICE"}), pick({"SERIES", "SCTYSRS"})
    if si < 0 or ci < 0:
        raise ValueError("Could not find symbol and close columns in the bhav copy header")
    prices = {}
    for r in rows[1:]:
        if len(r) <= max(si, ci) or (sr >= 0 and r[sr].strip() != "EQ"): continue
        try: p = float(r[ci])
        except ValueError: continue
        prices.setdefault(r[si].strip().upper(), p)
    return prices


# ------------------------------------------------------------------------------------------
# Financial instruments: Ind AS 109 (amortised cost, loans below market rate) and Ind AS 32 (CCPS)
# Conventions: rates are nominal % p.a.; the rate per payment period is rate x months-in-period / 12.
# Cash flows fall at the end of each period. Financial years run 1 April to 31 March.
# ------------------------------------------------------------------------------------------
def _addm(d, k):
    """Date k months after d, keeping the day of month where possible (31 Jan + 1 month = 28/29 Feb)."""
    i = d.year * 12 + d.month - 1 + k
    y, m = i // 12, i % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _periods(term_months, freq_months):
    if freq_months not in (1, 3, 6, 12): raise ValueError("Payment frequency must be 1, 3, 6 or 12 months")
    if term_months < freq_months or term_months % freq_months:
        raise ValueError("The term must be a whole number of payment periods (for example 36 months with yearly payments)")
    n = term_months // freq_months
    if n > 600: raise ValueError("Too many payment periods (maximum 600)")
    return n


def _flows(face, coupon_pct, n, freq_months, repayment, premium_pct=0.0):
    """Contractual cash flows. repayment: bullet, equal_principal (equal instalments of principal) or emi (equal total instalments)."""
    if repayment not in ("bullet", "equal_principal", "emi"): raise ValueError("Repayment must be bullet, equal_principal or emi")
    rc = coupon_pct / 100 * freq_months / 12
    inst = (face / n if rc == 0 else face * rc / (1 - (1 + rc) ** -n)) if repayment == "emi" else None
    out, bal = [], face
    for k in range(1, n + 1):
        coupon = bal * rc
        if k == n: prin = bal                                   # clears any rounding drift on the last period
        elif repayment == "bullet": prin = 0.0
        elif repayment == "equal_principal": prin = face / n
        else: prin = inst - coupon
        prem = prin * premium_pct / 100
        out.append(dict(k=k, face_open=bal, coupon=coupon, principal=prin, premium=prem, cash=coupon + prin + prem))
        bal -= prin
    return out


def _solve_rate(initial, cash):
    """Rate per period r with sum(cash_k / (1+r)^k) = initial (the effective interest rate). Bisection: exact to machine precision."""
    if initial <= 0: raise ValueError("The net amount recognised must be positive")
    pv = lambda r: sum(c / (1 + r) ** k for k, c in enumerate(cash, 1))
    lo, hi = -0.5, 10.0
    if pv(lo) < initial or pv(hi) > initial: raise ValueError("No effective interest rate fits these inputs. Check the amounts and the term")
    for _ in range(300):
        mid = (lo + hi) / 2
        if pv(mid) > initial: lo = mid
        else: hi = mid
    return (lo + hi) / 2


def _z(x):
    """Turns floating-point dust such as -1e-10 into 0.0 so a closed balance shows as nil."""
    return 0.0 if abs(x) < 1e-6 else x


def _schedule(initial, flows, r, start, freq_months):
    rows, bal = [], initial
    for f in flows:
        i = bal * r
        close = bal + i - f["cash"]
        rows.append(dict(period=f["k"], date=_addm(start, f["k"] * freq_months), face_open=f["face_open"], opening=bal, interest=i,
                         cash_interest=f["coupon"], amortisation=i - f["coupon"], principal=f["principal"], premium=f["premium"],
                         cash_total=f["cash"], closing=_z(close)))
        bal = close
    return rows


def _fy_end(d):
    return date(d.year + 1 if d.month >= 4 else d.year, 3, 31)


def _fy_table(rows, r, initial, start, benefit=None):
    """Financial-year summary: opening, addition, interest at the effective rate, cash paid or received, closing, and the
    current / non-current split. The closing balance is the present value of the remaining cash flows at the effective rate
    (accrued for the part-period), and the interest is built up separately from the schedule, so the Check column tests both."""
    n = len(rows); dates = [start] + [x["date"] for x in rows]

    def pos(d):                                   # position in periods since the start, fractional inside a period by days
        if d <= start: return 0.0
        if d >= dates[-1]: return float(n)
        for j in range(1, n + 1):
            if d <= dates[j]: return j - 1 + (d - dates[j - 1]).days / (dates[j] - dates[j - 1]).days

    def carrying(d):
        x = pos(d)
        return sum(f["cash_total"] / (1 + r) ** (f["period"] - x) for f in rows if f["date"] > d)

    def accrued(d):                               # cumulative interest to date d
        x = pos(d); j = int(x + 1e-12); frac = x - j
        tot = sum(rows[i]["interest"] for i in range(j))
        return tot + (rows[j]["opening"] * ((1 + r) ** frac - 1) if j < n and frac > 1e-12 else 0.0)

    def overlap(j, a, b):                         # share of period j (1-based) that falls in (a, b]
        s, e = dates[j - 1], dates[j]
        lo, hi = max(s, a), min(e, b)
        return max((hi - lo).days, 0) / (e - s).days

    out, ye = [], _fy_end(start)
    while True:
        prev = date(ye.year - 1, 3, 31)
        opening = carrying(prev) if prev >= start else 0.0
        addition = initial if prev < start <= ye else 0.0
        interest = accrued(min(ye, dates[-1])) - accrued(max(prev, start))
        paid = sum(f["cash_total"] for f in rows if prev < f["date"] <= ye)
        closing = carrying(ye)
        ye12 = date(ye.year + 1, 3, 31)
        x = pos(ye)
        non_current = sum(f["cash_total"] / (1 + r) ** (f["period"] - x) for f in rows if f["date"] > ye12)
        row = dict(fy="FY %d-%s" % (ye.year - 1, str(ye.year)[2:]), year_end=ye, opening=opening, addition=addition, interest=interest,
                   cash=paid, closing=_z(closing), current=_z(closing - non_current), non_current=_z(non_current),
                   check=_z(opening + addition + interest - paid - closing))
        if benefit:                               # straight-line amount per period spread over the days each period spends in this year
            row["benefit_amortisation"] = sum(benefit / n * overlap(j, prev, ye) for j in range(1, n + 1))
        out.append(row)
        if ye >= dates[-1]: break
        ye = date(ye.year + 1, 3, 31)
    if benefit:
        done = 0.0
        for row in out:
            done += row["benefit_amortisation"]; row["benefit_closing"] = benefit - done
    return out


def _jl(account, dr=0.0, cr=0.0):
    return dict(account=account, dr=dr, cr=cr)


def _rates(r, freq_months):
    ppy = 12 / freq_months
    return dict(eir_period_pct=r * 100, eir_nominal_pct=r * ppy * 100, eir_effective_pct=((1 + r) ** ppy - 1) * 100)


_BORROW_LABELS = {"borrowing": ("Borrowing at amortised cost", "Finance cost: interest on borrowing", "Borrowing"),
                  "debenture": ("Redeemable debentures at amortised cost", "Finance cost: interest on debentures", "Debentures"),
                  "preference_shares": ("Redeemable preference shares (financial liability)", "Finance cost: dividend on preference shares", "Preference shares")}


def borrowing_eir(principal, coupon_pct, term_months, start, freq_months=12, repayment="bullet", fee=0.0, fee_pct=0.0,
                  issue_price_pct=100.0, redemption_premium_pct=0.0, kind="borrowing"):
    """Ind AS 109 amortised cost at the effective interest rate (EIR).
    Covers a term loan with a processing fee, redeemable debentures and redeemable preference shares (Ind AS 32: a liability when
    redemption is mandatory, so the dividend is finance cost). Net amount recognised = issue price - fee (transaction costs)."""
    if kind not in _BORROW_LABELS: raise ValueError("Kind must be borrowing, debenture or preference_shares")
    if principal <= 0: raise ValueError("The amount must be positive")
    if min(coupon_pct, fee, fee_pct, redemption_premium_pct) < 0: raise ValueError("Coupon, fee and premium cannot be negative")
    if issue_price_pct <= 0: raise ValueError("Issue price must be positive")
    n = _periods(term_months, freq_months)
    flows = _flows(principal, coupon_pct, n, freq_months, repayment, redemption_premium_pct)
    proceeds, fees = principal * issue_price_pct / 100, fee + principal * fee_pct / 100
    initial = proceeds - fees
    r = _solve_rate(initial, [f["cash"] for f in flows])
    rows = _schedule(initial, flows, r, start, freq_months)
    lia, cost, name = _BORROW_LABELS[kind]
    notes = ["Each period: Dr %s / Cr %s for the interest at the effective rate; Dr %s / Cr Bank for the cash paid." % (cost, lia, lia),
             "The processing fee and other transaction costs are deducted from the liability on day 1 and spread through the effective rate. They are not expensed upfront."]
    if kind == "preference_shares": notes.append("Dividend on redeemable preference shares is finance cost, not an appropriation of profit (Ind AS 32). Shares with discretionary dividend or no mandatory redemption need separate analysis.")
    return dict(kind=kind, name=name, face_value=principal, proceeds=proceeds, transaction_cost=fees, initial_carrying=initial,
                coupon_pct=coupon_pct, redemption_premium_pct=redemption_premium_pct, **_rates(r, freq_months), period_rate=r,
                coupon_rate_period=coupon_pct / 100 * freq_months / 12,
                total_interest=sum(x["interest"] for x in rows), total_cash=sum(x["cash_total"] for x in rows),
                rows=rows, fy=_fy_table(rows, r, initial, start), check=rows[-1]["closing"],
                journal=[_jl("Bank (net proceeds after fee)", dr=initial), _jl(lia, cr=initial)], notes=notes)


def ccps_split(proceeds, coupon_pct, term_months, market_rate_pct, start, face_value=None, freq_months=12, transaction_cost=0.0,
               shares=None, face_per_share=None):
    """Ind AS 32 compound instrument: compulsorily convertible preference shares with a mandatory coupon.
    Liability = present value of the coupons at the market rate for a similar non-convertible instrument. Equity = the rest.
    Transaction costs are shared between the two parts in proportion to their amounts. Conversion is into a fixed number of
    shares, so nothing but the coupons is payable in cash. The liability is then carried at amortised cost."""
    if proceeds <= 0: raise ValueError("Issue proceeds must be positive")
    if min(coupon_pct, market_rate_pct, transaction_cost) < 0: raise ValueError("Rates and costs cannot be negative")
    n = _periods(term_months, freq_months)
    face = face_value if face_value else proceeds
    rc, rm = coupon_pct / 100 * freq_months / 12, market_rate_pct / 100 * freq_months / 12
    coupons = [face * rc] * n
    liab = sum(c / (1 + rm) ** k for k, c in enumerate(coupons, 1))
    if liab >= proceeds:
        raise ValueError("The present value of the coupons at the market rate (%.2f) is not below the issue proceeds, so there is no equity component. "
                         "Check the coupon, the market rate and the term, or treat the whole instrument as a liability." % liab)
    eq = proceeds - liab
    cost_l = transaction_cost * liab / proceeds
    liab_net, eq_net = liab - cost_l, eq - (transaction_cost - cost_l)
    flows = [dict(k=k, face_open=face, coupon=c, principal=0.0, premium=0.0, cash=c) for k, c in enumerate(coupons, 1)]
    r = _solve_rate(liab_net, coupons)
    rows = _schedule(liab_net, flows, r, start, freq_months)
    warnings, share_capital, premium = [], None, None
    if shares and face_per_share:
        share_capital = shares * face_per_share; premium = eq_net - share_capital
        if premium < 0: warnings.append("The face value of the shares is more than the equity component, so the securities premium would be negative. Check the number of shares and the face value.")
    conv = [_jl("CCPS: equity component", dr=eq_net)]
    if share_capital is None: conv.append(_jl("Share capital and securities premium", cr=eq_net))
    else: conv += [_jl("Share capital", cr=share_capital), _jl("Securities premium", cr=premium)]
    return dict(kind="ccps", name="CCPS", proceeds=proceeds, face_value=face, market_rate_pct=market_rate_pct, coupon_pct=coupon_pct,
                transaction_cost=transaction_cost, liability_before_cost=liab, equity_before_cost=eq, liability_component=liab_net,
                equity_component=eq_net, initial_carrying=liab_net, **_rates(r, freq_months), period_rate=r, coupon_rate_period=rc,
                total_interest=sum(x["interest"] for x in rows), total_cash=sum(x["cash_total"] for x in rows),
                share_capital=share_capital, securities_premium=premium, rows=rows, fy=_fy_table(rows, r, liab_net, start),
                check=rows[-1]["closing"], warnings=warnings,
                journal=[_jl("Bank (net of costs)", dr=proceeds - transaction_cost), _jl("CCPS: liability component", cr=liab_net),
                         _jl("CCPS: equity component (other equity)", cr=eq_net)],
                conversion_journal=conv,
                notes=["Each period: Dr Finance cost / Cr CCPS liability for the interest at the effective rate; Dr CCPS liability / Cr Bank for the coupon paid.",
                       "The equity component is not remeasured. On conversion the liability is nil (all coupons paid) and the equity component moves to share capital and securities premium.",
                       "This working applies when the coupon is mandatory and conversion is into a fixed number of shares. If the coupon is discretionary and non-cumulative, the whole instrument is equity. If the number of shares varies, it is a liability."])


_BORROWER = {"subsidiary": "Investment in subsidiary (deemed equity contribution)", "employee": "Prepaid employee benefit",
             "other_prepaid": "Prepaid expense (business benefit)", "other_expense": "Loss on loan at below-market rate (profit and loss)"}


def concessional_loan(amount, contract_rate_pct, market_rate_pct, term_months, start, freq_months=12, repayment="bullet", borrower="subsidiary"):
    """Ind AS 109 loan given at a rate below market. Initial recognition at fair value = present value of the contractual cash flows
    at the market rate. The difference is treated by who the borrower is. Interest income is then recognised at the market rate."""
    if borrower not in _BORROWER: raise ValueError("Borrower must be one of: " + ", ".join(_BORROWER))
    if amount <= 0: raise ValueError("The loan amount must be positive")
    if min(contract_rate_pct, market_rate_pct) < 0: raise ValueError("Rates cannot be negative")
    n = _periods(term_months, freq_months)
    flows = _flows(amount, contract_rate_pct, n, freq_months, repayment)
    rm = market_rate_pct / 100 * freq_months / 12
    fv = sum(f["cash"] / (1 + rm) ** f["k"] for f in flows)
    diff = amount - fv
    if diff <= 1e-9: raise ValueError("The contract rate is not below the market rate, so there is no concession to account for")
    rows = _schedule(fv, flows, rm, start, freq_months)
    amortised = borrower in ("employee", "other_prepaid")
    if amortised:
        left = diff
        for x in rows:
            left -= diff / n; x["benefit_amortisation"], x["benefit_closing"] = diff / n, left
    fy = _fy_table(rows, rm, fv, start, benefit=diff if amortised else None)
    first = [_jl("Loan at fair value", dr=fv), _jl(_BORROWER[borrower], dr=diff), _jl("Bank", cr=amount)]
    notes = ["Each period: Dr Loan / Cr Interest income for the interest at the market rate; Dr Bank / Cr Loan for the interest and principal received.",
             "The loan is also subject to the Ind AS 109 impairment model. Compute the ECL separately."]
    if borrower == "subsidiary": notes.append("The difference is an additional investment in the subsidiary in the separate financial statements. In consolidated statements the loan and the investment are eliminated. The same applies to an associate or a joint venture.")
    if amortised: notes.append("The difference is a prepaid benefit written off in equal amounts over the term. Whether it is employee benefit expense or another prepaid depends on the purpose of the loan.")
    if borrower == "other_expense": notes.append("The difference is expensed on day 1. If the loan was given for a business purpose, such as to a supplier or customer, consider the prepaid treatment.")
    notes.append("Loans repayable on demand are not discounted: fair value cannot be less than the amount payable on demand (Ind AS 113).")
    return dict(kind="loan_given", name="Loan given", amount=amount, contract_rate_pct=contract_rate_pct, market_rate_pct=market_rate_pct,
                borrower=borrower, fair_value=fv, difference=diff, difference_treatment=_BORROWER[borrower], initial_carrying=fv,
                **_rates(rm, freq_months), period_rate=rm, coupon_rate_period=contract_rate_pct / 100 * freq_months / 12,
                total_interest=sum(x["interest"] for x in rows), total_cash=sum(x["cash_total"] for x in rows),
                rows=rows, fy=fy, check=rows[-1]["closing"], journal=first, notes=notes)
