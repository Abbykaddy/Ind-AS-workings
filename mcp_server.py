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
