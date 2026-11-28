# CoreBase — drill-hole logging POC

CoreBase is a web app for logging drill holes: configurable headers and interval tables, validation while you type, CSV import, and ZIP/CSV export. This repository is a **proof of concept** that anyone can run locally or deploy to Render in a few minutes.

**Running, deploying, backing up or troubleshooting CoreBase? Read [HANDBOOK.md](HANDBOOK.md).**


## What works in the POC

| Area | Features |
|---|---|
| Shell | Notifications bell (replies, @mentions, finished jobs, assignments; unread dot), What's New with build number, Sidebar (Home, Projects, Export Templates, Reporting, Events, Site Settings), top bar, account menu, Leave Feedback |
| Home | Recent Projects, Recent Events timeline |
| Projects | Tiles/list views, search, paging, pin projects (pinned first, also on Home), project thumbnail (16:9), project boundaries (KML upload or draw on a map; shown on hole maps) |
| Drill Holes | Search, Filter (Activity, State, + Add New: hole number, status, created/updated by and date, assigned, has coordinates, any header field), Assign (assignee-only editing), Assigned To column, **New** (auto-numbered MX-000…), **Import** CSV, bulk **Export**, **Change State** (Active/Locked/Archived), Edit Name, Clone (choose tables, clone files), typed-name Delete, Properties panel |
| Hole header | Autosave on blur, required/min/max/list/date checks with inline errors, file field, **Status** New → In Progress (only when the header is valid), locked = read-only |
| Tables | AG Grid: blank last row, From prefilled from previous To, Thickness, red error cells with messages (`To must be greater than From.`, `Overlap 5 - 10 is not allowed.`, `Gap 5 - 7 is not allowed.`), ‹ › error navigation, show-only-errors, Create Rows, Jump to Depth, Copy Rows, right-click menu (Delete Selected Row(s), Merge, Split Row, Insert Row Above/Below), paste cells from Excel, download CSV |
| Coordinates | Coordinates sheet per hole (Grid, Easting/Northing or Longitude/Latitude, Elevation) with checks, Map View in properties (OpenStreetMap + proj4), Grids in Site Settings; coordinates import (auto-detected), export and clone |
| Survey & striplog | Downhole Survey depth table (Dip, Azimuth, Method; duplicate-depth rule), minimum-curvature trace API, Striplog page: per-activity columns (Show values / Show colours), legend, depth ruler, scale, export as PDF (page size, orientation) or PNG |
| Sampling | Site Settings → Sampling: analytes & units (detection limits), lab services, reference material (standards with certified value ± SD, blanks), analysis workflows with a dispatch header (client, priority, instructions…, required before dispatch). Samples table with Sample Type / CRM Code / Parent Sample; sample numbers unique per project |
| Sample Dispatch | Project tab: create a draft from undispatched samples, Dispatch, submittal CSV, import lab certificate CSV (versioned; `<x` = x/2, IS/NSS = no value; unknown sample IDs reported), automatic QAQC status (standards ±2/±3 SD, blanks ≤5×/10× LDL, field duplicates ≤20/30 % RD), change status with reason, Release (failed results held) → Assay Results sheet on the hole |
| Reporting | QAQC charts: Z-Score, Standard Control, Duplicate Scatterplot, Blank Control (filter by project, analyte, CRM). Custom Reports: header or table data, formula filter, columns or group-by with count/sum/avg/min/max/thickness-weighted average, preview, CSV/Excel job, print to PDF |
| Events | Events list, Jobs list with download/log, Posts with replies, Visible By (everyone, administrators or specific users), Link to Object, edit own post (no delete except administrators) |
| Formulas | Formula language (and/or/not, comparisons, + - * /, ifThen, isEmpty, inList, round, dateDiff, prevRow/nextRow, headerValue…; sandboxed, no eval). Calculated header fields and table columns (read-only, recomputed on read and export). Validations page: rules per table or header with Block / Error / Warning, message, field to flag, live syntax check, Inputs and Functions panels |
| Access | Admin / editor / read-only per project; users assigned to single activities of a project; user subscription period and expiry; Activity Groups give tables read-write or read-only access (one RW group per table, ungrouped tables open to the project; others hidden); personal API tokens (Account → API Tokens) |
| Site Settings | Categories (Account → Categories: create, rename across items, delete when unused; suggested in editors), Clone lists, tables, headers, activities and projects; list CSV import (merge) and export; Fields library (every field/column and where it's used), Lists (values, colours, active), Tables (type, gaps/overlaps/duplicates, overlap policy, columns), Headers (fields), Activities (header + tables, prefix), Projects (activities, members editor/read-only), Users (admin, reviewer, active, reset password) |
| Export Templates | Named per-project templates: choose files (header/tables), columns and order, quoting, date format (YYYY-MM-DD, DD/MM/YYYY, MM/DD/YYYY), include files, shared/private; pick one in Export Options |
| Jobs | Import has a mapping step (file → header/table/skip, HoleID/From/To columns, column → field), duplicate-hole check, update-or-stop policy, saved mapping presets, 'did you mean' for unknown list values, and is all-or-nothing with a downloadable error log; export ZIP (one CSV per header/table, CRLF, quoting option, date format), links expire after 3 days |

Not yet built: points (non-drill-hole) activities, mobile/offline.

## Deploy to Render (about 5 minutes)

1. Fork or use `https://github.com/sudip686/corebase`.
2. Sign in to [Render](https://render.com) with GitHub.
3. **New → Blueprint** → choose the `corebase` repo → Render reads `render.yaml`.
4. Fill in the two secrets it asks for:
   - `ADMIN_EMAIL` — the first administrator's email
   - `ADMIN_PASSWORD` — at least 8 characters (stored only in Render, never in the repo)
5. Click **Apply**. Render creates the Postgres database and the web service, builds the Docker image and starts it. When the deploy is live, open the `https://corebase-xxxx.onrender.com` URL and sign in.
6. Add people: **Site Settings → Account → Users → New** (give them a temporary password), then **Site Settings → Projects → {project}** → Assign Users.

With Auto-Deploy on, every push to `main` redeploys; otherwise use **Manual Deploy → Deploy latest commit** (see HANDBOOK.md §4). `SECRET_KEY` is generated by Render.

Free-plan notes: the web service sleeps after ~15 minutes idle (first request then takes ~1 minute), and Render's free Postgres expires after 30 days. Switch both to paid plans in the Render dashboard for anything beyond a demo.

## Run locally

Requirements: Python 3.12+ (and Node 18+ only for `make check`).

```bash
pip install -r server/requirements-dev.txt
cd server && python -c "from wsgi import app; app.run(port=8000)"
# open http://localhost:8000 — sign in with admin@corebase.local / ChangeMe123!
```

Set `ADMIN_EMAIL` / `ADMIN_PASSWORD` before the first start to choose your own admin (the defaults are for local use only). Data is stored in `server/data/corebase.db` (SQLite). Delete that file to start over.

With Docker and Postgres (production-like):

```bash
cp .env.example .env    # edit the values
docker compose up --build
```

## Try it with the demo data

On first start (`DEMO_DATA=true`) the app creates a **Demo Project** with the **Demo Drilling Program** activity (header + Lithostructural Log + Sample Details tables, rock-type list).

1. Projects → Demo Project → **New** → Create. The hole opens with status **New** and the required fields in red.
2. Fill the required header fields (they save when you leave each field). Status ▾ → **In Progress**.
3. Switch the sheet (title ▾) to **Lithostructural Log** and type intervals: `0 → 10`, then `5 → 15` to see the overlap error.
4. Back on Drill Holes, select the hole → **Export** → the ZIP downloads when the job finishes (also listed in Events → Jobs).
5. Import: use `samples/import_valid_lithology.csv` (creates DH-002) and `samples/import_invalid_lithology.csv` (fails; download the log from Jobs).

CSV import layout: a header file has `HoleID` plus header field names; an interval file has `HoleID, From, To` plus column names (`From_m`/`To_m` also work). Columns are matched by name, case-insensitive.

## Development

```bash
make test     # backend tests (pytest, SQLite)
make test-pg  # the same tests on PostgreSQL (set TEST_DATABASE_URL)
make check    # frontend: JS syntax, htm template tag balance, imports
make smoke    # headless render of every screen and main dialogs against a temporary server
make regression   # 50-hole regression run through the HTTP API (see below)
make predeploy    # all of the above — run this before every deploy
```

### Pre-deploy regression (`tools/regression/`)

`make predeploy` must pass before you click **Manual Deploy** on Render.

The regression run starts its own server on a fresh database (never production) and loads
**50 drill holes** — collars, coordinates, 727 lithology intervals, 701 samples with standards,
blanks and duplicates, 347 survey stations and a lab certificate — through the real API. It then checks:

| Area | What is checked |
|---|---|
| Import | preview auto-mapping of 5 files; one job imports all 50 holes; per-hole row counts; header + coordinate values |
| Register | search, header filter, paging; status New → In Progress for all holes |
| Rules | invalid import fails with a full problem log; validation rule flags exactly the 175 intervals > 20 m |
| Reports | grouped report (metres per lithology) equals the source totals; CSV run |
| Export | ZIP export equals the source CSVs row for row; re-import + re-export is identical |
| Sampling | dispatch of all 701 samples, submittal, certificate, QAQC (12 failed standards, 1 failed blank), release, QAQC chart |
| Holes | locked holes can't be edited or deleted; duplicate hole number → 409; clone; typed delete |
| Security | anonymous and tampered tokens rejected; `nosniff` header |

```bash
python tools/regression/run.py                    # SQLite, ~10 s
python tools/regression/run.py --pg postgresql://user:pass@host/emptydb
python tools/regression/run.py --only dispatch    # one area
python tools/regression/run.py --keep             # leave the loaded server running to look around
```

The data in `tools/regression/data/` is synthetic and deterministic (`generate.py`, fixed seed);
`expected.json` holds the totals the checks compare against. CI runs the regression on SQLite and
PostgreSQL on every push. When you add a feature, add a `@check` to `run.py`.

- API: Flask blueprints in `server/corebase/api/`; business rules in `server/corebase/domain/validation.py` (pure, unit-tested).
- Web: no build step — edit `web/js/**` and reload. Preact + htm and AG Grid Community load from jsDelivr.
- CI (`.github/workflows/ci.yml`) runs the tests on SQLite and PostgreSQL 16, the web checks, the headless smoke test and a Docker build on every push and PR.
- `tools/pgshim/` is a tiny test-only stand-in for psycopg, for machines where the driver can't be installed (`PYTHONPATH=tools/pgshim`); production uses the real psycopg from requirements.txt.

## AI assistant (self-hosted model)

**Ask AI** (top bar) answers questions about your data: lithology metres, top assays, QAQC failures, hole details.
The model never touches the database; it calls five read-only tools (`server/corebase/ai.py`) that run as the
signed-in user, and CoreBase computes the numbers. Any OpenAI-compatible server works (llama.cpp, vLLM, Ollama).

POC setup with a Kaggle notebook (free T4 x2):
1. Run the notebook's setup cell (builds llama.cpp, downloads the GGUF), then paste `tools/ai/kaggle_cell.py`
   as the next cell and run it. It restarts `llama-server` with a 16k context and an API key, opens a
   Cloudflare quick tunnel and prints the URL + key.
2. In CoreBase → Site Settings → AI Assistant: tick *Enable*, paste the URL, model name and key → Save → Test connection.
3. Optional, to skip step 2 every session: set `AI_REGISTER_SECRET` (≥16 random chars) in Render → Environment and
   the same value as Kaggle secret `COREBASE_AI_SECRET`; the cell then registers itself.

Limits: the tunnel URL changes each session; Kaggle sessions stop after 12 h and GPU time is ~30 h/week; when
the notebook is stopped, Ask AI shows "model offline". Tests use `tools/ai/fake_llm.py` (no GPU needed).

## Licence and clean-room note

CoreBase is an independent product. It uses its own name, branding, text and code, and contains no third-party product assets.
