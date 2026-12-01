import io, zipfile
from datetime import date
import pandas as pd
import streamlit as st
import engine, redaction, workbook, journals, validation, extractor, local_llm

st.set_page_config(page_title="Ind AS Workings Suite", layout="wide")
st.title("Ind AS Workings Suite")
st.caption("Runs on your computer. No data is sent anywhere.")
prepared_by = st.sidebar.text_input("Prepared by", key="prepared_by", help="Recorded on every Excel and Word output together with the date and time.")
reviewer = st.sidebar.text_input("Reviewer", key="reviewer", help="Person who checks the workings before they are used.")
approved = st.sidebar.checkbox("Validation reviewed and approved", key="approved", help="Counts only when a reviewer is named and the tab has no open errors. Otherwise outputs are stamped DRAFT.")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
side = st.sidebar.container()          # filled at the end of the script, so the saved file holds this run's inputs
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

# ----------------------------------------------------------- save and load inputs
FREQ = {"Yearly": 12, "Half-yearly": 6, "Quarterly": 3, "Monthly": 1}
REPAY = {"Bullet: all principal at the end": "bullet", "Equal principal instalments": "equal_principal", "Equal total instalments (EMI)": "emi"}
KINDS = {"Borrowing (term loan)": "borrowing", "Redeemable debentures": "debenture", "Redeemable preference shares": "preference_shares"}
OWNERS = {"Subsidiary, associate or JV: deemed investment": "subsidiary", "Employee: prepaid benefit, written off over the term": "employee",
          "Other, business purpose: prepaid, written off over the term": "other_prepaid", "Other, no business purpose: expense on day 1": "other_expense"}
HOLD_MODES = ["Enter holdings directly", "Derive from purchase and sale transactions"]
# widget key: (type, options for text or minimum for numbers).  f float, i int, s text, b tick box, d date
SAVED = {"prepared_by": ("s", None), "reviewer": ("s", None), "approved": ("b", None), "ye_l": ("d", None),
         "ecl_fli": ("f", None), "ecl_open": ("f", None), "dep_amt": ("f", 0.0), "dep_yrs": ("i", 1), "dep_rate": ("f", None),
         "b_kind": ("s", list(KINDS)), "b_amt": ("f", 0.0), "b_cpn": ("f", 0.0), "b_term": ("i", 1), "b_start": ("d", None), "b_freq": ("s", list(FREQ)),
         "b_rep": ("s", list(REPAY)), "b_prem": ("f", 0.0), "b_fee": ("f", 0.0), "b_feep": ("f", 0.0), "b_ip": ("f", 0.01),
         "c_pro": ("f", 0.0), "c_fv": ("f", 0.0), "c_cpn": ("f", 0.0), "c_mkt": ("f", 0.0), "c_term": ("i", 1), "c_start": ("d", None), "c_freq": ("s", list(FREQ)),
         "c_cost": ("f", 0.0), "c_nsh": ("f", 0.0), "c_fps": ("f", 0.0),
         "l_amt": ("f", 0.0), "l_cr": ("f", 0.0), "l_mr": ("f", 0.0), "l_term": ("i", 1), "l_start": ("d", None), "l_freq": ("s", list(FREQ)),
         "l_rep": ("s", list(REPAY)), "l_bw": ("s", list(OWNERS)), "ye_s": ("d", None), "hold_mode": ("s", HOLD_MODES)}
# saved tables: kind -> (file name, session key of the current table, columns, required columns)
TABLES = {"leases": ("leases.csv", "cur_leases", ["name", "start", "term", "pay", "esc", "ibr", "timing", "mod_month", "new_pay", "ext", "new_ibr", "term_month", "term_type", "scope", "term_pay", "exempt"],
                     ["name", "start", "term", "pay", "ibr"]),
          "ecl": ("ecl.csv", "cur_ecl", ["bucket", "gross", "rate_pct"], ["bucket", "gross", "rate_pct"]),
          "holdings": ("holdings.csv", "cur_hold", ["symbol", "qty", "avg_cost", "category", "opening_fv"], ["symbol", "qty", "avg_cost", "category"]),
          "transactions": ("transactions.csv", "cur_txn", ["symbol", "date", "side", "qty", "price"], ["symbol", "date", "side", "qty", "price"]),
          "classification": ("classification.csv", "cur_cls", ["symbol", "category", "opening_fv"], ["symbol", "category"])}
NUMERIC = {"leases": ["term", "pay", "esc", "ibr", "mod_month", "new_pay", "ext", "new_ibr", "term_month", "scope", "term_pay"], "ecl": ["gross", "rate_pct"],
           "holdings": ["qty", "avg_cost", "opening_fv"], "transactions": ["qty", "price"], "classification": ["opening_fv"]}
DATES = {"leases": ["start"], "transactions": ["date"]}
CHOICES = {"leases": {"timing": ["a", "r"], "term_type": ["f", "p"], "exempt": ["none", "short_term", "low_value"]}, "holdings": {"category": ["FVTPL", "FVOCI"]},
           "transactions": {"side": ["BUY", "SELL"]}, "classification": {"category": ["FVTPL", "FVOCI"]}}
BLANK_DEFAULT = {"leases": {"timing": "r", "term_type": "f", "exempt": "none"}}


def _to_text(v):
    return v.isoformat() if isinstance(v, date) else ("TRUE" if v is True else "FALSE" if v is False else str(v))


def _read_csv(data):
    df = pd.read_csv(io.StringIO(data.decode("utf-8-sig")), dtype=str, keep_default_na=False)
    df.columns = [c.strip().lower() for c in df.columns]
    return df


def _which_table(cols):
    c = set(cols)
    if {"key", "value"} <= c and len(c) <= 3: return "settings"
    for kind in ("leases", "transactions", "ecl", "holdings", "classification"):
        if set(TABLES[kind][3]) <= c: return kind
    return None


def _parse_table(kind, df):
    cols, required = TABLES[kind][2], TABLES[kind][3]
    miss = [c for c in required if c not in df.columns]
    if miss: raise ValueError(f"missing column(s): {', '.join(miss)}")
    df = df[[c for c in cols if c in df.columns]].copy()
    for c in cols:
        if c not in df.columns: df[c] = ""
    df = df[cols]
    df = df[[any(str(x).strip() != "" for x in row) for row in df.itertuples(index=False)]].reset_index(drop=True)
    for c in cols:
        df[c] = df[c].astype(str).str.strip()
    for c in NUMERIC.get(kind, []):
        raw = df[c].str.replace(",", "", regex=False)
        num = pd.to_numeric(raw.where(raw != ""), errors="coerce")
        bad = [i + 2 for i in range(len(df)) if raw.iloc[i] != "" and pd.isna(num.iloc[i])]
        if bad: raise ValueError(f"column {c}: row {bad[0]} is not a number")
        df[c] = num
    for c in DATES.get(kind, []):
        out = []
        for i, t in enumerate(df[c]):
            if t == "": out.append(None); continue
            d = pd.to_datetime(t, format="%Y-%m-%d", errors="coerce")
            if pd.isna(d): d = pd.to_datetime(t, dayfirst=True, errors="coerce")
            if pd.isna(d): raise ValueError(f"column {c}: row {i + 2} ('{t}') is not a date. Use YYYY-MM-DD")
            out.append(d.date())
        df[c] = out
    for c, allowed in CHOICES.get(kind, {}).items():
        upper, vals = c in ("category", "side"), []
        for i, t in enumerate(df[c]):
            if t == "": t = BLANK_DEFAULT.get(kind, {}).get(c) or ""
            t = t.upper() if upper else t.lower()
            if t not in allowed: raise ValueError(f"column {c}: row {i + 2} ('{t}') must be one of {', '.join(allowed)}")
            vals.append(t)
        df[c] = vals
    for c in cols:
        if c not in NUMERIC.get(kind, []) and c not in DATES.get(kind, []) and c not in CHOICES.get(kind, {}):
            df[c] = df[c].where(df[c] != "", None)
    return df


def _parse_settings(df):
    ok, skipped = {}, []
    for k, v in zip(df["key"], df["value"]):
        k, v = k.strip(), v.strip()
        if k not in SAVED: skipped.append(k); continue
        t, extra = SAVED[k]
        try:
            if t == "f": val = float(v.replace(",", ""))
            elif t == "i": val = int(float(v.replace(",", "")))
            elif t == "b": val = v.upper() in ("TRUE", "1", "YES")
            elif t == "d": val = date.fromisoformat(v)
            else: val = v
        except ValueError:
            skipped.append(f"{k} ('{v}')"); continue
        if t in ("f", "i") and extra is not None and val < extra: skipped.append(f"{k} (below the minimum {extra})"); continue
        if t == "s" and extra is not None and val not in extra: skipped.append(f"{k} ('{v}' is not a choice in this version)"); continue
        ok[k] = val
    return ok, skipped


def _apply_inputs():
    """Runs when files are chosen in the sidebar, before the page is redrawn, so widget values can be set safely."""
    n = st.session_state.get("ld_ver", 0)
    files = st.session_state.get(f"ld_files{n}") or []
    done, notes, errors, found = [], [], [], []
    for f in files:
        try:
            if f.name.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(f.getvalue())) as z:
                    found += [(f"{f.name}/{m}", z.read(m)) for m in z.namelist() if m.lower().endswith(".csv") and not m.endswith("/")]
            else:
                found.append((f.name, f.getvalue()))
        except zipfile.BadZipFile:
            errors.append(f"{f.name}: not a valid ZIP file")
    for name, data in found:
        try:
            df = _read_csv(data)
            kind = _which_table(df.columns)
            if kind is None:
                errors.append(f"{name}: columns not recognised ({', '.join(df.columns[:6])}). Use the files saved by this app."); continue
            if kind == "settings":
                ok, skipped = _parse_settings(df)
                for k, v in ok.items(): st.session_state[k] = v
                done.append(f"settings ({len(ok)} values)")
                if skipped: notes.append("Not applied: " + "; ".join(skipped))
            else:
                tbl = _parse_table(kind, df)
                st.session_state["df_" + kind] = tbl
                st.session_state["ver_" + kind] = st.session_state.get("ver_" + kind, 0) + 1
                done.append(f"{kind} ({len(tbl)} rows)")
        except ValueError as e:
            errors.append(f"{name}: {e}")
        except Exception as e:
            errors.append(f"{name}: could not be read ({str(e)[:120]})")
    st.session_state["ld_msg"] = (done, notes, errors)
    st.session_state["ld_ver"] = n + 1


def inputs_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        rows = [(k, _to_text(st.session_state[k])) for k in SAVED if k in st.session_state]
        z.writestr("settings.csv", "\ufeff" + pd.DataFrame(rows, columns=["key", "value"]).to_csv(index=False))
        for kind, (fname, key, cols, _) in TABLES.items():
            tbl = st.session_state.get(key)
            if tbl is not None and len(tbl.dropna(how="all")):
                z.writestr(fname, "\ufeff" + tbl[[c for c in cols if c in tbl.columns]].dropna(how="all").to_csv(index=False))
    return buf.getvalue()


def table_state(kind, default):
    """The table to show: the loaded one if a file was loaded, else the default. The key changes on each load so the editor resets."""
    return st.session_state.get("df_" + kind, default), f"{kind}{st.session_state.get('ver_' + kind, 0)}"


tab_l, tab_e, tab_d, tab_i, tab_s, tab_r = st.tabs(["Leases (Ind AS 116)", "ECL", "Deposits (Ind AS 109)", "Financial instruments", "Share valuation", "Redaction"])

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
    tbl, tkey = table_state("leases", default)
    ed = st.data_editor(tbl, num_rows="dynamic", column_config=cc, width="stretch", key=tkey)
    st.session_state["cur_leases"] = ed
    ye = st.date_input("Reporting year-end", date(2027, 3, 31), key="ye_l")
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
    tbl, tkey = table_state("ecl", pd.DataFrame([("Not due", 5000000.0, 0.3), ("1-30 days", 2000000.0, 1.2), ("31-60 days", 1200000.0, 3.0),
                                                 ("61-90 days", 800000.0, 8.0), ("91-180 days", 500000.0, 20.0), ("Over 180 days", 300000.0, 60.0)],
                                                columns=["bucket", "gross", "rate_pct"]))
    b = st.data_editor(tbl, num_rows="dynamic", width="stretch", key=tkey)
    st.session_state["cur_ecl"] = b
    c1, c2 = st.columns(2)
    fli, opening = c1.number_input("Forward-looking uplift (%)", value=10.0, key="ecl_fli"), c2.number_input("Opening provision", value=150000.0, key="ecl_open")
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
    amt, yrs, rate = (c1.number_input("Deposit paid", value=1000000.0, min_value=0.0, key="dep_amt"), int(c2.number_input("Tenure (years)", value=5, min_value=1, key="dep_yrs")),
                      c3.number_input("Market rate (% p.a.)", value=9.0, key="dep_rate"))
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

# ------------------------------------------------------- financial instruments
def journal_text(lines):
    out = []
    for j in lines:
        out.append(f"Dr  {j['account']:<52}{j['dr']:>16,.2f}" if j["dr"] else f"      Cr  {j['account']:<46}{j['cr']:>16,.2f}")
    return "\n".join(out)


def show_instrument(res, title, shown, heads):
    issues = [dict(severity="warning", where=title, message=w) for w in res.get("warnings", [])]
    show_issues(issues)
    stamp = validation.approval_stamp(prepared_by, reviewer, approved, issues)
    st.caption(stamp)
    for col, (label, v) in zip(st.columns(len(heads)), heads):
        col.metric(label, f"{v:,.4f}%" if "(% p.a.)" in label else f"{v:,.2f}")
    st.subheader("Entry on day 1"); st.code(journal_text(res["journal"]))
    if res.get("conversion_journal"): st.subheader("Entry on conversion"); st.code(journal_text(res["conversion_journal"]))
    st.subheader("Schedule")
    names = {"period": "No.", "date": "Date", "opening": "Opening balance", "interest": "Interest at effective rate", "cash_interest": "Interest per contract",
             "amortisation": "EIR interest less contract interest", "principal": "Principal", "premium": "Premium", "closing": "Closing balance",
             "benefit_amortisation": "Prepaid written off", "benefit_closing": "Prepaid balance"}
    sch = pd.DataFrame(res["rows"])[[c for c in names if c in res["rows"][0]]].rename(columns=names)
    st.dataframe(money(sch, [c for c in sch.columns if c not in ("No.", "Date")]), width="stretch")
    st.subheader("Financial year summary (1 April to 31 March)")
    fyn = {"fy": "Year", "opening": "Opening", "addition": "Recognised", "interest": "Interest at effective rate", "cash": "Cash paid or received",
           "benefit_amortisation": "Prepaid written off", "closing": "Closing", "current": "Current", "non_current": "Non-current", "check": "Check (should be 0)"}
    fyd = pd.DataFrame(res["fy"])[[c for c in fyn if c in res["fy"][0]]].rename(columns=fyn)
    st.dataframe(money(fyd, [c for c in fyd.columns if c != "Year"]), width="stretch")
    for n in res["notes"]: st.caption(n)
    st.download_button("Download Excel working (live formulas)", workbook.instrument_workbook(res, title, shown, stamp), "financial_instrument_working.xlsx",
                       mime=XLSX, key="ins_x_" + res["kind"])


with tab_i:
    sub_b, sub_c, sub_l = st.tabs(["Borrowings, debentures, preference shares (EIR)", "CCPS: liability and equity", "Loan given below market rate"])
    with sub_b:
        try:
            c1, c2, c3, c4 = st.columns(4)
            kname = c1.selectbox("Instrument", list(KINDS), key="b_kind")
            amt = c2.number_input("Amount (face value)", value=1000000.0, min_value=0.0, key="b_amt")
            cpn = c3.number_input("Coupon, interest or dividend (% p.a.)", value=10.0, min_value=0.0, key="b_cpn")
            term = int(c4.number_input("Term (months)", value=36, min_value=1, key="b_term"))
            c1, c2, c3, c4 = st.columns(4)
            start = c1.date_input("Date of issue or drawdown", date(2026, 4, 1), key="b_start")
            fq = FREQ[c2.selectbox("Interest paid", list(FREQ), key="b_freq")]
            rp = REPAY[c3.selectbox("Repayment of principal", list(REPAY), key="b_rep")]
            prem = c4.number_input("Redemption premium (%)", value=0.0, min_value=0.0, key="b_prem")
            c1, c2, c3 = st.columns(3)
            fee = c1.number_input("Processing fee and issue costs (amount)", value=20000.0, min_value=0.0, key="b_fee")
            feep = c2.number_input("Processing fee (% of amount)", value=0.0, min_value=0.0, key="b_feep")
            ip = c3.number_input("Issue price (% of face value)", value=100.0, min_value=0.01, key="b_ip")
            res = engine.borrowing_eir(amt, cpn, term, start, fq, rp, fee, feep, ip, prem, KINDS[kname])
            show_instrument(res, "Ind AS 109: " + kname + " at amortised cost (effective interest rate)",
                            [("Instrument", kname), ("Amount (face value)", float(amt)), ("Coupon % p.a.", float(cpn)), ("Term (months)", term), ("Date of issue", start),
                             ("Fee and issue costs", float(fee + amt * feep / 100)), ("Issue price %", float(ip)), ("Redemption premium %", float(prem))],
                            [("Net amount recognised", res["initial_carrying"]), ("Fee and issue costs", res["transaction_cost"]), ("Effective interest rate (% p.a.)", res["eir_nominal_pct"]),
                             ("Total interest over the term", res["total_interest"])])
        except ValueError as e:
            st.error(str(e))
    with sub_c:
        try:
            c1, c2, c3, c4 = st.columns(4)
            proceeds = c1.number_input("Issue proceeds (including premium)", value=100000000.0, min_value=0.0, key="c_pro")
            cfv = c2.number_input("Face value the coupon is paid on (0 = proceeds)", value=0.0, min_value=0.0, key="c_fv")
            cpn = c3.number_input("Coupon (% p.a.)", value=0.01, min_value=0.0, format="%.4f", key="c_cpn")
            mkt = c4.number_input("Market rate for similar debt (% p.a.)", value=12.0, min_value=0.0, key="c_mkt")
            c1, c2, c3, c4 = st.columns(4)
            term = int(c1.number_input("Term to conversion (months)", value=36, min_value=1, key="c_term"))
            start = c2.date_input("Date of issue", date(2026, 4, 1), key="c_start")
            fq = FREQ[c3.selectbox("Coupon paid", list(FREQ), key="c_freq")]
            cost = c4.number_input("Issue costs (amount)", value=500000.0, min_value=0.0, key="c_cost")
            c1, c2 = st.columns(2)
            nsh = c1.number_input("Number of shares on conversion (optional)", value=1000000.0, min_value=0.0, key="c_nsh")
            fps = c2.number_input("Face value per share (optional)", value=10.0, min_value=0.0, key="c_fps")
            res = engine.ccps_split(proceeds, cpn, term, mkt, start, cfv or None, fq, cost, nsh or None, fps or None)
            show_instrument(res, "Ind AS 32: CCPS split into liability and equity",
                            [("Issue proceeds", float(proceeds)), ("Coupon % p.a.", float(cpn)), ("Market rate % p.a.", float(mkt)), ("Term (months)", term), ("Date of issue", start),
                             ("Issue costs", float(cost))],
                            [("Liability component", res["liability_component"]), ("Equity component", res["equity_component"]),
                             ("Effective interest rate on liability (% p.a.)", res["eir_nominal_pct"]), ("Total interest over the term", res["total_interest"])])
        except ValueError as e:
            st.error(str(e))
    with sub_l:
        try:
            c1, c2, c3, c4 = st.columns(4)
            amt = c1.number_input("Loan amount", value=10000000.0, min_value=0.0, key="l_amt")
            crate = c2.number_input("Interest rate in the agreement (% p.a.)", value=0.0, min_value=0.0, key="l_cr")
            mrate = c3.number_input("Market rate (% p.a.)", value=10.0, min_value=0.0, key="l_mr")
            term = int(c4.number_input("Term (months)", value=36, min_value=1, key="l_term"))
            c1, c2, c3, c4 = st.columns(4)
            start = c1.date_input("Date of loan", date(2026, 4, 1), key="l_start")
            fq = FREQ[c2.selectbox("Interest received", list(FREQ), key="l_freq")]
            rp = REPAY[c3.selectbox("Repayment of principal", list(REPAY), key="l_rep")]
            bw = OWNERS[c4.selectbox("Borrower", list(OWNERS), key="l_bw")]
            res = engine.concessional_loan(amt, crate, mrate, term, start, fq, rp, bw)
            show_instrument(res, "Ind AS 109: loan given at a below-market rate",
                            [("Loan amount", float(amt)), ("Contract rate % p.a.", float(crate)), ("Market rate % p.a.", float(mrate)), ("Term (months)", term), ("Date of loan", start),
                             ("Borrower", res["difference_treatment"])],
                            [("Fair value on day 1", res["fair_value"]), ("Difference", res["difference"]), ("Interest income rate (% p.a.)", res["eir_nominal_pct"]),
                             ("Total interest income", res["total_interest"])])
        except ValueError as e:
            st.error(str(e))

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
    mode = st.radio("Holdings", HOLD_MODES, horizontal=True, key="hold_mode")
    holdings, txns, share_issues = [], None, []
    cat = st.column_config.SelectboxColumn("category", options=["FVTPL", "FVOCI"])
    try:
        if mode.startswith("Enter"):
            tbl, tkey = table_state("holdings", pd.DataFrame([("RELIANCE", 100.0, 1100.0, "FVTPL", None), ("TCS", 50.0, 3300.0, "FVOCI", 160000.0), ("INFY", 200.0, 1400.0, "FVTPL", None), ("HDFCBANK", 75.0, 1700.0, "FVOCI", None)],
                                                             columns=["symbol", "qty", "avg_cost", "category", "opening_fv"]))
            h = st.data_editor(tbl, num_rows="dynamic", width="stretch", key=tkey, column_config={"category": cat})
            st.session_state["cur_hold"] = h
            st.caption("opening_fv is last year's closing fair value of the holding. Leave it blank for a first-year holding or a purchase during the year; the movement is then taken from cost.")
            holdings = [clean(x) for x in h.dropna(subset=["symbol", "qty", "avg_cost", "category"]).to_dict("records")]
        else:
            tbl, tkey = table_state("transactions", pd.DataFrame([("RELIANCE", date(2026, 4, 5), "BUY", 60.0, 1050.0), ("RELIANCE", date(2026, 8, 10), "BUY", 40.0, 1175.0),
                                                                  ("TCS", date(2026, 5, 2), "BUY", 80.0, 3200.0), ("TCS", date(2026, 11, 3), "SELL", 30.0, 3450.0)],
                                                                 columns=["symbol", "date", "side", "qty", "price"]))
            t = st.data_editor(tbl, num_rows="dynamic", width="stretch", key=tkey,
                               column_config={"date": st.column_config.DateColumn("date"), "side": st.column_config.SelectboxColumn("side", options=["BUY", "SELL"])})
            st.session_state["cur_txn"] = t
            txns = [clean(x) for x in t.dropna(subset=["symbol", "date", "side", "qty", "price"]).to_dict("records")]
            for x in txns: x["date"] = pd.to_datetime(x["date"]).date()
            share_issues += validation.validate_txns(txns, ye_s)
            txns = [x for x in txns if x["date"] <= ye_s]
            w = engine.weighted_avg_cost(txns)
            syms = sorted(k for k, v in w.items() if v["qty"] > 1e-9)
            saved_cls = st.session_state.get("df_classification")
            kept = {r["symbol"]: r for r in saved_cls.to_dict("records")} if saved_cls is not None else {}
            cls_default = pd.DataFrame({"symbol": syms, "category": [kept.get(x, {}).get("category") or "FVTPL" for x in syms],
                                        "opening_fv": [kept.get(x, {}).get("opening_fv") for x in syms]})
            cl = st.data_editor(cls_default, width="stretch", key=f"cls{st.session_state.get('ver_classification', 0)}_{'_'.join(syms)}", disabled=["symbol"], column_config={"category": cat})
            st.session_state["cur_cls"] = cl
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


# ---------------------------------------------------------- save and load (sidebar)
with side:
    st.divider()
    st.subheader("Save and load inputs")
    st.caption("Saves everything you typed in all tabs as one ZIP of CSV files (open them in Excel if you like). Load it later to carry on. Price files are not saved: upload them again.")
    st.download_button("Save all inputs (ZIP)", inputs_zip(), f"ind_as_inputs_{date.today():%Y-%m-%d}.zip", mime="application/zip", key="save_inputs")
    n = st.session_state.get("ld_ver", 0)
    st.file_uploader("Load saved inputs (ZIP or CSV files)", type=["zip", "csv"], accept_multiple_files=True, key=f"ld_files{n}", on_change=_apply_inputs)
    msg = st.session_state.get("ld_msg")
    if msg:
        done, notes, errors = msg
        if done: st.success("Loaded: " + ", ".join(done))
        for x in notes: st.warning(x)
        for x in errors: st.error(x)
