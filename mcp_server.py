"""MCP server: lets an LLM call the exact Ind AS calculations as tools. Run: python mcp_server.py"""
from datetime import date
from mcp.server.fastmcp import FastMCP
import engine

mcp = FastMCP("ind-as-workings")


@mcp.tool()
def lease_summary(start_date: str, term_months: int, monthly_payment: float, ibr_pct: float, year_end: str,
                  annual_escalation_pct: float = 0, payment_at_start_of_month: bool = False) -> dict:
    """Ind AS 116 lease liability, ROU asset and year-end balances. Dates are YYYY-MM-DD."""
    L = dict(name="lease", start=date.fromisoformat(start_date), term=term_months, pay=monthly_payment, ibr=ibr_pct,
             esc=annual_escalation_pct, timing="a" if payment_at_start_of_month else "r")
    r = engine.lease_engine(L)
    rf = engine.roll_forward([r], date.fromisoformat(year_end))
    return {"initial_lease_liability_and_rou": round(r["init"], 2), "year_roll_forward": rf[0] if rf else "Lease starts after year-end"}


@mcp.tool()
def ecl_provision(buckets: list[dict], forward_looking_uplift_pct: float = 0, opening_provision: float = 0) -> dict:
    """Provision matrix. Each bucket: {"bucket": str, "gross": number, "rate_pct": number}."""
    r = engine.ecl(buckets, forward_looking_uplift_pct, opening_provision)
    return {"closing_provision": round(r["closing_provision"], 2), "pl_charge_or_reversal": round(r["pl_charge"], 2), "rows": r["rows"]}


@mcp.tool()
def deposit_fair_value(amount: float, years: int, market_rate_pct: float) -> dict:
    """Ind AS 109 refundable deposit: fair value, prepaid rent and yearly schedule."""
    return engine.deposit(amount, years, market_rate_pct)


def _slim(r):
    """Key figures first, then the schedule rows with dates as text and amounts rounded to paise."""
    out = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k not in ("rows", "fy", "journal", "conversion_journal", "period_rate", "coupon_rate_period")}
    fix = lambda rows: [{k: (v.isoformat() if isinstance(v, date) else round(v, 2) if isinstance(v, float) else v) for k, v in x.items()} for x in rows]
    out["journal_day1"] = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in j.items()} for j in r["journal"]]
    if "conversion_journal" in r: out["journal_on_conversion"] = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in j.items()} for j in r["conversion_journal"]]
    out["financial_year_summary"], out["schedule"] = fix(r["fy"]), fix(r["rows"])
    return out


@mcp.tool()
def borrowing_at_eir(principal: float, coupon_pct: float, term_months: int, start_date: str, payment_frequency_months: int = 12,
                     repayment: str = "bullet", processing_fee: float = 0, processing_fee_pct: float = 0, issue_price_pct: float = 100,
                     redemption_premium_pct: float = 0, kind: str = "borrowing") -> dict:
    """Ind AS 109 amortised cost at the effective interest rate for a borrowing with a processing fee, redeemable debentures or redeemable
    preference shares. kind: borrowing, debenture or preference_shares. repayment: bullet, equal_principal or emi. Frequency 1, 3, 6 or 12 months."""
    return _slim(engine.borrowing_eir(principal, coupon_pct, term_months, date.fromisoformat(start_date), payment_frequency_months, repayment,
                                      processing_fee, processing_fee_pct, issue_price_pct, redemption_premium_pct, kind))


@mcp.tool()
def ccps_liability_equity_split(proceeds: float, coupon_pct: float, term_months: int, market_rate_pct: float, start_date: str,
                                face_value: float | None = None, payment_frequency_months: int = 12, transaction_cost: float = 0,
                                number_of_shares: float | None = None, face_value_per_share: float | None = None) -> dict:
    """Ind AS 32 split of compulsorily convertible preference shares with a mandatory coupon into a liability (present value of coupons at the
    market rate for a similar non-convertible instrument) and an equity component, with the liability schedule and the conversion entry."""
    return _slim(engine.ccps_split(proceeds, coupon_pct, term_months, market_rate_pct, date.fromisoformat(start_date), face_value,
                                   payment_frequency_months, transaction_cost, number_of_shares, face_value_per_share))


@mcp.tool()
def below_market_loan_given(amount: float, contract_rate_pct: float, market_rate_pct: float, term_months: int, start_date: str,
                            payment_frequency_months: int = 12, repayment: str = "bullet", borrower: str = "subsidiary") -> dict:
    """Ind AS 109 loan given below the market rate: fair value, day-1 difference and interest income at the market rate.
    borrower: subsidiary (deemed investment), employee (prepaid benefit), other_prepaid (prepaid expense) or other_expense (loss on day 1)."""
    return _slim(engine.concessional_loan(amount, contract_rate_pct, market_rate_pct, term_months, date.fromisoformat(start_date),
                                          payment_frequency_months, repayment, borrower))


@mcp.tool()
def weighted_average_cost(transactions: list[dict]) -> dict:
    """Moving weighted average cost per symbol. Each transaction: {"symbol", "date" (YYYY-MM-DD), "side": "BUY" or "SELL", "qty", "price"}.
    Returns quantity held, average cost, cost held and realised gain on sales per symbol."""
    return engine.weighted_avg_cost(transactions)


@mcp.tool()
def lease_exemption_check(term_months: int, asset_value_when_new: float | None = None, low_value_threshold: float | None = None,
                          has_purchase_option: bool = False) -> dict:
    """Ind AS 116 recognition exemptions. Short-term: 12 months or less and no purchase option. Low-value: you supply the threshold; the standard gives no rupee figure."""
    return {"exemption_available": engine.lease_exemption_check(term_months, asset_value_when_new, low_value_threshold, has_purchase_option)}


@mcp.tool()
def portfolio_valuation(holdings: list[dict], bhav_csv_text: str) -> dict:
    """Each holding: {"symbol", "qty", "avg_cost", "category": "FVTPL" or "FVOCI", "opening_fv" (optional)}. bhav_csv_text is the CSV content."""
    return engine.value_portfolio(holdings, engine.parse_bhav(bhav_csv_text))


if __name__ == "__main__":
    mcp.run()
