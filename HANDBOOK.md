# CoreBase operations handbook

This handbook is for the people who run CoreBase: the operator who keeps the live site healthy, and the developer who changes and ships it. It covers running the app, deploying it, keeping it running and fixing common problems.

- **Operators** (no coding needed): read sections 1, 4, 5 and 6.
- **Developers**: read all of it, starting with section 2.

AI coding agents follow a separate, more detailed guide that is kept outside the public repository. Developers who work with an agent should give it that guide.

---

## 1. What is running where

| Thing | Where | Notes |
|---|---|---|
| Live app | `https://corebase-u1qn.onrender.com` | Render web service `corebase` (Docker), free plan |
| Database | Render PostgreSQL `corebase-db` | Free plan: **expires 30 days after creation**, no backups (see 5.2) |
| Code | `https://github.com/sudip686/corebase`, branch `main` | Public repository: never commit secrets |
| Health check | `https://corebase-u1qn.onrender.com/healthz` | Returns `{"status":"ok","build":"<commit>"}` |
| AI assistant (optional) | A Kaggle notebook running an open-source model | Only while the notebook runs (see 5.5) |

The app is one container that holds the API, the web pages and a background job runner (imports, exports and reports). Uploaded files and export ZIPs are stored in the database.

**Build number.** The footer of every page and `/healthz` show the build: the first 9 characters of the Git commit that is deployed. Use it to confirm which version is live.

---

## 2. Run it on your computer

### 2.1 Quick start (SQLite, no database server)

Requirements: Python 3.12 or newer. Node 18+ is only needed for the front-end checks. Use Chrome with Playwright for the browser test.

```bash
git clone https://github.com/sudip686/corebase.git
cd corebase
pip install -r server/requirements-dev.txt
make dev            # http://localhost:8000
```

Sign in with `admin@corebase.local` / `ChangeMe123!`. These defaults work only for a local SQLite database.

- **Your own admin:** set `ADMIN_EMAIL` and `ADMIN_PASSWORD` before the first start.
- **Where the data is:** `server/data/corebase.db`.
- **Start over:** stop the app and delete that file.

### 2.2 Production-like (PostgreSQL in Docker)

```bash
cp .env.example .env     # edit the values; .env is never committed
docker compose up --build
```

### 2.3 Settings (environment variables)

| Variable | Default | What it does |
|---|---|---|
| `DATABASE_URL` | `sqlite:///data/corebase.db` | Database to use (Render sets this to the Postgres URL) |
| `SECRET_KEY` | random at each start | Signs sign-in tokens. **Must be fixed in production**, or everyone is signed out on each restart. Render generates one. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` | local defaults on SQLite only | Create the **first** administrator when the database is empty. Changing them later does nothing (see 6, "locked out"). |
| `DEMO_DATA` | `true` | Creates the demo configuration and Demo Project on an empty database |
| `RUN_JOBS` | `true` | Runs the background job thread in this process |
| `EXPORT_TTL_DAYS` | `3` | Days before export downloads expire |
| `MAX_UPLOAD_MB` | `20` | Largest upload |
| `TOKEN_TTL_SECONDS` | `43200` (12 h) | How long a sign-in lasts |
| `AI_REGISTER_SECRET` | unset | Lets the AI notebook register itself (16+ random characters) |
| `AI_HOURLY_LIMIT` | `60` | AI questions per user per hour |

---

## 3. Checks before any change goes live

Run this from the repository root. It must end with `predeploy: all checks passed — safe to deploy`.

```bash
make predeploy
```

It runs, in order:

| Step | Command | What it proves | Time |
|---|---|---|---|
| Unit and API tests | `make test` | Business rules, permissions and every API path (about 100 tests, SQLite) | ~25 s |
| Front-end checks | `make check` | Every page's JavaScript parses; templates are balanced; imports exist | ~2 s |
| Smoke test | `make smoke` | Every screen and main dialog renders against a temporary server | ~30 s |
| Regression | `make regression` | Loads 50 synthetic drill holes through the real API and checks 18 areas: import, rules, reports, export round-trip, sampling and QAQC, permissions | ~10 s |

Optional, but recommended for bigger changes:

- `make test-pg`: the same tests on PostgreSQL. It needs `TEST_DATABASE_URL=postgresql://user:pass@host/emptydb`.
- `make regression-pg`: the regression run on an **empty** PostgreSQL database. It needs `REGRESSION_DATABASE_URL`.
- `make e2e`: a real Chrome browser clicks through 21 user journeys. It needs Playwright and Chrome.

GitHub CI runs the tests on SQLite and PostgreSQL, the front-end checks, the smoke test, both regression runs and a Docker build on every push.

`make verify` runs the same four steps quietly: one line per step, with the full log in `/tmp/cb-verify.log`. Add `E2E=1` to include the browser test. It is the recommended way to run the gate.

**Never deploy when any check is red.** Fix the problem or revert the change first.

---

## 4. Deploy

### 4.1 Routine deploy (every change)

1. On your computer: run `make predeploy` and check that it passes.
2. Commit and push to `main`:
   ```bash
   git add -A && git commit -m "Short description of the change" && git push origin main
   ```
3. Start the deploy in Render:
   - If **Auto-Deploy** is on, the push starts it automatically. To check, go to Render → `corebase` → Settings → Build & Deploy.
   - Otherwise go to Render → `corebase` → **Manual Deploy** → **Deploy latest commit**.
4. Wait for **Deploy live**, which takes 3–5 minutes. The Deploys tab shows the logs.
5. Verify:
   - open `/healthz` and check that `build` matches the commit you pushed (`git log -1 --format=%h`);
   - sign in, open a project, open a drill hole and type an interval;
   - open Events → Jobs and run a small export.
6. If something is wrong, roll back: Render → Deploys → pick the last good deploy → **Rollback**. Then fix the problem locally and redeploy.

The database schema only ever **adds** tables, columns and indexes when the app starts. That makes a rollback to an older build safe: older builds ignore the extra columns.

### 4.2 First-time setup (a new Render account)

1. Render → **New → Blueprint** → pick the repository. Render reads `render.yaml` and creates the web service and the database.
2. Enter `ADMIN_EMAIL` and `ADMIN_PASSWORD` (at least 8 characters) when asked. Render generates `SECRET_KEY`.
3. Click **Apply** and wait for the first deploy. Then sign in with the admin you entered.
4. Add users: **Site Settings → Account → Users → New**. Give each user a temporary password.
5. Give users access to a project: **Site Settings → Projects → {project}**. Either add them as members of the whole project, or use **⋮ → Assign/Unassign Users** on one activity.

### 4.3 Free plan limits (read this)

- The web service **sleeps after about 15 minutes idle**. The next visit takes about a minute while it wakes up. Background jobs pause while it sleeps.
- The **free database is deleted 30 days after it was created**, and it has no backups. Before any real use:
  - upgrade the database (Render → `corebase-db` → Upgrade), or
  - export it regularly (see 5.2).

  Render shows the expiry date on the database page.
- For real use, switch both the web service and the database to paid plans. That gives you no sleeping, automatic backups and a shell. The code doesn't need to change.

---

## 5. Keep it running

### 5.1 Weekly checklist (5 minutes)

- `/healthz` returns `ok`, and the build is the one you expect.
- Render → `corebase` → **Events**: no repeated crashes or restarts.
- Render → `corebase-db`: storage use and expiry date (free plan).
- In the app, **Events → Jobs**: no jobs stuck in *Running* for more than a few minutes.
- **Site Settings → Account → Users**: no user has expired unexpectedly (red EXPIRED badge).
- **Site Settings → Account → Feedback**: read new feedback from users.

### 5.2 Back up the database

On paid Render plans, backups are automatic. Even so, before big changes take your own copy:

1. Render → `corebase-db` → **Connect** → copy the **External Database URL**.
2. On your computer, with the PostgreSQL client tools installed:
   ```bash
   pg_dump --no-owner --format=custom "<External Database URL>" > corebase-$(date +%F).dump
   ```
3. Keep the file somewhere safe. It contains all data, including uploaded files and password hashes.

To restore into an **empty** database (for example a new Render database):

```bash
pg_restore --no-owner --dbname "<new External Database URL>" corebase-YYYY-MM-DD.dump
```

Then point the web service's `DATABASE_URL` at it: Render → `corebase` → Environment.

### 5.3 Manage users

- **New user, reset password, make admin, deactivate:** Site Settings → Account → Users → click the user.
- **Subscription:**
  - Each user has a type: Shift, Reviewer (read only) or Cross Shifter.
  - Each user can also have a **Period** and an **Expires** date.
  - After the expiry date the user can't sign in, and anyone already signed in is logged out.
  - To let them back in, change or clear the date.
- **Project access:** Site Settings → Projects → {project}. There are two levels:
  - project members see every activity of the project;
  - users assigned to one activity (activity row ⋮ → Assign/Unassign Users) see only that activity's drill holes.

### 5.4 Change a secret

- **`SECRET_KEY`:** changing it signs everyone out. Users simply sign in again.
- **Admin password:** change it in the app (account menu or Users page). The `ADMIN_PASSWORD` variable only matters when the database is empty.
- **`AI_REGISTER_SECRET`:** change it in Render **and** in the Kaggle notebook secret `COREBASE_AI_SECRET`.

### 5.5 AI assistant (optional)

**Ask AI** works only while the Kaggle notebook is running. Kaggle stops sessions after 12 hours, and GPU time is about 30 hours a week. To start it:

1. Open the notebook in Kaggle and turn on the GPU (T4 ×2).
2. Run the setup cell, then the cell from `tools/ai/kaggle_cell.py`.
3. If `AI_REGISTER_SECRET` is set in Render and the same value is in Kaggle's secret `COREBASE_AI_SECRET`, the notebook registers itself. Otherwise paste the printed URL and key into **Site Settings → AI Assistant**, then Save → Test connection.

Site Settings → Integrations shows **CONNECTED**, **DISCONNECTED** (configured but offline) or **NOT CONFIGURED**.

### 5.6 Housekeeping

- Export downloads expire after `EXPORT_TTL_DAYS`. Expired jobs stay in the Jobs list without a download.
- Uploaded files live in the database, so a project with many large photos grows the database. Watch storage on the Render database page.

---

## 6. Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| Site takes ~1 minute to open | Free plan service was asleep | Wait; it wakes up. Upgrade the plan to avoid it |
| "Service unavailable" or 502 for more than 5 minutes | Deploy failed or app crashing | Render → `corebase` → Logs. If a deploy just went out, **Rollback** (4.1 step 6) |
| Deploy fails at "pip install" | A dependency version isn't available | Read the build log; pin the package in `server/requirements.txt` to a version that exists; run `make predeploy`; push again |
| Deploy fails with "Set ADMIN_EMAIL and ADMIN_PASSWORD" | Empty database and no admin variables | Add both in Render → Environment, then redeploy |
| Everyone was signed out after a deploy | `SECRET_KEY` is missing or changed | Check that `SECRET_KEY` exists in Render → Environment (it should be generated once and never change) |
| `/healthz` shows an old build | The deploy didn't run or failed | Render → Deploys; start **Manual Deploy → Deploy latest commit** |
| A user can't sign in: "subscription has expired" | Their Expires date has passed | Users → user → change or clear Expires |
| A user can't sign in: "Email or password is incorrect" | Wrong password, or the user is inactive | Users → user → reset the password / make active |
| **The only admin is locked out** | Forgotten password | Ask a developer to run the recovery in 6.1 |
| A user can't see a project or some drill holes | Not a member, or assigned to one activity only | Site Settings → Projects → {project}: add them as a member or assign them to the right activity |
| "Only an administrator can change …" | Editors can't unlock or unarchive holes | An admin changes the state |
| Import job **Failed** | Data errors: nothing was imported (all-or-nothing) | Events → Jobs → ⋮ → **Download log**: each line names file, line, hole, column, value, rule and message. Fix the file and import again |
| Import asks what to do with existing holes | The file contains holes that already exist | Choose "Stop the import" (safe) or "Update them", which replaces the imported tables' rows |
| Export job finished but nothing downloaded | By design, exports are collected from Jobs | Events → Jobs → ⋮ → **Download** (within `EXPORT_TTL_DAYS`) |
| Job stuck in *Running* | The service restarted or slept mid-job | Run the import/export again; nothing partial is saved for imports |
| Exported CSV shows "?" instead of characters | The Windows-1252 encoding can't hold them (the job summary says so) | Export again with UTF-8 |
| Map shows no tiles | The browser can't reach the map tile servers (firewall) | Try another network; data is unaffected |
| Ask AI says "model offline" | The Kaggle notebook isn't running or the tunnel changed | Restart the notebook (5.5) |
| Database close to its limit or expiry | Free plan | Back up (5.2) and upgrade the database |

### 6.1 Recover the last admin (developer)

The app has no "forgot password" e-mail. With the database URL (Render → `corebase-db` → External Database URL), do this:

```bash
cd server
python -c "from corebase.security import hash_password; print(hash_password('A-New-Strong-Password'))"
# copy the printed scrypt$… value, then:
psql "<External Database URL>" -c "UPDATE users SET password_hash = 'scrypt\$…', active = 1, expires_at = NULL, token_version = COALESCE(token_version,0) + 1 WHERE email = 'admin@example.com';"
```

Sign in with the new password, then change it in the app.

---

## 7. For developers: how the code is organised

```
server/corebase/
  __init__.py        app factory: settings, schema, seed, blueprints, /healthz, static web files
  db.py              schema (CREATE TABLE IF NOT EXISTS + additive column list), SQLite/PostgreSQL session
  security.py        passwords, sign-in tokens, download tokens, role checks, project/activity/hole access
  services.py        configuration loading, table evaluation (rules pipeline), events, serialisers
  jobs.py            background runner: import (all-or-nothing), export (CSV/Excel ZIP), reports
  domain/            pure business rules (validation, formulas): no database, fully unit-tested
  api/               one Flask blueprint per area (holes, rows, projects, config, sampling, posts, …)
server/tests/        pytest suites (API flows, rules, regressions of fixed bugs)
web/                 the browser app: Preact + htm modules, no build step; web/js/lib.js = shared components
tools/               regression data and runner, smoke test, browser E2E, front-end checks, AI notebook helper
```

The ground rules for changes:
- Keep changes small and tested: every bug fix gets a test that would have caught it.
- Never store secrets in the repo.
- Database changes are additive only: add tables and columns, never rename or drop them.
- Run `make predeploy` before pushing to `main`.

The README lists the features in detail.
