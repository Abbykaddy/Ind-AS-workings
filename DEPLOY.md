# Deploying the Ind AS API (GitHub and Render)

This puts the API online so a web front end can call it. About 20 minutes, free.

## Read this first: what the free plan can and cannot do
- **Good for a demo.** The API loads sample (DEMO) leases and prices every time it starts, so the check script and a front end always have something to calculate.
- **Not for real client data.** Render's free plan sleeps after 15 minutes without traffic, takes about a minute to wake up, and **deletes anything saved in the local database every time it restarts**. Anything you add through the API is lost. Keep real client data on your own computer (the Streamlit app and the Claude extension), which fits the project's privacy principle.
- To keep data permanently, connect a Supabase database (Part 2 below). With `DATABASE_URL` set, nothing is lost on restart.

## Step 1: put the code on GitHub
1. Extract the zip. Open the `ind_as_api` folder inside it.
2. On github.com, create a **private** repository, for example `ind-as-api`.
3. Click "uploading an existing file" and drag in **the files inside `ind_as_api`** (not the folder itself), so `Dockerfile` and `render.yaml` sit at the top level of the repository. Commit.

## Step 2: deploy on Render
1. Sign up at render.com with your GitHub account.
2. New, then **Blueprint**, then choose your repository. Render reads `render.yaml` and shows one web service, `ind-as-api`, on the Free plan. Click Apply.
3. Wait for the first build (a few minutes) until the service shows Live.
4. Open the service, then **Environment**, and copy the value of `INDAS_API_KEY`. Render generated it. Treat it like a password: do not put it in GitHub, e-mails or screenshots.
5. Copy the service address from the top of the page, for example `https://ind-as-api.onrender.com`. Yours may have a different name or a suffix.

## Step 3: test it
In a command prompt in the project folder:

    python check_deployment.py https://YOUR-SERVICE.onrender.com YOUR_KEY

The first call can take about a minute while the service wakes. You should see five PASS lines. If one fails, send me the output.
You can also open `https://YOUR-SERVICE.onrender.com/docs` in a browser to see the endpoints.

## Settings you can change on Render (Environment tab)
| Setting | What it does |
| --- | --- |
| `INDAS_API_KEY` | The password callers must send in the `X-API-Key` header. |
| `INDAS_REQUIRE_KEY` | `1` means the API refuses to start without a key. Leave it on. |
| `INDAS_SEED` | `demo` loads sample data at start. Delete it to start empty. |
| `INDAS_PREPARER_KEY` / `INDAS_VIEWER_KEY` | Optional extra keys. **Viewer** can read and run calculators. **Preparer** can also add leases, holdings and prices. Only the admin key (`INDAS_API_KEY`) can delete or read the audit log. Give your front end the lowest key that does the job. |
| `DATABASE_URL` | Supabase (Postgres) connection string. Leave unset to use the temporary built-in database. |
| `INDAS_CORS_ORIGINS` | Add your web front end's address (for example your Lovable site) so browsers may call the API. Comma-separated. |

## Part 2: keep data permanently with Supabase (free)
1. Sign up at supabase.com and create a project. Choose a region near you (for example Mumbai) and set a database password; save it.
2. In the project, open **SQL Editor**, paste the contents of `supabase/schema.sql` and click Run. This creates the tables, switches on row-level security (so nobody can read the data through Supabase's public endpoint) and makes the audit log append-only.
3. Open **Connect** (top of the project page) and copy the **Session pooler** connection string, which looks like `postgresql://postgres.xxxx:[YOUR-PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:5432/postgres`. Replace `[YOUR-PASSWORD]` with your password. Use the session pooler string: Supabase's direct address is IPv6-only unless you buy an add-on, and the session pooler works over IPv4 (Supabase connection docs; Render users report the same IPv6 problem).
4. On Render, open the service, **Environment**, set `DATABASE_URL` to that string, delete `INDAS_SEED` (otherwise demo rows are added to your real database), and save. The service restarts.
5. Run `python check_deployment.py` again. Add a lease through `/docs`, restart the service from Render, and confirm the lease is still there.
Do not put real client data in a free shared database without your own risk review. Supabase may pause free projects after a period of inactivity; check their current free-plan terms and open the dashboard to wake a paused project.

## Part 3: the web page (built in, no extra hosting)
The API serves its own page. Open `https://<your-service>.onrender.com/app` (the bare address also redirects there).
1. Open the page and go to **Settings**. The API address is already filled in. Enter the **viewer** key (or the **preparer** key for people who add data) and your name, then click **Save and test**. The page tells you whether the key was accepted and whether it has admin rights.
2. Pages: Leases (list, schedule, add, delete, year-end roll-forward), Quick calculators (lease, ECL, deposit), Investments (holdings, bhav upload, valuation), Audit log (admin key only).
3. The page and the API share one address, so `INDAS_CORS_ORIGINS` is not needed. It is only for a page hosted somewhere else (for example Lovable).
4. The key is saved in that browser only. Use "Remove saved key" on a shared computer. Never use the admin key for everyday browsing.

Optional alternative: `lovable/LOVABLE_PROMPT.md` builds a similar page in Lovable. That needs Lovable credits and `INDAS_CORS_ORIGINS` set to the Lovable address. It has not been run.

## Part 4: automatic tests on GitHub
The file `.github/workflows/ci.yml` runs every test (including a real Postgres database and the Excel recalculation) on each push. Open the **Actions** tab of your repository to see a green tick or the failing step.

## Run the same thing on your own computer
    pip install -r requirements-api.txt
    set INDAS_SEED=demo
    uvicorn main:app --reload
Then open http://127.0.0.1:8000/docs. With no `INDAS_API_KEY` set, the API is open, which is fine on your own machine and not on the internet.

## Not tested yet
The Supabase part was tested against a local Postgres 16 with the same SQL and driver, not against a Supabase project itself; the session-pooler advice matches Supabase's connection docs, but the free-plan pausing rules should be confirmed when you set it up. The Lovable prompt has not been run in Lovable. The built-in page was driven in a real browser against a local copy of the API with viewer, preparer and admin keys, but not yet on the live Render address.
The Dockerfile could not be built in the environment where it was written (no Docker engine). The same commands were run directly and pass: the API starts, refuses a missing or wrong key, and returns a balanced lease roll-forward and a valuation. If the Render build fails, copy the build log to me.
