# ITC Copilot

GST Input Tax Credit reconciliation for non-expert accounts staff: the system matches the
Purchase Register against GSTR-2B / IMS, AI (Groq) explains and suggests, the human decides.

**Status:** Phases 0-7 of the [implementation plan](docs/implementation-plan.md) are built (the pilot, CA rulings and hosting are still to do), plus post-MVP Phase 8: automatic import from Tally / SAP through the [pickup agent](agent/README.md).

## For reviewers: try it in 5 minutes

**1. Start it** (needs [uv](https://docs.astral.sh/uv/getting-started/installation/) and
[Node.js 22+](https://nodejs.org); uv installs the right Python by itself):

| System | Command (from this folder) |
|---|---|
| Windows | `powershell -ExecutionPolicy Bypass -File .\start.ps1` |
| macOS / Linux | `sh start.sh` |
| Docker | `docker compose up --build`, then open http://localhost:8080 |

The script installs everything, prepares a local SQLite database, starts the app and opens
**http://localhost:5173**. No account, API key or real data is needed; AI explanations are
off, so rule-based explanations are shown.

**2. Load sample data.** On the Import page, under **Try it with sample data**, click
**Load this sample** on *One month, every kind of case*. The month is imported and matched,
and the results open. To try the upload yourself, download the two files from the same card
(or take [`samples/purchase_register.csv`](samples/purchase_register.csv) and
[`samples/gstr2b.json`](samples/gstr2b.json)), start **November 2026** with GSTIN
**27ZZZCB0001B1Z1**, and drop them in.

**3. Things to try:** *Accept all matched*; open **Details** on a red row; **Remind
supplier**; **Export to Excel**; **Lock month**; the *Two months: carry-forward* sample
(lock October, then open November); **Insights**. A guided tour is in
[docs/demo-script.md](docs/demo-script.md) and a plain-language guide in
[docs/user-guide.md](docs/user-guide.md).

All sample data is synthetic: every PAN starts with `ZZZ`.

## Documents

| Document | What it is |
|---|---|
| [docs/problemStatement.txt](docs/problemStatement.txt) | The problem |
| [docs/context.md](docs/context.md) | Problem context: persona, domain, constraints |
| [docs/architecture.md](docs/architecture.md) | Design (v2) |
| [docs/edge-case.md](docs/edge-case.md) | Corner scenarios |
| [docs/implementation-plan.md](docs/implementation-plan.md) | Phases 0-7 |
| [docs/decisions/](docs/decisions/) | Open decisions D1-D10 and CA rulings |
| [docs/gstr2b-sample-format.md](docs/gstr2b-sample-format.md) | Sample GSTR-2B JSON format |
| [docs/operations.md](docs/operations.md) | Running it: environments, sign-in, secrets, backups, alerts, runbook |
| [docs/deployment-plan.md](docs/deployment-plan.md) | Deploying to Render (Free plan): one service for pages and API, `render.yaml`, steps |
| [docs/user-guide.md](docs/user-guide.md) | Plain-language guide for accounts staff |
| [agent/README.md](agent/README.md) | Pickup agent: automatic import from Tally / SAP exports |
| [evals/README.md](evals/README.md) | AI evaluation set and results |
| [samples/README.md](samples/README.md) | Golden datasets and expected results |

## Run locally

### With Docker (PostgreSQL + backend + frontend)

```bash
cp .env.example .env        # optional; defaults work without it
docker compose up --build
```

- App: http://localhost:8080
- API docs: http://localhost:8080/api/docs
- Health: http://localhost:8080/api/health

### Without Docker (SQLite)

Needs [uv](https://docs.astral.sh/uv/) and Node.js 22+.

```bash
# Terminal 1: backend on :8000
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload

# Terminal 2: frontend on :5173 (proxies /api to :8000)
cd frontend
npm install
npm run dev
```

### Sign-in

Locally (`APP_ENV=local`) sign-in is off and everything runs as one default admin. To try
sign-in locally, set `AUTH_ENABLED=true` and create a user (the password is asked for and
never shown):

```bash
cd backend
uv run python -m scripts.create_user --org "Demo Traders" --email you@example.com --name "You" --role ADMIN
```

Staging and production always require sign-in; see [docs/operations.md](docs/operations.md).
The public demo (`APP_ENV=demo`, [docs/deployment-plan.md](docs/deployment-plan.md)) has no
sign-in, sample data only and AI off.

## Checks (same as CI)

```bash
# backend
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest

# frontend
cd frontend
npm run lint && npm run typecheck && npm test && npm run build
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) also runs migrations against
PostgreSQL, a gitleaks secret scan over the full history, and builds the Docker images.

## Golden datasets

Synthetic sample files with expected results live in [samples/golden](samples/golden).
They are generated, never edited by hand:

```bash
cd backend
uv run python -m scripts.generate_golden_samples
```

## Rules for contributors

- Never commit `.env`, API keys, customer data or real GSTINs. Sample data uses PANs
  starting with `ZZZ`.
- Never log raw invoice rows or AI prompts; log IDs and counts
  ([backend/app/logging_config.py](backend/app/logging_config.py) drops and masks them).
- See the definition of done in
  [implementation-plan.md section 7](docs/implementation-plan.md#7-definition-of-done-every-task).

## Layout

```text
backend/     FastAPI app (app/), Alembic migrations, tests, scripts
frontend/    React + TypeScript (Vite)
samples/     Golden datasets (generated)
evals/       AI evaluation set (Phase 7)
docs/        Problem, architecture, plan, edge cases, decisions
```
