# Operations guide (Phase 6)

Status: draft. The application-side controls below are built and tested. The hosting
items (staging/production environments, secrets manager, backups, alerting) are **not
set up yet**; they wait for the hosting decision (implementation plan section 8).

This guide covers the minimum needed to run ITC Copilot safely with real data.

---

## 1. Environments

| | Local | Public demo | Staging | Production |
|---|---|---|---|---|
| `APP_ENV` | `local` | `demo` | `staging` | `production` |
| Sign-in | off (one default admin) | off (one *Demo user*) | **always on** | **always on** |
| Cookies | plain HTTP allowed | Secure (HTTPS only) | Secure (HTTPS only) | Secure (HTTPS only) |
| Database | SQLite or Docker PostgreSQL | Render Postgres (Free) | Managed PostgreSQL | Managed PostgreSQL |
| Data | synthetic only | **built-in samples only** | synthetic or consented pilot data | customer data |

- The backend **refuses to start** in staging or production if `AUTH_ENABLED=false`, and in
  demo if `AI_ENABLED=true` or `DEMO_SAMPLES=false` (see [deployment-plan.md](deployment-plan.md)).
- Staging must use the same images, settings (apart from secrets and URLs) and migrations
  as production. Promote the same build from staging to production.
- Run migrations before starting a new version: `uv run alembic upgrade head`.
- Matching and AI jobs run inside the API process, and live updates use an in-process event
  broker: run **one** API process (several workers need a shared event channel, such as
  PostgreSQL LISTEN/NOTIFY, first).

## 2. HTTPS, headers and cookies

- Terminate TLS at the load balancer or reverse proxy; redirect HTTP to HTTPS.
- The API adds `Strict-Transport-Security` (demo/staging/production), `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and for API responses
  `Cache-Control: no-store` and a deny-all `Content-Security-Policy`.
- Serve the frontend and `/api` from the **same origin** (as the Docker/nginx setup does).
  The session cookie is `HttpOnly`, `SameSite=Strict`, path `/api`, and `Secure` outside
  local/test. Changing requests must also carry the `X-ITC-Client` header (CSRF defence);
  do not enable CORS for other origins.

## 3. Sign-in and users (SEC-04)

- Users and organisations are created on the server:

  ```bash
  cd backend
  uv run python -m scripts.create_user --org "Acme Traders" --email priya@acme.example \
      --name "Priya" --role USER          # or --role ADMIN
  ```

  The password is asked for without echo (or read from `ITC_NEW_PASSWORD` in automation);
  it is never printed or logged. Minimum 10 characters. Running the command again for the
  same e-mail resets the password and role.
- Roles: `USER` (import, match, decide, remind, lock, export) and `ADMIN` (also unlock a
  month, with a reason).
- Passwords are stored as scrypt hashes; sessions as SHA-256 hashes of random tokens.
  Sessions last `SESSION_HOURS` (default 12). Five failed sign-ins for one e-mail within 15
  minutes block further attempts for that window.
- To disable a user, set `app_user.active = false` (a script for this is a follow-up).

### Import tokens (Phase 8)

The pickup agent signs in with an import token instead of a password. Admins create one per
computer under Settings > Automatic import; it is shown once and stored only as a hash. Tokens
work only for automatic import. Revoke a token when a computer is replaced or may be
compromised; "Last used" shows tokens that are no longer in use. Tokens act for the admin who
created them: if that admin is deactivated, their tokens stop working.

## 4. Secrets and encryption

- Secrets (`GROQ_API_KEY`, `DATABASE_URL` password) come from the hosting platform's secrets
  manager as environment variables. Never put them in images, the repository, the client
  bundle or the database. `.env` is for local use only and is git-ignored.
- Encryption at rest: use the managed database's storage encryption and an encrypted volume
  or bucket for `UPLOAD_DIR` (raw uploaded files). Database backups must be encrypted too.
- Rotate `GROQ_API_KEY` if it may have leaked; the app reads it at start-up.

## 5. Backups and restore (to set up with hosting)

- Daily automated database backups with point-in-time recovery (managed PostgreSQL), kept
  for the organisation's retention period (GST records: several years; confirm with the CA).
- Back up `UPLOAD_DIR` with the same retention (the audit trail refers to original files).
- **Restore test** before the pilot and every quarter after it:
  1. restore the latest backup into a scratch database;
  2. run `uv run alembic upgrade head` against it (must be a no-op);
  3. start the API against it with `APP_ENV=staging`, sign in, open a locked month, export
     it and compare the totals with the production export of the same month;
  4. record the date, backup age and result in the runbook log.

## 6. Monitoring and alerts (to set up with hosting)

The backend writes one JSON log line per event; invoice data and AI prompts are never
logged, and GSTINs are masked. Alert on:

| Signal | Log / source | Suggested alert |
|---|---|---|
| Server errors | HTTP 5xx in access logs | > 1% of requests over 10 min |
| AI answers rejected | `"msg": "ai call"` with `outcome` not `OK` (number check, schema...) | > 20% of calls over 30 min |
| AI calls failed | `"msg": "ai call failed"` with `reason` (`RATE_LIMIT`, `TIMEOUT`, `CONNECTION`, `HTTP_5xx`) | sustained for 15 min |
| Daily limit reached | `"msg": "ai run finished"` with `status` `PAUSED` | any |
| Model not found | `"msg": "ai model not found"` (error level) | any (model deprecated) |
| Automatic import failing | `AUTO_IMPORT` audit events stop for a token that normally sends monthly | no file for 2 days after month end |
| Sign-in attacks | `SIGN_IN_FAILED` responses (401) and 429 on `/api/auth/login` | spikes |
| Matching failures | `recon_run.match_error` set | any |

Use the platform's error tracker for unhandled exceptions; its event payloads must be
scrubbed the same way as the logs (no request bodies).

## 7. Runbook entries

- **A month must be changed after locking:** an admin opens the month and clicks
  *Unlock*, giving a reason. Decisions made afterwards are marked "after unlock". Lock it
  again when done; open items are rebuilt at that lock. If a later month already matched
  this month's invoices, replacing this month's files is blocked until the later month is
  unlocked too, and the later month must be matched again afterwards.
- **Groq down or daily limit hit:** reconciliation continues with rule-based explanations;
  users can click *Try AI again* later.
- **Model deprecated:** set `GROQ_PRIMARY_MODEL` / `GROQ_SECONDARY_MODEL` to supported models
  and restart.
- **Parser fails on a new GSTR-2B format:** keep the file (it is stored under a generated
  ID), add a synthetic sample of the new shape to `samples/`, fix the parser, re-import.

## 8. Data retention

Raw files, runs and the audit log are kept until the organisation's retention period ends
(not automated yet). The audit log is append-only in the application: no code path updates
or deletes it (checked by a test).
