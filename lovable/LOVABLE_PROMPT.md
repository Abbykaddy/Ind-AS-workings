# Lovable prompt for the Ind AS Workings front end

How to use: open lovable.dev, create a new project, paste everything under the line into the chat.
Before that, deploy the API (DEPLOY.md) and keep two things ready: the API address (for example
https://ind-as-api.onrender.com) and a key. Use the **viewer** key while testing; the **preparer** key if the
team should add leases, holdings and prices. Never paste the admin key into the front end.
After Lovable publishes, copy its address into the API setting INDAS_CORS_ORIGINS (see DEPLOY.md).

---

Build a clean, professional web app called "Ind AS Workings" for a finance team in India. It is only a front end:
all accounting calculations are done by an existing REST API, so never calculate anything in the browser.

SETTINGS (first screen if missing, stored in localStorage): API base URL, API key, "Prepared by" name. Send header
`X-API-Key: <key>` and `X-User: <Prepared by>` on every request. Show a red banner if GET {base}/health fails.
Show the role the key has by trying a harmless call and reading 401/403 responses; if a button needs a higher role,
show the API's error text instead of failing silently.

PAGES (left sidebar):
1. Leases: table from GET /leases (columns: id, entity, name, start, term, pay, esc, ibr). Form to add a lease via POST /leases
   with fields entity, name, start (date), term (months), pay, esc (% escalation per year), ibr (% p.a.), timing (r = in arrears,
   a = in advance), optional modification (mod_month, new_pay, ext, new_ibr) and optional termination (term_month,
   term_type f = full / p = partial, scope %, term_pay). Row actions: "Schedule" opens GET /leases/{id}/schedule in a
   table (month, date, opening liability, interest, payment, closing liability, ROU depreciation); "Delete" calls
   DELETE /leases/{id} after a confirmation dialog.
   "Year-end roll-forward": date picker, optional entity filter, calls GET /leases/rollforward/{date} and shows the result table with totals.
2. Quick calculators (do not save anything): "Lease" (POST /leases/calculate with the same lease fields), "ECL" (POST /ecl/calculate with
   {buckets:[{bucket, gross, rate_pct}], fli_pct, opening_provision}; editable bucket table), "Deposit" (POST /deposit/calculate with
   {amount, years, market_rate_pct}). Show every returned number in tables, with Indian number grouping (12,34,567.89).
3. Investments: table of holdings (GET /holdings), form to add a holding
   (POST /holdings: entity, symbol, qty, avg_cost, category FVTPL or FVOCI), file upload of a bhav copy CSV with a date picker
   (POST /prices/bhav?price_date=YYYY-MM-DD, multipart field "file"), and a valuation date picker calling GET /valuation/{date}
   showing market value, FVTPL movement to profit and loss, FVOCI movement to OCI, and a list of symbols with a missing price.
4. Audit log (only works with an admin key): GET /audit?limit=100 as a table (time, user, action, detail). Show a friendly
   message for 403.

STYLE: white background, one accent colour (deep teal), compact tables with sticky header, right-aligned numbers, no emojis,
loading skeletons, clear error toasts that show the API's `detail` message. Mobile friendly.
Add a footer on every page: "Figures are calculated by the Ind AS Workings API. Review and approval by a qualified accountant is required."

Do not add login, payments or a database in Lovable; the API owns all data. Keep the code in a few simple files.
