"""Pure calculation engine for Ind AS workings. No database or web code here."""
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
