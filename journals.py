"""Journal entries and Word working notes. Pure functions plus a python-docx writer.
An entry is {"title": str, "lines": [(account, debit, credit)]}. Debits always equal credits."""
import io
from datetime import datetime

EPS = 0.005


def _e(title, *lines):
    lines = [(a, round(d, 2), round(c, 2)) for a, d, c in lines if abs(d) > EPS or abs(c) > EPS]
    return {"title": title, "lines": lines} if lines else None


def _clean(entries):
    return [e for e in entries if e]


# ------------------------------------------------------------- Ind AS 116
def lease_journals(rf):
    """rf: one row of engine.roll_forward (a single lease for the year)."""
    n = rf["lease"]
    out = [
        _e(f"{n}: initial recognition", ("Right-of-use asset", rf["additions"], 0), ("Lease liability", 0, rf["additions"])),
        _e(f"{n}: remeasurement on modification", ("Right-of-use asset", max(rf["modification"], 0), max(-rf["modification"], 0)),
           ("Lease liability", max(-rf["modification"], 0), max(rf["modification"], 0))),
        _e(f"{n}: interest on lease liability", ("Finance cost (P&L)", rf["interest"], 0), ("Lease liability", 0, rf["interest"])),
        _e(f"{n}: lease payments", ("Lease liability", rf["payments"], 0), ("Bank", 0, rf["payments"])),
        _e(f"{n}: depreciation of right-of-use asset", ("Depreciation (P&L)", rf["rou_depreciation"], 0),
           ("Right-of-use asset (accumulated depreciation)", 0, rf["rou_depreciation"])),
    ]
    tl, gl = -rf["termination"], rf["termination_gain_loss"]
    if abs(tl) > EPS or abs(rf["termination_rou"]) > EPS:
        out.append(_e(f"{n}: termination (Ind AS 116.46(a))", ("Lease liability", tl, 0),
                      ("Right-of-use asset", 0, rf["termination_rou"]), ("Bank (termination payment)", 0, rf["termination_payment"]),
                      ("Loss on termination (P&L)", max(-gl, 0), 0), ("Gain on termination (P&L)", 0, max(gl, 0))))
    return _clean(out)


def exempt_journals(ex):
    """ex: dict from engine.exempt_year_expense."""
    return _clean([_e(f"{ex['lease']}: exempt lease (short-term or low-value), straight-line expense",
                      ("Rent expense (P&L)", ex["expense"], 0), ("Bank", 0, ex["paid"]),
                      ("Prepaid rent", max(ex["paid"] - ex["expense"], 0), 0),
                      ("Accrued rent", 0, max(ex["expense"] - ex["paid"], 0)))])


# ------------------------------------------------------------------- ECL
def ecl_journals(r):
    d = r["pl_charge"]
    if d >= 0:
        return _clean([_e("Expected credit loss: increase in provision", ("Impairment loss on receivables (P&L)", d, 0), ("Loss allowance for ECL", 0, d))])
    return _clean([_e("Expected credit loss: reversal of provision", ("Loss allowance for ECL", -d, 0), ("Impairment reversal (P&L)", 0, -d))])


# ---------------------------------------------------------------- deposit
def deposit_journals(amount, dp):
    out = [_e("Deposit paid: initial recognition at fair value (Ind AS 109)", ("Security deposit (financial asset, amortised cost)", dp["fair_value"], 0),
              ("Prepaid rent", dp["prepaid_rent"], 0), ("Bank", 0, amount))]
    for s in dp["schedule"]:
        out.append(_e(f"Year {s['year']}: unwinding of discount", ("Security deposit", s["interest"], 0), ("Interest income (P&L)", 0, s["interest"])))
        out.append(_e(f"Year {s['year']}: amortisation of prepaid rent", ("Rent expense (P&L)", s["rent_expense"], 0), ("Prepaid rent", 0, s["rent_expense"])))
    return _clean(out)


# ------------------------------------------------------------ investments
def investment_journals(v):
    a, b = v["fvtpl_movement_pl"], v["fvoci_movement_oci"]
    return _clean([
        _e("FVTPL equity shares: fair value movement for the year", ("Investments at FVTPL", max(a, 0), max(-a, 0)),
           ("Fair value gain (P&L)", 0, max(a, 0)), ("Fair value loss (P&L)", max(-a, 0), 0)),
        _e("FVOCI equity shares: fair value movement for the year", ("Investments at FVOCI", max(b, 0), max(-b, 0)),
           ("FVOCI equity reserve (OCI)", max(-b, 0), max(b, 0))),
    ])


# ------------------------------------------------------------------ Word
def to_docx(title, sections, prepared_by="", assumptions=None, notes=None, tables=None):
    """sections: list of (heading, [entries]). assumptions: dict of input name to value.
    tables: optional list of (heading, [(label, amount)]) for disclosure workings. Returns .docx bytes."""
    from docx import Document
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    doc.add_heading(title, 0)
    doc.add_paragraph(f"Prepared by: {prepared_by or '(not entered)'}\nGenerated: {datetime.now():%d %b %Y %H:%M}\n"
                      "Draft for review. Post only after the preparer and reviewer have checked the workings.")
    if assumptions:
        doc.add_heading("Inputs and assumptions", 1)
        t = doc.add_table(rows=0, cols=2); t.style = "Light Grid Accent 1"
        for k, v in assumptions.items():
            c = t.add_row().cells; c[0].text, c[1].text = str(k), str(v)
    for heading, entries in sections:
        doc.add_heading(heading, 1)
        if not entries:
            doc.add_paragraph("No entry for this period.")
        for e in entries:
            doc.add_paragraph().add_run(e["title"]).bold = True
            t = doc.add_table(rows=1, cols=3); t.style = "Light List Accent 1"
            for c, h in zip(t.rows[0].cells, ("Account", "Debit", "Credit")): c.text = h
            td = tc = 0.0
            for a, d, c in e["lines"]:
                r = t.add_row().cells
                r[0].text = ("    " if c and not d else "") + a
                r[1].text, r[2].text = (f"{d:,.2f}" if d else ""), (f"{c:,.2f}" if c else "")
                td, tc = td + d, tc + c
            r = t.add_row().cells; r[0].text, r[1].text, r[2].text = "Total", f"{td:,.2f}", f"{tc:,.2f}"
            for row in t.rows:
                for c in row.cells[1:]: c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
            doc.add_paragraph()
    for heading, rows in tables or []:
        doc.add_heading(heading, 1)
        t = doc.add_table(rows=0, cols=2); t.style = "Light Grid Accent 1"
        for label, amt in rows:
            c = t.add_row().cells; c[0].text = str(label); c[1].text = amt if isinstance(amt, str) else f"{amt:,.2f}"
            c[1].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        doc.add_paragraph()
    for n in notes or []:
        doc.add_paragraph(n, style="List Bullet")
    buf = io.BytesIO(); doc.save(buf)
    return buf.getvalue()


# ------------------------------------------------------ disclosure workings
def lease_disclosure(rf_rows, maturity, exempt_rows=()):
    """Figures for the Ind AS 116 notes, drawn from the roll-forward. Wording is left to the preparer."""
    s = lambda k: sum(r[k] for r in rf_rows)
    t = [("Lease liability: opening", s("opening")), ("Additions", s("additions")), ("Modification", s("modification")), ("Termination", s("termination")),
         ("Interest expense", s("interest")), ("Payments", -s("payments")), ("Lease liability: closing", s("closing")),
         ("   of which current", s("current")), ("   of which non-current", s("non_current")),
         ("Depreciation of right-of-use assets", s("rou_depreciation")), ("Right-of-use assets: closing carrying amount", s("rou_closing")),
         ("Gain or (loss) on termination", s("termination_gain_loss")), ("Total cash outflow for leases (payments plus termination payments)", s("payments") + s("termination_payment"))]
    if exempt_rows: t.append(("Expense on short-term and low-value leases", sum(x["expense"] for x in exempt_rows)))
    m = [("Within one year", maturity["within_1_year"]), ("One to five years", maturity["1_to_5_years"]), ("More than five years", maturity["over_5_years"]),
         ("Total undiscounted lease payments", maturity["total_undiscounted"])]
    return [("Ind AS 116 disclosure working: movements", t), ("Ind AS 116 disclosure working: maturity analysis (undiscounted)", m)]


def ecl_disclosure(r, opening):
    return [("Ind AS 109 / 107 disclosure working: loss allowance movement",
             [("Opening loss allowance", opening), ("Charge or (reversal) to P&L", r["pl_charge"]), ("Closing loss allowance", r["closing_provision"]),
              ("Gross receivables", r["gross"]), ("Closing allowance as % of gross", f"{(r['closing_provision'] / r['gross'] * 100 if r['gross'] else 0):.2f}%")])]


def investment_disclosure(v):
    return [("Ind AS 107 disclosure working: equity investments at fair value",
             [("Total fair value", v["total_market_value"]), ("Total cost", v["total_cost"]), ("FVTPL: movement recognised in P&L", v["fvtpl_movement_pl"]),
              ("FVOCI: movement recognised in OCI", v["fvoci_movement_oci"]), ("FVOCI: cumulative reserve since cost", v["fvoci_gain_to_oci"])])]
