# Ind AS Workings Suite

Python project with a Streamlit app (offline desktop use), a FastAPI + SQLite backend, a redaction tool and an MCP server, all sharing one calculation engine.

## Quick start (offline desktop app)
    run_app.bat                    (Windows; or: pip install -r requirements.txt, then streamlit run streamlit_app.py)
Tabs: Leases (modifications, terminations, short-term and low-value exemptions), ECL, Deposits, Share valuation (weighted average cost, last available price, opening fair value), Redaction.
Every calculation tab downloads:
- **Excel working with live formulas** (`workbook.py`). Blue cells are inputs, black cells are formulas, and an Audit trail sheet records who prepared it and when. For leases with a modification or partial termination, the engine's payments, rates and derecognition amounts are blue inputs and everything built on them is still a formula.
- **Word journal entries** (`journals.py`) with the inputs and assumptions, ready for review.
Fill in "Prepared by" in the sidebar so it is recorded on both.

## Build the EXE (Windows)
    build_exe.bat                  -> dist\IndAS_Workings.exe
`build_exe.bat` creates a clean virtual environment, builds, then runs `IndAS_Workings.exe --selftest` and stops with a message if anything is wrong. It needs Python 3.10 to 3.13 (3.12 recommended) and writes `build_exe.log`. `run_app.bat` starts the app from source without building an EXE.

**What was tested:** the same PyInstaller command was run on Linux in a clean environment. That found and fixed two real problems (a `pkg_resources` start-up crash and a first-run e-mail prompt that freezes the console). The resulting binary passed `--selftest`, started on a free port, answered the health check and ran all tabs with no error. **What was not tested:** the Windows EXE itself (it cannot be built outside Windows). If the Windows build fails, send `build_exe.log`. The EXE is large (about 230 MB) and the first start takes 20 to 60 seconds because it unpacks itself.

## Redaction with sterilisation
`redaction.py` deletes the sensitive text (your terms plus PAN, Aadhaar, GSTIN, IFSC, e-mail, mobile and account patterns), then rebuilds the PDF from page images only, so no text layer remains. Pattern matching can miss things (names in images, unusual formats), so always review the output.

## MCP server
    python mcp_server.py
Tools: `lease_summary`, `lease_exemption_check`, `ecl_provision`, `deposit_fair_value`, `weighted_average_cost`, `portfolio_valuation`. Add it to Claude Desktop under mcpServers with command `python` and args `["full\\path\\to\\mcp_server.py"]`. To rebuild the Claude Desktop bundle from this one engine.py: `python build_mcpb.py --author "Your Name"` (writes `ind-as-workings.mcpb`).

## API backend
FastAPI + SQLite backend for the web app. The calculation logic lives in `engine.py`
(pure Python, no web or database code) and is a port of the logic in the web page.

## Run
    pip install -r requirements.txt
    python -m pytest -q            # 26 tests (the Excel formula test needs LibreOffice and is skipped without it); the lease engine matches the web page (initial liability 3,336,163)
    uvicorn main:app --reload      # then open http://127.0.0.1:8000/docs

Optional: set `INDAS_API_KEY` to require an `X-API-Key` header. Send `X-User: your name` so the audit log records who ran what.
`INDAS_DB` sets the SQLite file path (default `indas.db`).

## Endpoints
| Method and path | Purpose |
|---|---|
| POST /leases, GET /leases, DELETE /leases/{id} | Lease register |
| GET /leases/{id}/schedule | Month-wise schedule with modification and termination |
| GET /leases/rollforward/{YYYY-MM-DD} | Year roll-forward, current / non-current split |
| POST /leases/calculate | Calculate without saving |
| POST /ecl/calculate | Provision matrix |
| POST /deposit/calculate | Ind AS 109 deposit |
| POST /instruments/borrowing | Borrowing with processing fee, redeemable debentures or preference shares at amortised cost (EIR) |
| POST /instruments/ccps | CCPS split into liability and equity (Ind AS 32) |
| POST /instruments/loan-given | Loan given below market rate (Ind AS 109) |
| POST /holdings, POST /prices/bhav, GET /valuation/{date} | Share valuation (last available price on or before the date) |
| GET /audit | Audit trail of every calculation and change |

## How it connects to the rest of your capstone
- **Web app / Lovable:** call these endpoints with fetch(). Deploy the API (Render, Railway) and enable CORS for your front-end domain.
- **MCP / MCPB:** wrap each endpoint as a tool (`lease_schedule`, `ecl_calculate`, `portfolio_valuation`).
- **Streamlit:** `requests.get(...)` to the same endpoints.
- **Supabase:** done. Set `DATABASE_URL` to a Supabase (Postgres) connection string; `db.py` then uses Postgres with the same tables (`supabase/schema.sql` adds row-level security and an append-only audit log). Roles are set with `INDAS_API_KEY` (admin), `INDAS_PREPARER_KEY` and `INDAS_VIEWER_KEY`.
- **Lovable:** `lovable/LOVABLE_PROMPT.md` is a ready prompt for a front end that only calls this API.
- **GitHub:** `.github/workflows/ci.yml` runs the whole test suite, including a real Postgres, on every push.

## Validation, reconciliation and sign-off
`validation.py` holds plain rules (no LLM): missing dates, negative balances, impossible rates, a modification or termination month outside the term, duplicate leases, missing prices, stale prices, sales larger than the holding. Each tab shows errors and warnings at the top. Leases with errors are left out of the workings until fixed.
Each tab also has an optional "Reconcile to the ledger" box. A difference becomes an error.
In the sidebar, name a reviewer and tick "Validation reviewed and approved". Excel and Word outputs are stamped "Reviewed and approved by ..." only when a reviewer is named and the tab has no open errors. Otherwise they are stamped DRAFT.
The Word file also has disclosure workings (lease movements and maturity analysis, ECL allowance movement, fair value by category). The wording of the notes is yours to write.

## Web extractor (NSE/BSE bhav copy and RBI rates)
`extractor.py` downloads the day's bhav copy (NSE first, then BSE), steps back over weekends and holidays, validates it and hands plain prices to the engine. In the app: Share valuation tab, "Download the bhav copy". It can also read the RBI policy rates from the RBI home page (Deposits tab) as reference points. **Tested against a local mock server only**; the sandbox that built this cannot reach NSE, BSE or RBI. Exchanges change URLs and may block scripted downloads, so manual upload always remains available. The BSE address is an unverified guess. G-Sec yields are not fetched (no verified free source).

## Offline drafting of disclosure wording
`local_llm.py` asks a local model (Ollama, for example `llama3.2`) to reword figures that the engine already calculated. Install Ollama, run `ollama pull llama3.2`, then use "Draft the disclosure wording" under the downloads in the Leases, ECL and Share valuation tabs. Safeguards: only localhost is accepted, the prompt contains only your figures, and any draft containing a number that is not in your figures is rejected and replaced by a standard template. Without Ollama the template is used. Tested with a mock Ollama server, not with a real model.

## Claude skill
`skill/ind-as-workings/SKILL.md` teaches Claude the method and tells it to use the MCP tools for every number. Install it from the card Claude showed, or upload the folder under Settings, Capabilities, Skills.

## Deployment
`DEPLOY.md` explains how to put the API on GitHub and Render and connect it to a web front end. Files: `Dockerfile`, `render.yaml`, `requirements-api.txt`, `check_deployment.py`. The free Render plan is for demos only: it forgets saved data when it restarts.

## Reminders
`apps_script/` has the Google Sheet reminders. See `apps_script/README.md`.

## Save and load inputs (Streamlit)
The sidebar has **Save all inputs (ZIP)** and **Load saved inputs (ZIP or CSV files)**. The ZIP holds `settings.csv` (key,value for the sidebar, deposit and financial instrument inputs and the holdings mode) plus `leases.csv`, `ecl.csv`, `holdings.csv`, `transactions.csv` and `classification.csv` for the tables that have rows. Files are UTF-8 with a BOM so Excel opens them. On load, the file type is detected from its columns, headers are case-insensitive, numbers may contain commas, dates may be ISO or day-first, and errors name the file. Price files and ledger text boxes are not saved. Covered by tests in `tests/test_instruments.py`.

## Excel check against the engine
`tests/test_workbook.py` opens each generated workbook in LibreOffice, recalculates every formula and compares the results with the engine. Do the same by hand against your own Excel working before relying on the numbers.

## Financial instruments (Ind AS 109 and Ind AS 32)
Three workings in `engine.py`, shown on the web page under Financial instruments, in the Streamlit tab of the same name (with an Excel download that has live formulas) and as MCP tools.
- **Borrowing, debentures, redeemable preference shares:** net amount recognised = issue price less processing fee and issue costs. The effective interest rate is the rate at which the present value of all cash flows equals that amount. Bullet, equal principal or EMI repayment, yearly to monthly payments, optional redemption premium and issue discount. Preference shares with mandatory redemption are a liability and the dividend is finance cost.
- **CCPS:** liability = present value of the mandatory coupons at the market rate for a similar non-convertible instrument. Equity = proceeds less liability. Issue costs are shared in proportion. Entry on conversion included.
- **Loans given below market rate:** fair value = present value of the contract cash flows at the market rate. The day-1 difference goes to investment in subsidiary, prepaid employee benefit, prepaid expense or profit and loss, depending on the borrower.
- Each working gives the day-1 entry, a period schedule, and a financial-year summary (1 April to 31 March) with the current and non-current split. The year-end balance accrues interest for the part-period by days. A Check column proves that two independent methods agree.
- Rates are nominal % p.a. and the rate per period is the rate times months in the period divided by 12. Payment dates fall on the same day of the month as the start date.
- Not covered: ECL on the loan (use the ECL working), modifications or early repayment, floating rates, foreign currency, the holder's side of debentures and preference shares, tax effects, and CCPS with discretionary coupons or a variable number of shares.

## Known limits
- Opening fair value assumes no purchases or sales of that holding during the year. If there were, adjust the opening figure or review the movement manually.
- Initial direct costs, restoration costs and lease incentives are not in the lease journals.
- The low-value exemption is chosen by you; the standard gives no rupee threshold.
- The API does not yet expose weighted average cost, exemptions or the Word and Excel exports.
- The free Render and Supabase plans are for demos and the capstone, not for real client data.

## Future improvements (after the capstone)
- **Monthly automation with n8n:** a scheduled workflow that calls the API (lease roll-forward and share valuation) and e-mails a summary to the finance head. It needs the API deployed on a host that keeps data. Not part of this submission.


## Built-in web page
Start the API and open `/app` (for example http://localhost:8000/app or your Render address plus `/app`). It lists and adds leases, shows schedules and the year-end roll-forward, runs the lease, ECL and deposit calculators, handles holdings, bhav uploads and valuation, and shows the audit log with an admin key. It only displays what the API calculates.
