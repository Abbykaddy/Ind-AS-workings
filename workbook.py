"""Excel workings with live formulas, built with openpyxl so an auditor can click any number and trace it.
Blue cells are inputs (typed values). Black cells are formulas. Where the engine handles something a plain
formula cannot (modifications, partial terminations), the engine's figures are written as blue inputs and
everything built on them is still a formula."""
import io, re
from datetime import datetime, date
import engine
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter as L_

BLUE, BOLD = Font(color="0000FF"), Font(bold=True)
HEAD = PatternFill("solid", fgColor="DDE6F3")
NUM, DATE, PCT = '#,##0.00;[Red](#,##0.00);"-"', "dd-mmm-yyyy", "0.00"


def _head(ws, row, labels, col=1):
    for i, h in enumerate(labels):
        c = ws.cell(row, col + i, h); c.font = BOLD; c.fill = HEAD; c.alignment = Alignment(wrap_text=True, vertical="center")


def _put(ws, ref, v, fmt=None, inp=False, bold=False):
    c = ws[ref]; c.value = v
    if fmt: c.number_format = fmt
    if inp: c.font = BLUE
    if bold: c.font = BOLD
    return c


def _widths(ws, w=16, first=30):
    for i in range(1, ws.max_column + 1):
        ws.column_dimensions[L_(i)].width = first if i == 1 else w


def _audit(wb, prepared_by, notes):
    ws = wb.create_sheet("Audit trail")
    ws["A1"], ws["A1"].font = "Audit trail", BOLD
    rows = [("Prepared by", prepared_by or "(not entered)"), ("Generated", datetime.now().strftime("%d-%b-%Y %H:%M")),
            ("Colour code", "Blue = input value, black = formula"), *[("Note", n) for n in notes]]
    for i, (a, b) in enumerate(rows, 3):
        ws.cell(i, 1, a).font = BOLD; ws.cell(i, 2, b)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 18, 110


def _bytes(wb):
    b = io.BytesIO(); wb.save(b); return b.getvalue()


def _sheet_name(base, used):
    s = re.sub(r"[\[\]\*\?/\\:']", "_", base)[:24] or "lease"
    n, i = s, 2
    while n.lower() in used:
        n = f"{s[:21]}_{i}"; i += 1
    used.add(n.lower()); return n


# ------------------------------------------------------------------- ECL
def ecl_workbook(buckets, fli_pct, opening, prepared_by=""):
    wb = Workbook(); ws = wb.active; ws.title = "ECL"
    ws["A1"], ws["A1"].font = "Expected credit loss: provision matrix", BOLD
    ws["A3"], ws["A4"] = "Forward-looking uplift (%)", "Opening provision"
    _put(ws, "B3", fli_pct, PCT, True); _put(ws, "B4", opening, NUM, True)
    _head(ws, 6, ["Ageing bucket", "Gross receivable", "Historical loss rate (%)", "Adjusted loss rate (%)", "ECL"])
    r0 = 7
    for i, b in enumerate(buckets):
        r = r0 + i
        ws.cell(r, 1, b["bucket"])
        _put(ws, f"B{r}", b["gross"], NUM, True); _put(ws, f"C{r}", b["rate_pct"], PCT, True)
        _put(ws, f"D{r}", f"=C{r}*(1+$B$3/100)", PCT); _put(ws, f"E{r}", f"=B{r}*D{r}/100", NUM)
    t, r1 = r0 + len(buckets), r0 + len(buckets) - 1
    ws.cell(t, 1, "Total").font = BOLD
    _put(ws, f"B{t}", f"=SUM(B{r0}:B{r1})", NUM, bold=True); _put(ws, f"E{t}", f"=SUM(E{r0}:E{r1})", NUM, bold=True)
    ws.cell(t + 2, 1, "Closing provision"); _put(ws, f"B{t+2}", f"=E{t}", NUM)
    ws.cell(t + 3, 1, "Less: opening provision"); _put(ws, f"B{t+3}", "=B4", NUM)
    ws.cell(t + 4, 1, "Charge / (reversal) to P&L").font = BOLD; _put(ws, f"B{t+4}", f"=B{t+2}-B{t+3}", NUM, bold=True)
    ws.cell(t + 5, 1, "Provision as % of gross"); _put(ws, f"B{t+5}", f"=IF(B{t}=0,0,E{t}/B{t}*100)", PCT)
    _widths(ws); ws.freeze_panes = "A7"
    _audit(wb, prepared_by, ["Adjusted rate = historical rate x (1 + forward-looking uplift)."])
    return _bytes(wb)


# ---------------------------------------------------------------- deposit
def deposit_workbook(amount, years, rate_pct, prepared_by=""):
    wb = Workbook(); ws = wb.active; ws.title = "Deposit"
    ws["A1"], ws["A1"].font = "Ind AS 109: refundable security deposit", BOLD
    for i, (k, v, f) in enumerate([("Deposit paid", amount, NUM), ("Tenure (years)", years, "0"), ("Market rate (% p.a.)", rate_pct, PCT)], 3):
        ws.cell(i, 1, k); _put(ws, f"B{i}", v, f, True)
    ws["A6"], ws["B6"] = "Fair value of deposit", "=B3/(1+B5/100)^B4"
    ws["A7"], ws["B7"] = "Prepaid rent at start", "=B3-B6"
    ws["A8"], ws["B8"] = "Annual rent expense", "=B7/B4"
    for r in (6, 7, 8): ws[f"B{r}"].number_format = NUM
    _head(ws, 10, ["Year", "Opening deposit", "Interest income", "Closing deposit", "Opening prepaid rent", "Rent expense", "Closing prepaid rent"])
    for k in range(1, years + 1):
        r = 10 + k
        _put(ws, f"A{r}", k, "0")
        _put(ws, f"B{r}", "=B6" if k == 1 else f"=D{r-1}", NUM)
        _put(ws, f"C{r}", f"=B{r}*$B$5/100", NUM); _put(ws, f"D{r}", f"=B{r}+C{r}", NUM)
        _put(ws, f"E{r}", "=B7" if k == 1 else f"=G{r-1}", NUM)
        _put(ws, f"F{r}", "=$B$8", NUM); _put(ws, f"G{r}", f"=E{r}-F{r}", NUM)
    e = 10 + years
    ws.cell(e + 2, 1, "Check: closing deposit equals amount paid"); _put(ws, f"B{e+2}", f"=ROUND(D{e}-B3,2)", NUM)
    ws.cell(e + 3, 1, "Check: prepaid rent fully amortised"); _put(ws, f"B{e+3}", f"=ROUND(G{e},2)", NUM)
    _widths(ws); ws.freeze_panes = "A11"
    _audit(wb, prepared_by, ["Fair value = deposit / (1 + market rate)^years. The difference is prepaid rent, amortised straight-line."])
    return _bytes(wb)


# ------------------------------------------------- financial instruments
def instrument_workbook(res, title, inputs, prepared_by=""):
    """Excel working for borrowings / debentures / preference shares, CCPS and loans given below market rate.
    The effective rate and the principal repayments come from the engine (blue). Interest, closing balances,
    totals and checks are formulas, including a present-value check that the rate reproduces the opening amount."""
    wb = Workbook(); ws = wb.active; ws.title = "Working"
    ws["A1"], ws["A1"].font = title, BOLD
    r = 3
    for k, v in inputs:
        ws.cell(r, 1, k); c = ws.cell(r, 2, v); c.font = BLUE
        if isinstance(v, date): c.number_format = DATE
        elif isinstance(v, float): c.number_format = NUM
        r += 1
    r += 1
    kv = [("Amount recognised on day 1", res["initial_carrying"], NUM), ("Effective interest rate per period (%)", res["period_rate"] * 100, "0.000000"),
          ("Contract interest rate per period (%)", res["coupon_rate_period"] * 100, "0.000000"), ("Redemption premium (%)", res.get("redemption_premium_pct", 0.0), PCT)]
    top = r
    for i, (k, v, f) in enumerate(kv):
        ws.cell(top + i, 1, k); _put(ws, f"B{top+i}", v, f, True)
    INIT, EIR, CR, PREM = f"$B${top}", f"$B${top+1}/100", f"$B${top+2}/100", f"$B${top+3}/100"
    ppy = round(res["eir_nominal_pct"] / res["eir_period_pct"]) if res["eir_period_pct"] else 1
    ws.cell(top + 4, 1, "Annualised effective rate, nominal (%)"); _put(ws, f"B{top+4}", f"=B{top+1}*{ppy}", PCT)
    amort = res["rows"] and "benefit_amortisation" in res["rows"][0]
    labels = ["No.", "Date", "Face value outstanding", "Opening balance", "Interest at effective rate", "Interest per contract", "Principal", "Premium", "Total cash", "Closing balance"]
    if amort: labels += ["Prepaid written off", "Prepaid balance"]
    h0 = top + 6; _head(ws, h0, labels)
    n = len(res["rows"]); first = h0 + 1; last = h0 + n
    for i, x in enumerate(res["rows"]):
        q = first + i
        _put(ws, f"A{q}", x["period"], "0"); _put(ws, f"B{q}", x["date"], DATE, True)
        _put(ws, f"C{q}", x["face_open"] if i == 0 else f"=C{q-1}-G{q-1}", NUM, i == 0)
        _put(ws, f"D{q}", f"={INIT}" if i == 0 else f"=J{q-1}", NUM)
        _put(ws, f"E{q}", f"=D{q}*{EIR}", NUM); _put(ws, f"F{q}", f"=C{q}*{CR}", NUM)
        _put(ws, f"G{q}", x["principal"], NUM, True); _put(ws, f"H{q}", f"=G{q}*{PREM}", NUM)
        _put(ws, f"I{q}", f"=F{q}+G{q}+H{q}", NUM); _put(ws, f"J{q}", f"=D{q}+E{q}-I{q}", NUM)
        if amort:
            _put(ws, f"K{q}", x["benefit_amortisation"], NUM, True); _put(ws, f"L{q}", f"=L{q-1}-K{q}" if i else f"={res['difference']!r}-K{q}", NUM)
    t = last + 1
    ws.cell(t, 1, "Total").font = BOLD
    for col in "EFGHI": _put(ws, f"{col}{t}", f"=SUM({col}{first}:{col}{last})", NUM, bold=True)
    ws.cell(t + 2, 1, "Check: closing balance after the last period is nil"); _put(ws, f"B{t+2}", f"=ROUND(J{last},2)", NUM)
    ws.cell(t + 3, 1, "Check: present value of the cash flows at the effective rate equals the amount recognised")
    _put(ws, f"B{t+3}", f"=ROUND(NPV({EIR},I{first}:I{last})-{INIT},2)", NUM)
    _widths(ws); ws.freeze_panes = ws.cell(first, 3).coordinate
    ws.column_dimensions["A"].width = 44
    fy = wb.create_sheet("Financial years")
    ws2 = fy; ws2["A1"], ws2["A1"].font = "Financial year summary (1 April to 31 March)", BOLD
    cols = ["Year", "Opening", "Recognised", "Interest at effective rate", "Cash paid or received", "Closing", "Current", "Non-current", "Check (should be 0)"]
    if "benefit_amortisation" in res["fy"][0]: cols.insert(5, "Prepaid written off")
    _head(ws2, 3, cols)
    for i, x in enumerate(res["fy"]):
        q = 4 + i
        vals = [x["fy"], x["opening"], x["addition"], x["interest"], x["cash"]] + ([x["benefit_amortisation"]] if "benefit_amortisation" in x else []) + [x["closing"], x["current"], x["non_current"]]
        for j, v in enumerate(vals, 1): _put(ws2, f"{L_(j)}{q}", v, None if j == 1 else NUM, j > 1)
        cc = len(vals) + 1; cl = L_(cols.index("Closing") + 1)
        _put(ws2, f"{L_(cc)}{q}", f"=ROUND(B{q}+C{q}+D{q}-E{q}-{cl}{q},2)", NUM)
    ws2.cell(4 + len(res["fy"]) + 1, 1, "Closing is the present value of the remaining cash flows at the effective rate. Current is the part due within 12 months of the year end.")
    _widths(ws2)
    jn = wb.create_sheet("Journal entries")
    jn["A1"], jn["A1"].font = "Entry on day 1", BOLD
    _head(jn, 2, ["Account", "Debit", "Credit"])
    q = 3
    for j in res["journal"]:
        jn.cell(q, 1, j["account"]); _put(jn, f"B{q}", j["dr"] or None, NUM, True); _put(jn, f"C{q}", j["cr"] or None, NUM, True); q += 1
    if res.get("conversion_journal"):
        q += 1; jn.cell(q, 1, "Entry on conversion").font = BOLD; q += 1
        for j in res["conversion_journal"]:
            jn.cell(q, 1, j["account"]); _put(jn, f"B{q}", j["dr"] or None, NUM, True); _put(jn, f"C{q}", j["cr"] or None, NUM, True); q += 1
    _widths(jn, 18, 60)
    _audit(wb, prepared_by, res["notes"] + ["Effective rate: the rate per period at which the present value of all cash flows equals the amount recognised. It is solved by the engine and shown as an input; the Check line proves it."])
    return _bytes(wb)


# ----------------------------------------------------------------- leases
def _is_plain(L, res):
    rows = res["rows"]
    return (len(rows) == int(L["term"]) and all(r["adj"] == 0 and r["tm"] == 0 for r in rows)
            and len({round(r["r"], 14) for r in rows}) == 1)


def _lease_sheet(wb, name, L, res):
    ws, n, rows = wb.create_sheet(name), int(L["term"]), res["rows"]
    plain, adv = _is_plain(L, res), (L.get("timing") or "r") == "a"
    ws["A1"], ws["A1"].font = f"Lease: {L['name']}", BOLD
    for i, (k, v, f) in enumerate([("Commencement", L["start"], DATE), ("Term (months)", n, "0"), ("Monthly payment", L["pay"], NUM),
                                    ("Annual escalation (%)", L.get("esc") or 0, PCT), ("Borrowing rate (% p.a.)", L["ibr"], PCT),
                                    ("Payment timing (a = start, r = end)", "a" if adv else "r", None)], 3):
        ws.cell(i, 1, k); _put(ws, f"B{i}", v, f, True)
    ws["A9"], ws["B9"] = "Monthly rate", "=(1+B7/100)^(1/12)-1"; ws["B9"].number_format = "0.000000%"
    ws["A10"], ws["B10"] = "Initial lease liability = ROU asset", f"=SUMPRODUCT($Q$15:$Q${14+n}/(1+B9)^($P$15:$P${14+n}-B11))"
    ws["B10"].number_format = NUM; ws["B10"].font = BOLD
    ws["A11"], ws["B11"] = "Advance flag (1 if payment at start)", '=IF(B8="a",1,0)'
    # events as documentation of what the blue engine inputs below represent
    ws["D3"], ws["D3"].font = "Events applied (inputs to the engine)", BOLD
    ev = [("Modification after month", L.get("mod_month")), ("New monthly payment", L.get("new_pay")), ("Extension (months)", L.get("ext")),
          ("Revised borrowing rate (%)", L.get("new_ibr")), ("Termination after month", L.get("term_month")),
          ("Termination type", L.get("term_type")), ("Scope reduced (%)", L.get("scope")), ("Termination payment", L.get("term_pay"))]
    for i, (k, v) in enumerate(ev, 4):
        ws.cell(i, 4, k); c = ws.cell(i, 5, v if v not in (None, "") else "-"); c.font = BLUE
    hdr = ["Month", "Opening liability", "Payment", "Monthly rate", "Interest", "Modification adjustment", "Liability derecognised on termination",
           "Closing liability", "ROU depreciation", "ROU derecognised on termination", "ROU closing", "Termination payment", "Termination gain / (loss)"]
    _head(ws, 14, hdr); ws.row_dimensions[14].height = 45
    _head(ws, 14, ["k", "Original payment"], col=16)
    for k in range(1, n + 1):
        _put(ws, f"P{14+k}", k, "0"); _put(ws, f"Q{14+k}", f"=$B$5*(1+$B$6/100)^INT((P{14+k}-1)/12)", NUM)
    for i, x in enumerate(rows):
        r = 15 + i
        _put(ws, f"A{r}", x["d"], DATE, True)
        _put(ws, f"B{r}", "=$B$10" if i == 0 else f"=H{r-1}+F{r}", NUM)
        if plain: _put(ws, f"C{r}", f"=Q{r}", NUM); _put(ws, f"D{r}", "=$B$9", "0.000000%")
        else: _put(ws, f"C{r}", x["p"], NUM, True); _put(ws, f"D{r}", x["r"], "0.000000%", True)
        _put(ws, f"E{r}", f"=IF($B$11=1,(B{r}-C{r})*D{r},B{r}*D{r})", NUM)
        _put(ws, f"F{r}", 0 if i == 0 else x["adj"], NUM, True)
        _put(ws, f"G{r}", x["tm"], NUM, True)
        _put(ws, f"H{r}", f"=B{r}-C{r}+E{r}-G{r}", NUM)
        if plain: _put(ws, f"I{r}", "=$B$10/$B$4", NUM)
        else: _put(ws, f"I{r}", x["dep"], NUM, True)
        _put(ws, f"J{r}", x["rt"], NUM, True)
        _put(ws, f"K{r}", f"=$B$10-I{r}-J{r}" if i == 0 else f"=MAX(K{r-1}+F{r},0)-I{r}-J{r}", NUM)
        _put(ws, f"L{r}", x["tp"], NUM, True)
        _put(ws, f"M{r}", f"=G{r}-J{r}-L{r}", NUM)
    last = 14 + len(rows)
    ws.cell(last + 2, 1, "Check: closing liability at end of schedule"); _put(ws, f"B{last+2}", f"=ROUND(H{last},2)", NUM)
    ws.cell(last + 3, 1, "Check: closing ROU asset at end of schedule"); _put(ws, f"B{last+3}", f"=ROUND(K{last},2)", NUM)
    _widths(ws, 15, 36); ws.freeze_panes = "B15"
    return ws, len(rows), plain


def _exempt_sheet(wb, name, E, L):
    ws, n = wb.create_sheet(name), int(L["term"])
    ws["A1"], ws["A1"].font = f"Exempt lease (no liability or ROU asset): {L['name']}", BOLD
    for i, (k, v, f) in enumerate([("Commencement", L["start"], DATE), ("Term (months)", n, "0"), ("Monthly payment", L["pay"], NUM),
                                    ("Annual escalation (%)", L.get("esc") or 0, PCT)], 3):
        ws.cell(i, 1, k); _put(ws, f"B{i}", v, f, True)
    ws["A7"], ws["B7"] = "Total payments over the term", f"=SUM(C12:C{11+n})"
    ws["A8"], ws["B8"] = "Straight-line expense per month", "=B7/B4"
    ws["B7"].number_format = ws["B8"].number_format = NUM
    _head(ws, 11, ["Month", "k", "Payment", "Expense", "Cumulative accrual / (prepaid)"])
    for i, x in enumerate(E["rows"]):
        r = 12 + i
        _put(ws, f"A{r}", x["d"], DATE, True); _put(ws, f"B{r}", i + 1, "0")
        _put(ws, f"C{r}", f"=$B$5*(1+$B$6/100)^INT((B{r}-1)/12)", NUM); _put(ws, f"D{r}", "=$B$8", NUM)
        _put(ws, f"E{r}", f"=D{r}-C{r}" if i == 0 else f"=E{r-1}+D{r}-C{r}", NUM)
    _widths(ws, 15, 36); ws.freeze_panes = "A12"
    return 12, 11 + n


def lease_workbook(inputs, results, ye, exempt=None, prepared_by=""):
    """inputs: list of lease dicts (as passed to engine.lease_engine); results: matching engine results.
    exempt: optional list of (lease dict, engine.exempt_lease_expense result)."""
    wb = Workbook(); rf = wb.active; rf.title = "Roll-forward"
    rf["A1"], rf["A1"].font = "Lease liability and ROU asset roll-forward (Ind AS 116)", BOLD
    rf["A2"], rf["A3"], rf["A4"] = "Year-end", "Year start (previous year-end)", "One year after year-end"
    _put(rf, "B2", ye, DATE, True); _put(rf, "B3", "=EDATE(B2,-12)", DATE); _put(rf, "B4", "=EDATE(B2,12)", DATE)
    hdr = ["Lease", "Opening liability", "Additions", "Modification", "Termination", "Interest", "Payments", "Closing liability", "Current", "Non-current",
           "ROU depreciation", "ROU closing", "Termination gain / (loss)", "Check (should be 0)", "", "Date used: opening", "Date used: closing", "Date used: +1 year"]
    _head(rf, 6, hdr); rf.row_dimensions[6].height = 45
    used, r = {"roll-forward", "audit trail"}, 7
    notes = []
    for L, res in zip(inputs, results):
        sn = _sheet_name(L["name"], used)
        ws, nr, plain = _lease_sheet(wb, sn, L, res)
        q = lambda c: f"'{sn}'!${c}$15:${c}${14+nr}"
        A = q("A")
        _put(rf, f"A{r}", L["name"])
        for col, f in (("P", "$B$3"), ("Q", "$B$2"), ("R", "$B$4")):   # last schedule month on or before each date
            _put(rf, f"{col}{r}", f"=SUMPRODUCT(MAX(({A}<={f})*{A}))", DATE)
        at = lambda c, dc: f"SUMIFS({q(c)},{A},${dc}{r})"
        flow = lambda c: f"SUMIFS({q(c)},{A},\">\"&$B$3,{A},\"<=\"&$B$2)"
        _put(rf, f"B{r}", f"={at('H','P')}", NUM)
        _put(rf, f"C{r}", f"=IF(AND('{sn}'!$A$15>$B$3,'{sn}'!$A$15<=$B$2),'{sn}'!$B$10,0)", NUM)
        _put(rf, f"D{r}", f"={flow('F')}", NUM); _put(rf, f"E{r}", f"=-{flow('G')}", NUM)
        _put(rf, f"F{r}", f"={flow('E')}", NUM); _put(rf, f"G{r}", f"={flow('C')}", NUM)
        _put(rf, f"H{r}", f"={at('H','Q')}", NUM)
        known = engine._rows_known_at(res, ye)
        if known is not res["rows"]:     # a modification or termination takes effect after the year-end: use the terms known at year-end
            y2 = date(ye.year + 1, ye.month, ye.day)
            _put(rf, f"J{r}", engine._close_at(known, y2), NUM, True)
            notes.append(f"{L['name']}: a modification or termination takes effect after the year-end, so its non-current liability (column J) is a blue input from the calculation engine on the terms known at the year-end. Re-run it if you change the year-end in B2.")
        else:
            _put(rf, f"J{r}", f"={at('H','R')}", NUM)
        _put(rf, f"I{r}", f"=H{r}-J{r}", NUM)
        _put(rf, f"K{r}", f"={flow('I')}", NUM); _put(rf, f"L{r}", f"={at('K','Q')}", NUM)
        _put(rf, f"M{r}", f"={flow('M')}", NUM)
        _put(rf, f"N{r}", f"=ROUND(B{r}+C{r}+D{r}+E{r}+F{r}-G{r}-H{r},2)", NUM)
        if not plain: notes.append(f"{L['name']}: modification or termination. Payments, rates, depreciation and derecognition amounts on its sheet are blue inputs taken from the calculation engine; interest, balances and the roll-forward are formulas.")
        r += 1
    if r > 7:
        rf.cell(r, 1, "Total").font = BOLD
        for c in "BCDEFGHIJKLMN": _put(rf, f"{c}{r}", f"=SUM({c}7:{c}{r-1})", NUM, bold=True)
    exempt_total = None
    if exempt:
        r += 2; rf.cell(r, 1, "Exempt leases (expensed, no liability)").font = BOLD
        _head(rf, r + 1, ["Lease", "Expense for the year", "Paid in the year"])
        first = r + 2
        for L, E in exempt:
            r += 1
            sn = _sheet_name("X_" + L["name"], used)
            a, b = _exempt_sheet(wb, sn, E, L)
            rng = lambda c: f"'{sn}'!${c}${a}:${c}${b}"
            cond = f"{rng('A')},\">\"&$B$3,{rng('A')},\"<=\"&$B$2"
            _put(rf, f"A{r+1}", L["name"]); _put(rf, f"B{r+1}", f"=SUMIFS({rng('D')},{cond})", NUM); _put(rf, f"C{r+1}", f"=SUMIFS({rng('C')},{cond})", NUM)
        exempt_total = (first, r + 1)
    _widths(rf, 15, 30); rf.freeze_panes = "B7"
    _audit(wb, prepared_by, ["Roll-forward flows are SUMIFS over each lease sheet for the 12 months ending on the year-end in cell B2; change B2 to roll the working forward.",
                             "Balances are read at the last schedule month on or before each date (columns P to R of the roll-forward).",
                             "Monthly rate = (1 + annual rate)^(1/12) - 1. Interest = (opening - payment) x rate if paid in advance, else opening x rate.",
                             *notes])
    return _bytes(wb)


# ----------------------------------------------------------------- shares
def shares_workbook(holdings, prices, price_dates=None, txns=None, prepared_by=""):
    """holdings: list of {symbol, qty, avg_cost, category, opening_fv}. prices: {symbol: close}. txns: optional purchase/sale lots."""
    wb = Workbook(); ws = wb.active; ws.title = "Valuation"
    ws["A1"], ws["A1"].font = "Investments in equity shares: fair value", BOLD
    _head(ws, 3, ["Symbol", "Category", "Quantity", "Average cost", "Closing price", "Price date", "Cost", "Market value", "Gain / (loss) since cost",
                  "Opening fair value", "Movement for the year"])
    r0, r = 4, 4
    for h in holdings:
        p = prices.get(h["symbol"].upper())
        if p is None: continue
        ws.cell(r, 1, h["symbol"].upper()); _put(ws, f"B{r}", h["category"].upper(), None, True)
        _put(ws, f"C{r}", h["qty"], "#,##0.####", True); _put(ws, f"D{r}", h["avg_cost"], NUM, True); _put(ws, f"E{r}", p, NUM, True)
        d = (price_dates or {}).get(h["symbol"].upper())
        if d: _put(ws, f"F{r}", d, DATE, True)
        _put(ws, f"G{r}", f"=C{r}*D{r}", NUM); _put(ws, f"H{r}", f"=C{r}*E{r}", NUM); _put(ws, f"I{r}", f"=H{r}-G{r}", NUM)
        o = h.get("opening_fv")
        if o is not None and o == o: _put(ws, f"J{r}", o, NUM, True); _put(ws, f"K{r}", f"=H{r}-J{r}", NUM)
        else: _put(ws, f"K{r}", f"=I{r}", NUM)
        r += 1
    r1 = r - 1
    ws.cell(r, 1, "Total").font = BOLD
    for c in "GHIK": _put(ws, f"{c}{r}", f"=SUM({c}{r0}:{c}{r1})", NUM, bold=True)
    s = r + 2
    ws.cell(s, 1, "FVTPL: fair value movement to P&L").font = BOLD; _put(ws, f"B{s}", f'=SUMIFS(K{r0}:K{r1},B{r0}:B{r1},"FVTPL")', NUM)
    ws.cell(s + 1, 1, "FVOCI: fair value movement to OCI").font = BOLD; _put(ws, f"B{s+1}", f'=SUMIFS(K{r0}:K{r1},B{r0}:B{r1},"FVOCI")', NUM)
    ws.cell(s + 2, 1, "FVTPL: cumulative gain since cost"); _put(ws, f"B{s+2}", f'=SUMIFS(I{r0}:I{r1},B{r0}:B{r1},"FVTPL")', NUM)
    ws.cell(s + 3, 1, "FVOCI: cumulative reserve since cost"); _put(ws, f"B{s+3}", f'=SUMIFS(I{r0}:I{r1},B{r0}:B{r1},"FVOCI")', NUM)
    _widths(ws, 15, 34); ws.freeze_panes = "A4"
    if txns:
        w2 = wb.create_sheet("Weighted avg cost")
        w2["A1"], w2["A1"].font = "Weighted average cost from transactions (sorted by symbol, then date)", BOLD
        _head(w2, 3, ["Symbol", "Date", "Side (BUY/SELL)", "Quantity", "Price", "Qty held after", "Cost held after", "Average cost", "Realised gain on sale"])
        rows = sorted(txns, key=lambda t: (t["symbol"].strip().upper(), str(t["date"])[:10]))
        for i, t in enumerate(rows):
            x = 4 + i
            _put(w2, f"A{x}", t["symbol"].strip().upper(), None, True); _put(w2, f"B{x}", date.fromisoformat(str(t["date"])[:10]), DATE, True)
            _put(w2, f"C{x}", str(t["side"]).strip().upper(), None, True); _put(w2, f"D{x}", t["qty"], "#,##0.####", True); _put(w2, f"E{x}", t["price"], NUM, True)
            first = i == 0
            same = "FALSE" if first else f"A{x}=A{x-1}"
            pq = "0" if first else f"IF({same},F{x-1},0)"
            pc = "0" if first else f"IF({same},G{x-1},0)"
            buy = f'LEFT(C{x},1)="B"'
            _put(w2, f"F{x}", f"=IF({buy},{pq}+D{x},{pq}-D{x})", "#,##0.####")
            _put(w2, f"G{x}", f"=IF({buy},{pc}+D{x}*E{x},{pc}-D{x}*IF({pq}=0,0,{pc}/{pq}))", NUM)
            _put(w2, f"H{x}", f"=IF(F{x}=0,0,G{x}/F{x})", NUM)
            _put(w2, f"I{x}", f"=IF({buy},0,D{x}*(E{x}-IF({pq}=0,0,{pc}/{pq})))", NUM)
        _widths(w2, 15, 14); w2.freeze_panes = "A4"
    _audit(wb, prepared_by, ["Movement for the year = market value less opening fair value when an opening fair value is entered, otherwise market value less cost.",
                             "Where a symbol had no trade on the year-end date, the price date column shows the last available price used.",
                             "FVTPL movements go to P&L. FVOCI equity movements go to OCI and are never recycled to P&L (Ind AS 109.5.7.5)."])
    return _bytes(wb)
