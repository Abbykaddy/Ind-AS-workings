"""Builds ind-as-workings.mcpb from the ONE engine.py and mcp_server.py in this folder, so the bundle can never drift from the app.
Usage: python build_mcpb.py --author "Your Name"      (output: ind-as-workings.mcpb next to this file)"""
import argparse, json, os, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = [("lease_summary", "Ind AS 116 lease liability, ROU asset and year-end balances for one lease"),
         ("lease_exemption_check", "Ind AS 116 short-term and low-value recognition exemption check"),
         ("ecl_provision", "Expected credit loss using a provision matrix"),
         ("deposit_fair_value", "Ind AS 109 refundable deposit fair value, prepaid rent and schedule"),
         ("weighted_average_cost", "Weighted average cost and realised gain per share from purchase and sale transactions"),
         ("portfolio_valuation", "Year-end market valuation of shares from bhav copy text"),
         ("borrowing_at_eir", "Ind AS 109 amortised cost at the effective interest rate: borrowing with processing fee, debentures, redeemable preference shares"),
         ("ccps_liability_equity_split", "Ind AS 32 split of CCPS into liability and equity with the liability schedule and conversion entry"),
         ("below_market_loan_given", "Ind AS 109 loan given below market rate: fair value, day-1 difference by borrower type, interest income schedule")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--author", default="Your name")
    ap.add_argument("--version", default="1.2.0")
    a = ap.parse_args()
    if a.author == "Your name":
        print('Warning: pass --author "Your Name" before you submit.')
    manifest = {
        "manifest_version": "0.4", "name": "ind-as-workings", "display_name": "Ind AS Workings", "version": a.version,
        "description": "Exact Ind AS 116 lease, Ind AS 109 deposit, ECL, financial instrument (EIR, CCPS, below-market loans) and share valuation calculations that Claude can call as tools.",
        "long_description": "Ask Claude in plain language, for example: what is the lease liability for a 36 month lease at 100,000 a month with 9% IBR? "
                            "The numbers come from tested Python code and Claude only explains them. All calculations run on your computer and no data is sent anywhere by this extension.",
        "author": {"name": a.author},
        "server": {"type": "uv", "entry_point": "src/server.py",
                   "mcp_config": {"command": "uv", "args": ["run", "--directory", "${__dirname}", "src/server.py"]}},
        "tools": [{"name": n, "description": d} for n, d in TOOLS],
        "compatibility": {"platforms": ["darwin", "linux", "win32"], "runtimes": {"python": ">=3.10"}},
        "keywords": ["ind as", "accounting", "lease", "ecl", "india"], "license": "MIT"}
    first, rest = open(os.path.join(HERE, "mcp_server.py"), encoding="utf-8").read().split("\n", 1)
    server = first + "\nimport os, sys\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\n" + rest
    pyproject = ('[project]\nname = "ind-as-workings"\nversion = "%s"\ndescription = "Ind AS 116, 109 and ECL workings as MCP tools"\n'
                 'requires-python = ">=3.10"\ndependencies = [\n    "mcp>=1.2,<2",\n]\n' % a.version)
    out = os.path.join(HERE, "ind-as-workings.mcpb")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("pyproject.toml", pyproject)
        z.write(os.path.join(HERE, "engine.py"), "src/engine.py")
        z.writestr("src/server.py", server)
    print("Built", out)


if __name__ == "__main__":
    main()
