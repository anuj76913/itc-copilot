# Deployment plan: ITC Copilot on Render (Free plan)

Status: **Code ready (D0 done); not yet deployed.** Plan chosen: **Render Free** for the
interview demo. Render facts (plans, prices, limits) were checked against render.com on
13-12-2026; check [render.com/pricing](https://render.com/pricing) again before relying on them.

Related: [operations.md](operations.md) (environments, sign-in, backups, alerts, runbook),
[architecture.md](architecture.md) section 13, README "For reviewers".

---

## 1. Goal

Put ITC Copilot on a public HTTPS address so that a reviewer (an interviewer) can use it in the
browser without installing anything, at no cost.

| Stage | Who uses it | Data | Plan |
|---|---|---|---|
| **A. Demo** (now) | Interviewer, you | Built-in synthetic samples only | **Free** |
| **B. Pilot** (later) | 2-3 pilot businesses | Real invoices, with consent | Paid, with a disk (section 10) |

---

## 2. Target architecture on Render

```mermaid
flowchart LR
    U[Browser] -- HTTPS --> W
    subgraph Render, region Singapore
        W["Web service (Docker, Free)<br/>FastAPI API + built React app<br/>one instance"]
        P[("Render Postgres (Free)<br/>internal connection")]
        W -- private network --> P
    end
    W -- HTTPS --> G[Groq API<br/>optional]
```

| Piece | Render product | Why |
|---|---|---|
| App (API + web pages) | **One Web Service**, Docker runtime, Free | The sign-in cookie is `SameSite=Strict` with path `/api` and changes need the `X-ITC-Client` header, so the pages and the API must share one address. Live updates use server-sent events. A separate Render Static Site would have to reach the API through a rewrite to its public URL (rewrites cannot target private services). One service avoids all of this. |
| Database | **Render Postgres**, Free, same region | Managed PostgreSQL; the app already runs on PostgreSQL (CI checks the migrations against it). Uses the *internal* connection URL. |
| Uploaded files | The container's own folder `/app/uploads` | The Free plan allows no disk, so uploaded files last until the next restart or sleep. Matching results are in the database and stay. |
| AI | Groq (outside Render) | Optional. Without a key the app uses rule-based explanations. |

**Region: Singapore** (`singapore`), the closest Render region to India. It cannot be changed
later, and the web service and database must be in the same region to use the private network.

**One instance.** The app needs exactly one process: matching and AI jobs run in the API
process, and live updates use an in-process broker (operations.md).

---

## 3. What the Free plan means for the demo

| Free plan limit | Effect on ITC Copilot | What we did |
|---|---|---|
| The service **sleeps after 15 minutes** without traffic | The first visit after a quiet spell takes about a minute while it wakes. | Open the address yourself a few minutes before the interview. |
| **No disk**; the filesystem is wiped on every restart, sleep and deploy | Uploaded files disappear. Months, matches, decisions and exports still work (they live in the database). Only *Check column mapping* on an old upload needs the file again. | That case shows a clear message (C10): "The original file is no longer stored on this server. Upload it again with Replace with corrected file." Sample data can be loaded again at any time. |
| **No Shell** and **no pre-deploy command** | The usual ways to run migrations and create the first user are not available. | Migrations and the first admin run in the start command (C6, C9). |
| The free database **expires 30 days after creation** (deleted 14 days later) and has **no backups** | The demo has a 30-day life. | Synthetic data only. To extend, create a new free database and point the service at it (section 8). |
| 512 MB memory, shared CPU | Fine for the sample files; large real files (50,000 rows) may be slow. | Samples only on Free. |

---

## 4. Code changes (done)

These changes make the app run as one Render service. None of them change how the app behaves
for users; local development (`start.ps1`, `start.sh`, Docker Compose) is unchanged.

| # | Change | Where |
|---|---|---|
| C1 | **FastAPI serves the built frontend** when `FRONTEND_DIST` is set: the files in it, and `index.html` for any other non-`/api` path (single-page app routing). `index.html` is sent with `Cache-Control: no-cache`; hashed files under `assets/` are cached for a year. Pages get a Content-Security-Policy (`default-src 'self'`, no inline scripts); the API keeps its stricter policy and `no-store`. Unknown `/api/...` paths still return JSON 404s; paths outside the folder are refused. | `backend/app/frontend.py`, `backend/app/main.py` |
| C2 | **A root `Dockerfile.render`** (multi-stage): stage 1, `node:22-alpine`, builds the frontend; stage 2 is the Python image plus the built pages, `scripts/`, `samples/` and the migrations. Runs as a non-root user. | `Dockerfile.render` |
| C3 | **Listens on Render's port** (`${PORT:-10000}`) and trusts Render's proxy headers (`--proxy-headers`, `FORWARDED_ALLOW_IPS=*`), so the app knows requests arrived over HTTPS. | `Dockerfile.render` |
| C4 | **Accepts Render's database URL.** Render gives `postgresql://...`; the settings rewrite `postgresql://` and `postgres://` to `postgresql+psycopg://` (the psycopg 3 driver). | `backend/app/settings.py` |
| C5 | **A root `.dockerignore`** keeps `.env`, local databases, uploads, `node_modules` and virtual environments out of the image. | `.dockerignore` |
| C6 | **Migrations in the start command** (`alembic upgrade head`) before the server starts, as the Free plan has no pre-deploy command. A failed migration stops the start, so Render keeps the previous version live. | `Dockerfile.render` |
| C7 | **`render.yaml` Blueprint** at the repository root, with `plan: free` for both the service and the database (section 5). | `render.yaml` |
| C8 | **Tests and CI:** URL rewrite; pages and API from one server (headers, deep links, JSON 404s, path traversal refused); CI builds `Dockerfile.render`. | `backend/tests/unit/test_deployment.py`, `.github/workflows/ci.yml` |
| C9 | **First admin from settings** (no Shell on Free): on start, `scripts/bootstrap_admin.py` reads `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` (at least 10 characters) and creates that admin and the organisation `BOOTSTRAP_ORG_NAME` if the account does not exist yet. It never changes an existing account and never prints the e-mail or password. With either value empty it does nothing. | `backend/scripts/bootstrap_admin.py` |
| C10 | **Clear message when an uploaded file is gone** (`409 FILE_NOT_STORED`) instead of a server error. | `backend/app/services/imports.py` |

Checked locally on 13-12-2026 by running the image's start command against a fresh database:
migrations ran, the admin was created, sign-in worked, `/`, `/runs/1/reconciliation` and the
assets were served with the right headers, and *Load this sample* produced a matched month.
Backend 472 tests, frontend 44 tests, lint and type checks pass. Docker was not available on
this machine, so the image itself is first built by CI.

---

## 5. Blueprint (`render.yaml`)

```yaml
services:
  - type: web
    name: itc-copilot
    runtime: docker
    dockerfilePath: ./Dockerfile.render
    dockerContext: .
    region: singapore
    plan: free
    healthCheckPath: /api/health
    autoDeployTrigger: checksPass
    envVars:
      - key: APP_ENV
        value: staging # sign-in required, Secure cookies, HSTS
      - key: DEMO_SAMPLES
        value: "true" # "Try it with sample data" on the Import page
      - key: DATABASE_URL
        fromDatabase:
          name: itc-copilot-db
          property: connectionString
      - key: BOOTSTRAP_ADMIN_EMAIL
        sync: false # entered in the dashboard: your sign-in e-mail
      - key: BOOTSTRAP_ADMIN_PASSWORD
        sync: false # entered in the dashboard: at least 10 characters
      - key: BOOTSTRAP_ORG_NAME
        value: Demo Traders
      - key: AI_ENABLED
        value: "false" # set "true" after adding GROQ_API_KEY
      - key: GROQ_API_KEY
        sync: false # optional; never commit it
      - key: LOG_LEVEL
        value: INFO

databases:
  - name: itc-copilot-db
    region: singapore
    plan: free
    databaseName: itc
    user: itc
```

Notes:
- `sync: false` makes Render ask for the value in the dashboard when the Blueprint is first
  applied; the value is never stored in the repository.
- `autoDeployTrigger: checksPass` waits for the GitHub checks (the CI workflow) before deploying.
- `APP_ENV: staging` makes sign-in mandatory: the app refuses to start without it in staging and
  production (SEC-04).
- `FRONTEND_DIST`, `SAMPLES_DIR` and `UPLOAD_DIR` are set inside the image, so they are not
  listed here.

---

## 6. Settings (environment variables)

| Variable | Demo (Free) | Notes |
|---|---|---|
| `APP_ENV` | `staging` | Requires sign-in; Secure cookies. |
| `DATABASE_URL` | from the Render database | Internal URL, same region; rewritten for psycopg 3 (C4). |
| `BOOTSTRAP_ADMIN_EMAIL` | your choice, dashboard | The account the interviewer signs in with (section 7, D2). |
| `BOOTSTRAP_ADMIN_PASSWORD` | dashboard only | At least 10 characters. Secret. Only read when the account is first created. |
| `BOOTSTRAP_ADMIN_NAME` | optional (`Admin`) | Display name of that account. |
| `BOOTSTRAP_ORG_NAME` | `Demo Traders` | The organisation shown in the app. |
| `DEMO_SAMPLES` | `true` | Shows the sample-data card. |
| `GROQ_API_KEY` | optional, dashboard only | Secret. Never commit it. |
| `AI_ENABLED` | `false` (or `true` with a key) | Free Groq tier: about 2 rows a minute (implementation plan, Phase 4). |
| `LOG_LEVEL` | `INFO` | Logs never contain invoice rows or prompts. |
| Set in the image | `FRONTEND_DIST=/app/frontend`, `SAMPLES_DIR=/app/samples`, `UPLOAD_DIR=/app/uploads`, `FORWARDED_ALLOW_IPS=*` | No need to set them. |

`AUTH_ENABLED` and `COOKIE_SECURE` are left empty: they are switched on automatically in
staging and production.

---

## 7. Deployment steps

### D0. Prepare the code (done)
1. Changes C1-C10 (section 4) are made, with tests.
2. Commit and push to `main`; the CI job *Render image* must build `Dockerfile.render`.

### D1. Create the services on Render
1. Sign in to Render with GitHub and give it access to the `itc-copilot` repository.
2. **New > Blueprint**, choose the repository; Render reads `render.yaml` and shows the web
   service and database it will create, both **Free**.
3. Fill in the values it asks for:
   - `BOOTSTRAP_ADMIN_EMAIL`: the sign-in e-mail for the demo account, e.g. `reviewer@yourdomain`.
   - `BOOTSTRAP_ADMIN_PASSWORD`: a strong password (at least 10 characters).
   - `GROQ_API_KEY`: leave empty for rule-based explanations, or paste a key.
4. **Apply.** Render creates the database, builds the image (about 5 minutes the first time),
   runs the migrations, creates the admin and waits for `/api/health` to answer. The log shows
   `bootstrap admin: created the admin in 'Demo Traders'`.

### D2. Accounts
- The bootstrap account is the one to give the interviewer. Sign in once yourself to check it.
- **Another account:** change `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` in the
  service's **Environment** tab and save; Render restarts the service and the new account is
  created. Existing accounts are never changed.
- **Change a password:** not possible this way (existing accounts are left alone). Use a new
  e-mail instead, as above.

### D3. Smoke test (about 5 minutes)
- [ ] `https://itc-copilot.onrender.com/api/health` (your service's address) answers
      `"status": "ok"`, database `ok`.
- [ ] Signing in works; signing out returns to the sign-in page.
- [ ] Import page: **Load this sample** on *One month, every kind of case* opens a matched month.
- [ ] Download a sample file and upload it to a new month by hand.
- [ ] *Accept all matched*, a decision, **Remind supplier**, **Export to Excel**, **Lock month**.
- [ ] The *Two months* sample: lock October, open November, see *Carried forward*.
- [ ] Insights opens. Live updates: decide in one tab, the summary changes in another.
- [ ] Leave the service idle for 20 minutes, open it again: it wakes in about a minute and the
      months are still there.

### D4. Hand over to the interviewer
Send the address and the account **separately from the code** (for example by email), with
one line: "It is on a free server; the first page may take up to a minute to load."
The README's "For reviewers" steps apply unchanged, starting at "Load sample data".
Open the address yourself shortly before the interview so it is awake.

### D5. After the interview
Delete the web service and the database in the dashboard (or leave them; the database expires
on its own after 30 days).

---

## 8. Operating it

| Need | On Render |
|---|---|
| Logs | Service **Logs** tab (JSON lines; GSTINs masked). |
| Health | `healthCheckPath: /api/health`; Render restarts the service if it stops answering. |
| Deploy failures | Render's notification e-mails for failed deploys. If migrations fail, the new version does not start and the previous one stays live. |
| Roll back | **Rollback** to a previous deploy in the dashboard. Migrations only move forward. |
| Database about to expire | The dashboard shows the expiry date (30 days after creation). To keep the demo: create a new free database in Singapore, copy its *Internal Database URL* into the service's `DATABASE_URL`, save. The service restarts, runs the migrations on the empty database and re-creates the bootstrap admin; load the samples again. |
| Uploaded file gone | Expected on Free after a restart; the app says "Upload it again with Replace with corrected file." |

---

## 9. Security checklist (demo)

- [x] Sign-in on (`APP_ENV=staging`); the app refuses to start otherwise.
- [x] `.env` and local databases are kept out of the image (`.dockerignore`).
- [ ] Secrets (`BOOTSTRAP_ADMIN_PASSWORD`, `GROQ_API_KEY`) only in the Render dashboard; never in
      the repository, `render.yaml`, chat or tickets.
- [ ] Database reachable only through the internal URL; restrict its external access in the
      database's access-control settings.
- [ ] **Synthetic data only.** The Free database has no backups and the data is stored in
      Singapore. No real invoices on this setup.
- [ ] Render account: two-factor sign-in.

---

## 10. Later: moving to a paid plan (pilot)

The same code runs on paid plans; only `render.yaml` changes:

| Change | Why |
|---|---|
| `plan: 0.5c-512mb` ($7) or `1c-2g` ($25) for the service | Always on; room for large files. |
| A `disk:` (`mountPath: /var/data`, 5-10 GB, $0.25/GB) and `UPLOAD_DIR=/var/data/uploads` | Uploaded files survive restarts. One instance and a short outage on each deploy. |
| `preDeployCommand: alembic upgrade head` (and remove it from the start command) | Runs migrations once per deploy, before the new version takes traffic. |
| Database `plan: 0.1c-256mb` ($6) or `0.5c-1g` ($19) | No expiry; point-in-time recovery. |
| `APP_ENV=production`, `DEMO_SAMPLES=false` | Pilot settings. |

About $14/month for an always-on demo, about $47/month for the pilot (prices 13-12-2026).
Before real data: Data location (Singapore is outside India; confirm under the Digital Personal
Data Protection Act 2023 and state it in the terms,
[legal/ai-provider-disclosure.md](legal/ai-provider-disclosure.md)), Groq's data-retention
terms (architecture 8.10), a restore test (operations.md section 5), alerts and a custom domain.

---

## 11. Risks and things to verify

| Risk / unknown | Plan |
|---|---|
| Interviewer meets the one-minute wake-up | Open the address shortly before; mention it in the hand-over message. |
| Event stream (live updates) cut by Render's proxy after some time | The app sends a keep-alive every 15 s and the page reconnects; verify in D3. |
| Upload size (25 MB files) through Render's proxy and 512 MB memory | Samples are small; test a large file only on a paid plan. |
| Free database expiry (30 days) | Section 8; synthetic data only, so nothing is lost that cannot be reloaded. |
| Render prices or plan names change | Re-check render.com/pricing before creating services. |

---

## 12. Task list

| Step | Task | Status |
|---|---|---|
| D0 | Code changes C1-C10, `Dockerfile.render`, `render.yaml`, tests, CI | [x] code and tests; [ ] pushed and built by CI |
| D1 | Blueprint applied on Render (Singapore, Free) | [ ] |
| D2 | Demo account signs in | [ ] |
| D3 | Smoke test passed | [ ] |
| D4 | Address and account sent to the interviewer | [ ] |
| D5 | Services removed after the interview | [ ] |

Sources: [Render pricing](https://render.com/pricing),
[Blueprint reference](https://render.com/docs/blueprint-spec),
[Free instances](https://render.com/docs/free), [Regions](https://render.com/docs/regions),
[Free Postgres expiry](https://render.com/changelog/free-postgresql-instances-now-expire-after-30-days-previously-90),
[Postgres connections](https://render.com/docs/postgresql-creating-connecting),
[Persistent disks](https://render.com/docs/disks),
[Static site rewrites](https://render.com/docs/redirects-rewrites).
