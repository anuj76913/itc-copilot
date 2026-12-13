# Deployment plan: ITC Copilot on Render (Free plan, public demo)

Status: **Code ready (D0 done); not yet deployed.** Plan chosen: **Render Free**, as a **public
demo without sign-in** for the interview. Render facts (plans, prices, limits) were checked
against render.com on 13-12-2026; check [render.com/pricing](https://render.com/pricing) again
before relying on them.

Related: [operations.md](operations.md) (environments, sign-in, backups, alerts, runbook),
[architecture.md](architecture.md) section 13, README "For reviewers".

---

## 1. Goal

Put ITC Copilot on a public HTTPS address so that a reviewer (an interviewer) can open the link
and use it straight away: no installation, no account, no password, at no cost.

| Stage | Who uses it | Data | Sign-in | Plan |
|---|---|---|---|---|
| **A. Demo** (now) | Interviewer, you | Built-in synthetic samples only | **None** (`APP_ENV=demo`) | **Free** |
| **B. Pilot** (later) | 2-3 pilot businesses | Real invoices, with consent | Required (`APP_ENV=production`) | Paid, with a disk (section 10) |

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
```

| Piece | Render product | Why |
|---|---|---|
| App (API + web pages) | **One Web Service**, Docker runtime, Free | One address for pages and API: the app's cookies, its `X-ITC-Client` header check and live updates (server-sent events) all assume it, and the pilot (with sign-in) needs it. A separate Render Static Site would have to reach the API through a rewrite to its public URL (rewrites cannot target private services). |
| Database | **Render Postgres**, Free, same region | Managed PostgreSQL; the app already runs on PostgreSQL (CI checks the migrations against it). Uses the *internal* connection URL. |
| Uploaded files | The container's own folder `/app/uploads` | The Free plan allows no disk, so uploaded files last until the next restart or sleep. Matching results are in the database and stay. |
| AI | Off | A public link must not be able to spend an AI key; the app uses rule-based explanations. |

**Region: Singapore** (`singapore`), the closest Render region to India. It cannot be changed
later, and the web service and database must be in the same region to use the private network.

**One instance.** The app needs exactly one process: matching and AI jobs run in the API
process, and live updates use an in-process broker (operations.md).

---

## 3. The public demo mode (`APP_ENV=demo`)

| Behaviour | Why |
|---|---|
| **No sign-in.** Everyone who opens the link works as one admin, *Demo user*, in the organisation *Demo Traders*. The sign-in page and *Sign out* do not appear. | The interviewer just opens the link. |
| **Sample data on** (*Try it with sample data* on the Import page). The app refuses to start in demo mode with `DEMO_SAMPLES=false`. | Demo mode exists only for the synthetic samples. |
| **AI off.** The app refuses to start in demo mode with `AI_ENABLED=true`. | Anyone with the link could otherwise use up the Groq key. |
| HTTPS-only cookies and HSTS, as in staging and production. | Same transport security as a real deployment. |
| `staging` and `production` are unchanged: they still refuse to start without sign-in. | The pilot keeps SEC-04. |

**What "public" means:** anyone who has the address can see and change everything in the demo
organisation (load samples, decide, lock months, upload files). That is acceptable only because
the data is synthetic and the address is shared with the interviewer alone. **Never upload real
invoices to the demo.** If the address leaks, reload the samples or delete the service.

---

## 4. What the Free plan means for the demo

| Free plan limit | Effect on ITC Copilot | What we did |
|---|---|---|
| The service **sleeps after 15 minutes** without traffic | The first visit after a quiet spell takes about a minute while it wakes. | Open the address yourself a few minutes before the interview. |
| **No disk**; the filesystem is wiped on every restart, sleep and deploy | Uploaded files disappear. Months, matches, decisions and exports still work (they live in the database). Only *Check column mapping* on an old upload needs the file again. | That case shows a clear message (C10): "The original file is no longer stored on this server. Upload it again with Replace with corrected file." Sample data can be loaded again at any time. |
| **No Shell** and **no pre-deploy command** | The usual way to run migrations is not available. | Migrations run in the start command (C6). |
| The free database **expires 30 days after creation** (deleted 14 days later) and has **no backups** | The demo has a 30-day life. | Synthetic data only. To extend, create a new free database and point the service at it (section 8). |
| 512 MB memory, shared CPU | Fine for the sample files; large files (50,000 rows) may be slow. | Samples only on Free. |

---

## 5. Code changes (done)

None of these change how the app behaves locally (`start.ps1`, `start.sh`, Docker Compose).

| # | Change | Where |
|---|---|---|
| C1 | **FastAPI serves the built frontend** when `FRONTEND_DIST` is set: the files in it, and `index.html` for any other non-`/api` path (single-page app routing). `index.html` is sent with `Cache-Control: no-cache`; hashed files under `assets/` are cached for a year. Pages get a Content-Security-Policy (`default-src 'self'`, no inline scripts); the API keeps its stricter policy and `no-store`. Unknown `/api/...` paths still return JSON 404s; paths outside the folder are refused. | `backend/app/frontend.py`, `backend/app/main.py` |
| C2 | **A root `Dockerfile.render`** (multi-stage): stage 1, `node:22-alpine`, builds the frontend; stage 2 is the Python image plus the built pages, `scripts/`, `samples/` and the migrations. Runs as a non-root user. | `Dockerfile.render` |
| C3 | **Listens on Render's port** (`${PORT:-10000}`) and trusts Render's proxy headers (`--proxy-headers`, `FORWARDED_ALLOW_IPS=*`), so the app knows requests arrived over HTTPS. | `Dockerfile.render` |
| C4 | **Accepts Render's database URL.** Render gives `postgresql://...`; the settings rewrite `postgresql://` and `postgres://` to `postgresql+psycopg://` (the psycopg 3 driver). | `backend/app/settings.py` |
| C5 | **A root `.dockerignore`** keeps `.env`, local databases, uploads, `node_modules` and virtual environments out of the image. | `.dockerignore` |
| C6 | **Migrations in the start command** (`alembic upgrade head`) before the server starts, as the Free plan has no pre-deploy command. A failed migration stops the start, so Render keeps the previous version live. | `Dockerfile.render` |
| C7 | **`render.yaml` Blueprint** at the repository root: `plan: free` for the service and the database, `APP_ENV=demo` (section 6). | `render.yaml` |
| C8 | **Tests and CI:** URL rewrite; pages and API from one server (headers, deep links, JSON 404s, path traversal refused); demo mode; CI builds `Dockerfile.render`. | `backend/tests/unit/test_deployment.py`, `.github/workflows/ci.yml` |
| C9 | **First admin from settings** (for the pilot, which has sign-in): on start, `scripts/bootstrap_admin.py` creates the admin in `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` if it does not exist yet; never changes an existing account, never prints the e-mail or password. With either value empty (as in the demo) it does nothing. | `backend/scripts/bootstrap_admin.py` |
| C10 | **Clear message when an uploaded file is gone** (`409 FILE_NOT_STORED`) instead of a server error. | `backend/app/services/imports.py` |
| C11 | **Public demo mode** `APP_ENV=demo` (section 3): sign-in off, samples on, AI off, HTTPS-only cookies; refuses to start with AI on or samples off. | `backend/app/settings.py`, `backend/app/main.py`, `backend/app/api/deps.py` |

Checked locally on 13-12-2026 by running the image's start command against a fresh database:
migrations ran, `/`, `/runs/1/reconciliation` and the assets were served with the right
headers, and *Load this sample* produced a matched month. CI builds the Render image.

---

## 6. Blueprint (`render.yaml`)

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
        value: demo # no sign-in; HTTPS-only cookies and HSTS; refuses to start with AI on
      - key: DEMO_SAMPLES
        value: "true" # "Try it with sample data" on the Import page
      - key: DATABASE_URL
        fromDatabase:
          name: itc-copilot-db
          property: connectionString
      - key: AI_ENABLED
        value: "false" # must stay off: a public link must not spend an AI key
      - key: LOG_LEVEL
        value: INFO

databases:
  - name: itc-copilot-db
    region: singapore
    plan: free
    databaseName: itc
    user: itc
```

Nothing has to be typed in when the Blueprint is applied: there are no secrets.
`autoDeployTrigger: checksPass` waits for the GitHub checks (the CI workflow) before deploying.
`FRONTEND_DIST`, `SAMPLES_DIR`, `UPLOAD_DIR` and `FORWARDED_ALLOW_IPS` are set inside the image.

---

## 7. Deployment steps

### D0. Prepare the code (done)
Changes C1-C11 (section 5) are made, with tests, pushed to `main`, and CI builds the image.

### D1. Create the services on Render
1. Sign in to [render.com](https://render.com) with GitHub and give it access to the
   `itc-copilot` repository.
2. **New > Blueprint**, choose the repository and branch `main`; Render reads `render.yaml` and
   shows the web service and database it will create, both **Free**, in Singapore.
3. **Apply.** Render creates the database, builds the image (about 5 minutes the first time),
   runs the migrations and waits for `/api/health` to answer. The service shows **Live** and its
   address, for example `https://itc-copilot.onrender.com`.

### D2. Smoke test (about 5 minutes)
- [ ] `https://<address>/api/health` answers `"status": "ok"`, `"environment": "demo"`,
      database `ok`.
- [ ] `https://<address>/` opens the app directly (no sign-in page); the sidebar shows
      *Demo user* and *Demo Traders*.
- [ ] Import page: **Load this sample** on *One month, every kind of case* opens a matched month.
- [ ] Download a sample file and upload it to a new month by hand.
- [ ] *Accept all matched*, a decision, **Remind supplier**, **Export to Excel**, **Lock month**.
- [ ] The *Two months* sample: lock October, open November, see *Carried forward*.
- [ ] Insights opens. Live updates: decide in one tab, the summary changes in another.
- [ ] Leave the service idle for 20 minutes, open it again: it wakes in about a minute and the
      months are still there.

### D3. Hand over to the interviewer
Send only the address, for example by email:

> ITC Copilot: https://<address> (no sign-in needed). It runs on a free server, so the first
> page may take up to a minute to load. Start on the Import page with "Load this sample".

The README's "For reviewers" steps apply, starting at "Load sample data". Open the address
yourself shortly before the interview so it is awake.

### D4. After the interview
Delete the web service and the database in the dashboard (or leave them; the database expires
on its own after 30 days). Deleting is the way to "lock" the demo: it has no sign-in.

---

## 8. Operating it

| Need | On Render |
|---|---|
| Logs | Service **Logs** tab (JSON lines; GSTINs masked). |
| Health | `healthCheckPath: /api/health`; Render restarts the service if it stops answering. |
| Deploy failures | Render's notification e-mails for failed deploys. If migrations fail, the new version does not start and the previous one stays live. |
| Roll back | **Rollback** to a previous deploy in the dashboard. Migrations only move forward. |
| Start the demo afresh | *Load this sample* again creates a fresh version of the sample month (a locked month must be unlocked first). For a completely clean start, create a new free database and point `DATABASE_URL` at it (next row). |
| Database about to expire | The dashboard shows the expiry date (30 days after creation). To keep the demo: create a new free database in Singapore, copy its *Internal Database URL* into the service's `DATABASE_URL`, save. The service restarts and runs the migrations on the empty database; load the samples again. |
| Uploaded file gone | Expected on Free after a restart; the app says "Upload it again with Replace with corrected file." |

---

## 9. Security checklist (demo)

- [x] **Synthetic data only.** No sign-in, no backups, data stored in Singapore: no real
      invoices or real GSTINs on this setup, ever.
- [x] AI off and enforced: the app refuses to start in demo mode with AI on, and no AI key is
      configured on Render.
- [x] `.env` and local databases are kept out of the image (`.dockerignore`).
- [x] HTTPS-only cookies and HSTS in demo mode.
- [ ] Share the address only with the interviewer; delete the services afterwards (D4).
- [ ] Database reachable only through the internal URL; restrict its external access in the
      database's access-control settings.
- [ ] Render account: two-factor sign-in.

---

## 10. Later: moving to the pilot (paid plan, sign-in on)

The same code runs on paid plans; only `render.yaml` changes:

| Change | Why |
|---|---|
| `APP_ENV=production`, `DEMO_SAMPLES=false` | Sign-in required (the app refuses to start without it); no sample card. |
| `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` with `sync: false` (entered in the dashboard) | Creates the first admin on start (C9). |
| `GROQ_API_KEY` with `sync: false`, `AI_ENABLED=true` | AI explanations, once signed-in users only can reach them. |
| `plan: 0.5c-512mb` ($7) or `1c-2g` ($25) for the service | Always on; room for large files. |
| A `disk:` (`mountPath: /var/data`, 5-10 GB, $0.25/GB) and `UPLOAD_DIR=/var/data/uploads` | Uploaded files survive restarts. One instance and a short outage on each deploy. |
| `preDeployCommand: alembic upgrade head` (and remove it from the start command) | Runs migrations once per deploy, before the new version takes traffic. |
| Database `plan: 0.1c-256mb` ($6) or `0.5c-1g` ($19) | No expiry; point-in-time recovery. |

About $14/month always on, about $47/month for the pilot (prices 13-12-2026). Before real data:
data location (Singapore is outside India; confirm under the Digital Personal Data Protection
Act 2023 and state it in the terms, [legal/ai-provider-disclosure.md](legal/ai-provider-disclosure.md)),
Groq's data-retention terms (architecture 8.10), a restore test (operations.md section 5),
alerts and a custom domain.

---

## 11. Risks and things to verify

| Risk / unknown | Plan |
|---|---|
| Anyone with the address can use and change the demo | Share it only with the interviewer; synthetic data only; delete the services afterwards. |
| Someone uploads many large files to fill the free database | Low risk for a short, privately shared demo; uploads are capped at 25 MB and 50,000 rows. Delete or recreate the database if it happens. |
| Interviewer meets the one-minute wake-up | Open the address shortly before; mention it in the hand-over message. |
| Event stream (live updates) cut by Render's proxy after some time | The app sends a keep-alive every 15 s and the page reconnects; verify in D2. |
| Free database expiry (30 days) | Section 8; nothing is lost that cannot be reloaded. |
| Render prices or plan names change | Re-check render.com/pricing before creating services. |

---

## 12. Task list

| Step | Task | Status |
|---|---|---|
| D0 | Code changes C1-C11, `Dockerfile.render`, `render.yaml`, tests, CI | [x] |
| D1 | Blueprint applied on Render (Singapore, Free) | [ ] |
| D2 | Smoke test passed | [ ] |
| D3 | Address sent to the interviewer | [ ] |
| D4 | Services removed after the interview | [ ] |

Sources: [Render pricing](https://render.com/pricing),
[Blueprint reference](https://render.com/docs/blueprint-spec),
[Free instances](https://render.com/docs/free), [Regions](https://render.com/docs/regions),
[Free Postgres expiry](https://render.com/changelog/free-postgresql-instances-now-expire-after-30-days-previously-90),
[Postgres connections](https://render.com/docs/postgresql-creating-connecting),
[Persistent disks](https://render.com/docs/disks),
[Static site rewrites](https://render.com/docs/redirects-rewrites).
