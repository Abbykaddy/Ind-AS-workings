import io
from datetime import date
import pandas as pd
import streamlit as st
import engine, redaction, workbook, journals, validation, extractor, local_llm

st.set_page_config(page_title="Ind AS Workings Suite", layout="wide")
st.title("Ind AS Workings Suite")
st.caption("Runs on your computer. No data is sent anywhere.")
prepared_by = st.sidebar.text_input("Prepared by", help="Recorded on every Excel and Word output together with the date and time.")
reviewer = st.sidebar.text_input("Reviewer", help="Person who checks the workings before they are used.")
approved = st.sidebar.checkbox("Validation reviewed and approved", help="Counts only when a reviewer is named and the tab has no open errors. Otherwise outputs are stamped DRAFT.")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def clean(row):
    return {k: (None if (v is None or (not isinstance(v, str) and pd.isna(v))) else v) for k, v in row.items()}


def money(df, cols=None):
    return df.style.format({c: "{:,.2f}" for c in (cols or df.select_dtypes("number").columns)})


def ledger_input(label, key):
    """Optional ledger balance. Blank means not provided."""
    t = st.text_input(label, key=key, placeholder="optional")
    try: return float(t.replace(",", "")) if t.strip() else None
    except ValueError:
        st.error(f"{label}: enter a number."); return None


def show_issues(issues, recs=()):
    errs = [i for i in issues if i["severity"] == "error"]
    warns = [i for i in issues if i["severity"] == "warning"]
    if not issues and not recs:
        st.success("Validation: no issues found."); return
    with st.expander(f"Validation: {len(errs)} error(s), {len(warns)} warning(s)" + (f", {len(recs)} reconciliation line(s)" if recs else ""), expanded=bool(errs)):
        for i in errs: st.error(f"{i['where']}: {i['message']}")
        for i in warns: st.warning(f"{i['where']}: {i['message']}")
        if recs: st.dataframe(money(pd.DataFrame(recs)), width="stretch")


def draft_box(key, sections, when):
    """Offline wording help. A local model (Ollama) rewords figures that the engine already calculated; numbers are checked against them."""
    with st.expander("Draft the disclosure wording (offline AI, optional)"):
        st.caption("Runs on this computer through Ollama; nothing is sent to the internet. The model only rewords the figures above. "
                   "Any draft with a number that is not in your figures is rejected and a standard template is used instead.")
        c1, c2, c3 = st.columns(3)
        entity = c1.text_input("Entity name", key=key + "_ent")
        model = c2.text_input("Ollama model", local_llm.DEFAULT_MODEL, key=key + "_mod")
        host = c3.text_input("Ollama address", local_llm.DEFAULT_HOST, key=key + "_host")
        if st.button("Draft wording", key=key + "_go"):
            with st.spinner("Drafting..."):
                st.session_state[key + "_draft"] = local_llm.draft(sections, when, entity or None, model=model, host=host)
        d = st.session_state.get(key + "_draft")
        if d:
            (st.success if d["source"] == "model" else st.info)(("Written by " + d["model"] + ". " if d["source"] == "model" else "Template text. ") + d["note"])
            st.text_area("Draft (edit before use)", d["text"], height=220, key=key + "_txt")


def downloads(key, xlsx, xname, docx=None, dname=None):
    c1, c2 = st.columns(2)
    c1.download_button("Download Excel working (live formulas)", xlsx, xname, mime=XLSX, key=key + "x")
    if docx: c2.download_button("Download journal entries (Word)", docx, dname, mime=DOCX, key=key + "d")


tab_l, tab_e, tab_d, tab_s, tab_r = st.tabs(["Leases (Ind AS 116)", "ECL", "Deposits (Ind AS 109)", "Share valuation", "Redaction"])

# ------------------------------------------------------------------ leases
with tab_l:
    st.write("One row per lease. Fill the modification or termination columns only where they apply. "
             "Timing: a = payment at start of month, r = at end. Termination type: f = full, p = partial. "
             "Exempt: choose short_term or low_value if you elect the Ind AS 116 recognition exemption; the lease is then expensed straight-line with no liability or ROU asset.")
    default = pd.DataFrame([
        dict(name="Head office", start=date(2026, 4, 1), term=36, pay=100000.0, esc=5.0, ibr=9.0, timing="a", mod_month=18.0, new_pay=110000.0, ext=12.0, new_ibr=9.5, term_month=None, term_type="f", scope=None, term_pay=None, exempt="none"),
        dict(name="Warehouse", start=date(2025, 10, 1), term=60, pay=250000.0, esc=3.0, ibr=10.0, timing="r", mod_month=None, new_pay=None, ext=None, new_ibr=None, term_month=12.0, term_type="p", scope=40.0, term_pay=50000.0, exempt="none"),
        dict(name="Vehicles", start=date(2026, 7, 1), term=24, pay=40000.0, esc=0.0, ibr=8.5, timing="r", mod_month=None, new_pay=None, ext=None, new_ibr=None, term_month=6.0, term_type="f", scope=None, term_pay=15000.0, exempt="none"),
        dict(name="Guest house", start=date(2026, 6, 1), term=9, pay=20000.0, esc=0.0, ibr=8.0, timing="r", mod_month=None, new_pay=None, ext=None, new_ibr=None, term_month=None, term_type="f", scope=None, term_pay=None, exempt="short_term")])
    cc = {"start": st.column_config.DateColumn("start"), "timing": st.column_config.SelectboxColumn("timing", options=["a", "r"]),
          "term_type": st.column_config.SelectboxColumn("term_type", options=["f", "p"]),
          "exempt": st.column_config.SelectboxColumn("exempt", options=["none", "short_term", "low_value"])}
    ed = st.data_editor(default, num_rows="dynamic", column_config=cc, width="stretch", key="leases")
    ye = st.date_input("Reporting year-end", date(2027, 3, 31))
    ph = st.container()
    res, inputs, exempt, hints, raw = [], [], [], [], []
    for r in ed.to_dict("records"):
        r = clean(r)
        if r.get("name") is None and r.get("pay") is None and r.get("term") is None:
            continue
        try: r["start"] = pd.to_datetime(r["start"]).date() if r.get("start") is not None else None
        except Exception: r["start"] = None
        raw.append(r)
    issues = validation.validate_leases(raw, ye)
    bad = {i["where"] for i in issues if i["severity"] == "error"}
    try:
        for n, r in enumerate(raw, 1):
            if (str(r.get("name") or "").strip() or f"Lease row {n}") in bad:
                continue
            if r.get("exempt") in ("short_term", "low_value"):
                exempt.append((r, engine.exempt_lease_expense(r)))
                continue
            if engine.lease_exemption_check(int(r["term"])) == "short_term":
                hints.append(r["name"])
            inputs.append(r); res.append(engine.lease_engine(r))
    except Exception as e:
        st.error(f"Check the lease inputs: {e}")
    if bad:
        st.warning("Leases with errors are left out of the workings until fixed: " + ", ".join(sorted(bad)))
    for n in hints:
        st.info(f"{n}: the term is 12 months or less, so the short-term exemption may be available (if there is no purchase option). Set exempt to short_term if you elect it.")
    if res or exempt:
        rf_rows = engine.roll_forward(res, ye)
        rf = pd.DataFrame(rf_rows)
        ex_rows = [engine.exempt_year_expense(e, ye) for _, e in exempt]
        if not rf.empty:
            st.subheader("Roll-forward for the year")
            st.dataframe(money(rf), width="stretch")
            if rf["check"].abs().max() > 0.01:
                st.warning("Roll-forward check is not zero. Review the inputs.")
            pick = st.selectbox("Month-wise schedule for", [x["name"] for x in res])
            L = next(x for x in res if x["name"] == pick)
            sched = pd.DataFrame(L["rows"]).rename(columns=dict(d="month", op="opening", i="interest", p="payment", cl="closing", dep="depreciation", rcv="rou_carrying", adj="modification", tm="termination", gl="termination_gain_loss"))
            st.dataframe(money(sched.drop(columns=["rt", "tp", "r"])), width="stretch")
        if ex_rows:
            st.subheader("Exempt leases: expense for the year")
            st.dataframe(money(pd.DataFrame(ex_rows)), width="stretch")
        issues += validation.validate_lease_results(res, rf_rows)
        with st.expander("Reconcile to the ledger (optional)"):
            recs = [validation.reconcile("Lease liability, closing", sum(r_["closing"] for r_ in rf_rows), ledger_input("Ledger: lease liability", "lg_ll")),
                    validation.reconcile("Right-of-use asset, closing", sum(r_["rou_closing"] for r_ in rf_rows), ledger_input("Ledger: right-of-use asset", "lg_rou"))]
        issues += validation.reconciliation_issues(recs)
        with ph: show_issues(issues, [x for x in recs if x["status"] != "Not provided"])
        stamp = validation.approval_stamp(prepared_by, reviewer, approved, issues)
        st.caption(stamp)
        entries = [e for r in rf_rows for e in journals.lease_journals(r)] + [e for x in ex_rows for e in journals.exempt_journals(x)]
        assumptions = {"Reporting year-end": ye.strftime("%d-%b-%Y")}
        for x in inputs:
            assumptions[f"Lease: {x['name']}"] = f"start {x['start']:%d-%b-%Y}, {int(x['term'])} months, payment {x['pay']:,.2f}, escalation {x.get('esc') or 0}%, IBR {x['ibr']}%"
        for x, _ in exempt:
            assumptions[f"Exempt lease: {x['name']}"] = f"{x['exempt']}, start {x['start']:%d-%b-%Y}, {int(x['term'])} months, payment {x['pay']:,.2f}"
        downloads("lease", workbook.lease_workbook(inputs, res, ye, exempt, stamp), "lease_workings.xlsx",
                  journals.to_docx(f"Ind AS 116 lease journal entries, year ended {ye:%d %b %Y}", [("Lease journal entries", entries)], stamp, assumptions,
                                   ["Initial direct costs, restoration costs and lease incentives are not included. Add them to the right-of-use asset manually if they apply."],
                                   journals.lease_disclosure(rf_rows, engine.lease_maturity(res, ye), ex_rows)),
                  "lease_journals.docx")
        draft_box("lease", journals.lease_disclosure(rf_rows, engine.lease_maturity(res, ye), ex_rows), f"{ye:%d %B %Y}")

# --------------------------------------------------------------------- ECL
with tab_e:
    b = st.data_editor(pd.DataFrame([("Not due", 5000000.0, 0.3), ("1-30 days", 2000000.0, 1.2), ("31-60 days", 1200000.0, 3.0),
                                      ("61-90 days", 800000.0, 8.0), ("91-180 days", 500000.0, 20.0), ("Over 180 days", 300000.0, 60.0)],
                                     columns=["bucket", "gross", "rate_pct"]), num_rows="dynamic", width="stretch", key="ecl")
    c1, c2 = st.columns(2)
    fli, opening = c1.number_input("Forward-looking uplift (%)", value=10.0), c2.number_input("Opening provision", value=150000.0)
    brows = [clean(x) for x in b.dropna().to_dict("records")]
    issues = validation.validate_ecl(brows, fli, opening)
    r = engine.ecl(brows, fli, opening)
    with st.expander("Reconcile to the ledger (optional)"):
        recs = [validation.reconcile("Gross receivables", r["gross"], ledger_input("Ledger: trade receivables (gross)", "lg_gross")),
                validation.reconcile("Opening provision", opening, ledger_input("Ledger: loss allowance before this entry", "lg_allow"))]
    issues += validation.reconciliation_issues(recs)
    show_issues(issues, [x for x in recs if x["status"] != "Not provided"])
    stamp = validation.approval_stamp(prepared_by, reviewer, approved, issues)
    st.caption(stamp)
    st.dataframe(money(pd.DataFrame(r["rows"])), width="stretch")
    st.metric("Closing provision", f"{r['closing_provision']:,.2f}")
    d = r["pl_charge"]
    st.metric("Charge to P&L" if d >= 0 else "Reversal to P&L", f"{abs(d):,.2f}")
    st.code(f"Dr  Impairment loss (P&L)        {d:,.2f}\n    Cr  Loss allowance for ECL   {d:,.2f}" if d >= 0 else
            f"Dr  Loss allowance for ECL       {-d:,.2f}\n    Cr  Impairment reversal (P&L) {-d:,.2f}")
    downloads("ecl", workbook.ecl_workbook(brows, fli, opening, stamp), "ecl_workings.xlsx",
              journals.to_docx("Expected credit loss journal entry", [("ECL", journals.ecl_journals(r))], stamp,
                               {"Forward-looking uplift": f"{fli}%", "Opening provision": f"{opening:,.2f}", "Gross receivables": f"{r['gross']:,.2f}"},
                               None, journals.ecl_disclosure(r, opening)),
              "ecl_journals.docx")
    draft_box("ecl", journals.ecl_disclosure(r, opening), "the reporting date")

# ---------------------------------------------------------------- deposits
with tab_d:
    with st.expander("Reference rates from RBI (optional, needs internet)"):
        if st.button("Fetch RBI policy rates", key="fetch_rbi"):
            try: st.session_state["rbi"] = extractor.fetch_rbi_rates()
            except extractor.ExtractError as e: st.session_state.pop("rbi", None); st.error("Could not fetch: " + str(e)[:300] + " Enter the rate manually.")
        if st.session_state.get("rbi"):
            r = st.session_state["rbi"]
            st.write({k: f"{v}%" for k, v in r.items() if k in ("repo", "reverse_repo", "sdf", "msf", "bank_rate", "crr")})
            st.caption(r["note"] + " The deposit market rate is your judgement (e.g. the borrowing rate); these are reference points only.")
    c1, c2, c3 = st.columns(3)
    amt, yrs, rate = c1.number_input("Deposit paid", value=1000000.0), int(c2.number_input("Tenure (years)", value=5, min_value=1)), c3.number_input("Market rate (% p.a.)", value=9.0)
    issues = validation.validate_deposit(amt, yrs, rate)
    dp = engine.deposit(amt, yrs, rate)
    with st.expander("Reconcile to the ledger (optional)"):
        el = int(st.number_input("Years elapsed at the reporting date", value=0, min_value=0, max_value=yrs, key="dep_el"))
        carry = dp["fair_value"] if el == 0 else dp["schedule"][el - 1]["closing"]
        recs = [validation.reconcile("Deposit carrying amount", carry, ledger_input("Ledger: security deposit", "lg_dep"))]
    issues += validation.reconciliation_issues(recs)
    show_issues(issues, [x for x in recs if x["status"] != "Not provided"])
    stamp = validation.approval_stamp(prepared_by, reviewer, approved, issues)
    st.caption(stamp)
    st.metric("Fair value of deposit", f"{dp['fair_value']:,.2f}")
    st.metric("Prepaid rent at start", f"{dp['prepaid_rent']:,.2f}")
    sdf = pd.DataFrame(dp["schedule"])
    st.dataframe(money(sdf), width="stretch")
    st.code(f"Dr  Security deposit (financial asset)  {dp['fair_value']:,.2f}\nDr  Prepaid rent                        {dp['prepaid_rent']:,.2f}\n    Cr  Bank                           {amt:,.2f}")
    downloads("dep", workbook.deposit_workbook(amt, yrs, rate, stamp), "deposit_workings.xlsx",
              journals.to_docx("Ind AS 109 security deposit journal entries", [("Deposit", journals.deposit_journals(amt, dp))], stamp,
                               {"Deposit paid": f"{amt:,.2f}", "Tenure (years)": yrs, "Market rate": f"{rate}%"}), "deposit_journals.docx")

# ------------------------------------------------------------------ shares
with tab_s:
    ye_s = st.date_input("Valuation date", date(2027, 3, 31), key="ye_s")
    files = st.file_uploader("Bhav copy CSV (add the previous trading days too, so a symbol with no trade on the valuation date gets its last available price)",
                             type=["csv", "txt"], accept_multiple_files=True)
    sample = "SYMBOL,SERIES,CLOSE\nRELIANCE,EQ,1245.50\nTCS,EQ,3180.25\nINFY,EQ,1520.10\nHDFCBANK,EQ,1650.75"
    dated, perr = [], None
    with st.expander("Download the bhav copy from NSE/BSE (needs internet; manual upload above always works)"):
        if st.button("Fetch bhav copy for the valuation date", key="fetch_bhav"):
            try:
                got = extractor.download_bhav_any(ye_s)
                st.session_state["web_bhav"] = (got["date"], got["prices"], got["source"], got["stepped_back_days"])
            except extractor.ExtractError as e:
                st.session_state.pop("web_bhav", None)
                st.error("Could not download automatically. Upload the file manually.\n\n" + str(e)[:600])
        wb = st.session_state.get("web_bhav")
        if wb:
            st.success(f"{wb[2]} bhav copy dated {wb[0]} loaded ({len(wb[1])} symbols)" + (f"; stepped back {wb[3]} day(s) from the valuation date" if wb[3] else ""))
            dated.append((wb[0], wb[1]))
    try:
        if files:
            for i, f in enumerate(files):
                dd = st.date_input(f"Trade date of {f.name}", ye_s, key=f"bd{i}")
                dated.append((dd, engine.parse_bhav(f.getvalue().decode("utf-8-sig"))))
        elif not dated:
            st.info("Showing sample prices. Upload or fetch your bhav copy to replace them.")
            dated.append((ye_s, engine.parse_bhav(sample)))
    except ValueError as e:
        perr = str(e); st.error(perr)
    prices, pdates = engine.merge_prices(dated, ye_s)
    mode = st.radio("Holdings", ["Enter holdings directly", "Derive from purchase and sale transactions"], horizontal=True)
    holdings, txns, share_issues = [], None, []
    cat = st.column_config.SelectboxColumn("category", options=["FVTPL", "FVOCI"])
    try:
        if mode.startswith("Enter"):
            h = st.data_editor(pd.DataFrame([("RELIANCE", 100.0, 1100.0, "FVTPL", None), ("TCS", 50.0, 3300.0, "FVOCI", 160000.0), ("INFY", 200.0, 1400.0, "FVTPL", None), ("HDFCBANK", 75.0, 1700.0, "FVOCI", None)],
                                            columns=["symbol", "qty", "avg_cost", "category", "opening_fv"]), num_rows="dynamic", width="stretch", key="hold",
                               column_config={"category": cat})
            st.caption("opening_fv is last year's closing fair value of the holding. Leave it blank for a first-year holding or a purchase during the year; the movement is then taken from cost.")
            holdings = [clean(x) for x in h.dropna(subset=["symbol", "qty", "avg_cost", "category"]).to_dict("records")]
        else:
            t = st.data_editor(pd.DataFrame([("RELIANCE", date(2026, 4, 5), "BUY", 60.0, 1050.0), ("RELIANCE", date(2026, 8, 10), "BUY", 40.0, 1175.0),
                                             ("TCS", date(2026, 5, 2), "BUY", 80.0, 3200.0), ("TCS", date(2026, 11, 3), "SELL", 30.0, 3450.0)],
                                            columns=["symbol", "date", "side", "qty", "price"]), num_rows="dynamic", width="stretch", key="txn",
                               column_config={"date": st.column_config.DateColumn("date"), "side": st.column_config.SelectboxColumn("side", options=["BUY", "SELL"])})
            txns = [clean(x) for x in t.dropna(subset=["symbol", "date", "side", "qty", "price"]).to_dict("records")]
            for x in txns: x["date"] = pd.to_datetime(x["date"]).date()
            share_issues += validation.validate_txns(txns, ye_s)
            txns = [x for x in txns if x["date"] <= ye_s]
            w = engine.weighted_avg_cost(txns)
            syms = sorted(k for k, v in w.items() if v["qty"] > 1e-9)
            cl = st.data_editor(pd.DataFrame({"symbol": syms, "category": ["FVTPL"] * len(syms), "opening_fv": [None] * len(syms)}), width="stretch",
                                key="cls", disabled=["symbol"], column_config={"category": cat})
            cmap = {r["symbol"]: clean(r) for r in cl.to_dict("records")}
            holdings = [dict(symbol=s_, qty=w[s_]["qty"], avg_cost=w[s_]["avg_cost"], category=cmap.get(s_, {}).get("category") or "FVTPL",
                             opening_fv=cmap.get(s_, {}).get("opening_fv")) for s_ in syms]
            st.dataframe(money(pd.DataFrame([dict(symbol=k, **v) for k, v in w.items()])), width="stretch")
            st.caption("Weighted average cost: each sale is taken out at the running average cost. Realised gain on sales belongs in P&L.")
    except ValueError as e:
        st.error(str(e))
    if holdings and not perr:
        issues = share_issues + validation.validate_holdings(holdings, prices, pdates, ye_s)
        v = engine.value_portfolio(holdings, prices, pdates)
        with st.expander("Reconcile to the ledger (optional)"):
            recs = [validation.reconcile("Investments at fair value", v["total_market_value"], ledger_input("Ledger: investments (carrying value)", "lg_inv"))]
        issues += validation.reconciliation_issues(recs)
        show_issues(issues, [x for x in recs if x["status"] != "Not provided"])
        stamp = validation.approval_stamp(prepared_by, reviewer, approved, issues)
        st.caption(stamp)
        vdf = pd.DataFrame(v["rows"])
        st.dataframe(money(vdf), width="stretch")
        c1, c2, c3 = st.columns(3)
        c1.metric("Market value", f"{v['total_market_value']:,.2f}")
        c2.metric("FVTPL movement to P&L", f"{v['fvtpl_movement_pl']:,.2f}")
        c3.metric("FVOCI movement to OCI", f"{v['fvoci_movement_oci']:,.2f}")
        late = [r_["symbol"] for r_ in v["rows"] if r_.get("price_date") and r_["price_date"] != ye_s]
        if late:
            st.info("Last available price (not the valuation date) used for: " + ", ".join(late))
        if v["missing_prices"]:
            st.warning("No price found for: " + ", ".join(v["missing_prices"]) + ". Upload an earlier bhav copy that includes them.")
        if not vdf.empty:
            downloads("sh", workbook.shares_workbook(holdings, prices, pdates, txns, stamp), "valuation.xlsx",
                      journals.to_docx(f"Investment valuation journal entries at {ye_s:%d %b %Y}", [("Fair value movement", journals.investment_journals(v))], stamp,
                                       {"Valuation date": ye_s.strftime("%d-%b-%Y"), "Holdings valued": len(v["rows"])},
                                       ["Realised gains or losses on sales during the year are not in this entry. Record them in P&L (FVTPL) or transfer within equity (FVOCI)."],
                                       journals.investment_disclosure(v)), "investment_journals.docx")
            draft_box("sh", journals.investment_disclosure(v), f"{ye_s:%d %B %Y}")

# --------------------------------------------------------------- redaction
with tab_r:
    st.write("Removes sensitive text from a PDF, then converts every page to an image so the hidden text cannot be recovered. "
             "The result is not searchable. Always review the output before sharing.")
    f = st.file_uploader("PDF to redact", type=["pdf"])
    terms = st.text_area("Names or words to redact (one per line)")
    pats = st.multiselect("Also redact these patterns", list(redaction.PATTERNS), default=["PAN", "Aadhaar", "Email", "Mobile"])
    dpi = st.select_slider("Image quality (dpi)", [100, 150, 200, 300], value=150)
    if f and st.button("Redact and sterilise"):
        try:
            out, counts = redaction.redact_pdf(f.getvalue(), terms.splitlines(), pats, dpi)
            st.success(f"{sum(counts)} items redacted across {len(counts)} pages: " + ", ".join(f"p{i+1}: {c}" for i, c in enumerate(counts)))
            st.download_button("Download redacted PDF", out, "redacted.pdf", mime="application/pdf")
        except ValueError as e:
            st.error(str(e))
