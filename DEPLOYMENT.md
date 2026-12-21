# Production deployment

```
 Browser ──▶ Cloudflare Pages (static React build)
    │
    └──HTTPS (CORS)──▶ Render web service "vacation-api" (FastAPI, Docker) ──▶ Render PostgreSQL 17
                                │                                               ▲   (private network)
                                └─ publish request.decided ─▶ CloudAMQP ─▶ Render worker "vacation-worker"
                                                              (amqps://)     (notifications + fake email)
```

| Piece | Where | Config in this repo |
|---|---|---|
| Frontend | Cloudflare Pages | `frontend/` (`.node-version`, `public/_headers`, `.env.production.example`) |
| API | Render web service (Docker) | `render.yaml`, `backend/Dockerfile` |
| Worker | Render background worker (same image) | `render.yaml` (`dockerCommand: python -m app.worker`) |
| Migrations + demo seed | Render pre-deploy command of the API | `render.yaml` (`preDeployCommand`) |
| People worker | Render background worker (paid file) or a process in the API container (free file) | `dockerCommand: python -m app.people_worker`, `backend/start-all.sh` |
| PostgreSQL 17 | Render Postgres | `render.yaml` (`databases:`) |
| RabbitMQ | CloudAMQP | URL entered in Render (secret) |

### Two Render Blueprints

| File | Cost | Layout | Migrations |
|---|---|---|---|
| `render.yaml` (default, **free demo**) | $0 | ONE free web service runs the API, the notification worker and the People worker (`backend/start-all.sh`, workers are restarted if they exit) + free Postgres 17 | at container start, before the API starts; a Postgres advisory lock prevents concurrent runs |
| `render.production.yaml` | about $27/month | separate API web service + two background workers + paid Postgres with backups | pre-deploy command, once per deploy |

Free limits: the service sleeps after about 15 minutes without traffic (the next request takes about 1 minute to wake it), and the free database is deleted after 30 days. To use the production layout, enter `render.production.yaml` in the **Blueprint Path** field when creating the Blueprint. Everything below applies to both; where the free file differs, it says so.

Local development is unchanged: `docker compose up --build` (see README). `docker-compose.yml` is for local use only.

## Cost (approximate, check the dashboards)

- `render.yaml`: $0 (Render free plan; CloudAMQP and Cloudflare Pages free plans).
- `render.production.yaml`: API Starter + 2 × Worker Starter + Postgres `basic-256mb`, roughly $27/month, billed pro rata. Delete the services and the database when you're done.

## Order of steps

1. CloudAMQP: create the broker and copy its URL.
2. Render: create everything from the Blueprint, pasting the broker URL, the frontend origin and a demo password.
3. Cloudflare Pages: build the frontend with the API URL.
4. If the Pages URL turned out different from what you entered in step 2, fix `CORS_ORIGINS` on Render.
5. Verify (smoke test).

You need the frontend URL in step 2 and the API URL in step 3. Both are predictable: Render gives `https://<service-name>.onrender.com` (with a random suffix if the name is taken) and Pages gives `https://<project-name>.pages.dev`. Pick the names first, and if a guess is wrong just fix the variable afterwards (step 4).

---

## 1. CloudAMQP (RabbitMQ)

1. Sign up at cloudamqp.com and click **Create New Instance**.
2. Fill in:
   - **Name:** `vacation-mgmt`
   - **Plan:** the free plan works for this app. It may run *LavinMQ*, which speaks the same AMQP 0-9-1 protocol, so the code doesn't change. Choose a paid "RabbitMQ" plan if you need RabbitMQ itself or more connections and throughput.
   - **Region:** `AWS eu-central-1 (Frankfurt)`, the same region as Render below, for low latency.
3. Open the instance. Under **AMQP details**, copy the URL that starts with **`amqps://`** (TLS), in the form `amqps://user:password@host/vhost`. This is `RABBITMQ_URL`. It's a secret: don't commit it or put it in Cloudflare.

The queue (`vacation.request_decided`, durable) is created automatically by the API and the worker. Nothing to set up in the broker.

## 2. Render (API, worker, PostgreSQL)

1. Sign up at render.com with GitHub and allow Render to access `dabloop/vacation-management-system`.
2. **New → Blueprint**, then select the repository.
3. **Branch:** the branch that contains `render.yaml` (`claude/optimistic-archimedes-3tef4x` until it's merged, then `main`). Every push to that branch redeploys. Changes outside `backend/` don't trigger a redeploy (`buildFilter`).
4. **Blueprint name:** `vacation-mgmt`. Render reads `render.yaml` and lists what it will create:
   - `vacation-db`: PostgreSQL 17, plan `basic-256mb`, Frankfurt. Persistent storage and backups. No public access (`ipAllowList: []`); only services in the same Render account and region can reach it.
   - `vacation-api`: web service, Docker, plan Starter, health check `/health/live`.
   - `vacation-worker`: background worker, Docker, plan Starter.
5. Render asks for every value marked `sync: false`:

   | Service | Variable | Value |
   |---|---|---|
   | vacation-api | `RABBITMQ_URL` | the `amqps://` URL from step 1 |
   | vacation-api | `CORS_ORIGINS` | frontend origin, e.g. `https://vacation-timeoff.pages.dev`. Exact scheme and host, no path, no trailing slash. Separate several origins with commas. |
   | vacation-api | `DEMO_PASSWORD` | password for the 7 demo accounts, at least 8 characters (see "Demo data") |
   | vacation-worker | `RABBITMQ_URL` | the same `amqps://` URL *(production file only; the free file has no separate worker)* |

6. Click **Apply**. Render creates the database, builds the Docker image once per service and deploys. For the API, each deploy goes:
   1. build image,
   2. **pre-deploy:** `alembic upgrade head && python -m app.seed`, run once in a separate container,
   3. start the new instance, wait for `/health/live` to return 200, then switch traffic to it (zero downtime).

   If the pre-deploy command fails (bad migration, bad settings), the deploy stops and the previous version keeps serving.
7. Open **vacation-api** and copy its URL, e.g. `https://vacation-api.onrender.com`. Check it: `https://vacation-api.onrender.com/health` should return `{"status":"ok"}` (this endpoint also checks the database). API docs are at `/docs`.

### Values Render sets for you

| Variable | Source |
|---|---|
| `DATABASE_URL` | `fromDatabase: connectionString`, the **internal** URL (private network, not reachable from the internet). The app converts `postgresql://` to the psycopg 3 driver itself. |
| `JWT_SECRET` | `generateValue: true`, a random 256-bit value made once at creation. It's never in git. |
| `ENVIRONMENT=production` | turns on the startup checks below |

### Production startup checks (`backend/app/config.py`)

With `ENVIRONMENT=production`, a process refuses to start, with a readable error in the Render logs, if:

- `DATABASE_URL` or `RABBITMQ_URL` isn't set, or points at localhost (API and worker);
- `JWT_SECRET` is missing, shorter than 32 characters, or a known placeholder/leaked value (API);
- `CORS_ORIGINS` is missing, `*`, or not `https://` (API);
- `SEED_DEMO_DATA=true` without a `DEMO_PASSWORD` of at least 8 characters (pre-deploy seed).

> **Security note:** an earlier commit had a hardcoded JWT secret in `backend/app/config.py`. It's in the git history, so treat it as public. It has been removed, production rejects it, and Render generates a new one.

## People service (vacation balances)

**Not connected yet: the real People API's URL, credentials and contract are needed.** Read [docs/PEOPLE_INTEGRATION.md](docs/PEOPLE_INTEGRATION.md) first. Never deploy `people_mock`, or point production at it; both are refused at startup.

| Variable | Where | Value |
|---|---|---|
| `PEOPLE_API_URL` | free file: vacation-api. Paid file: vacation-people-worker | `https://` URL of the real service |
| `PEOPLE_API_TOKEN` | same service | bearer token, if People requires one |

- **An existing Blueprint doesn't ask for new `sync: false` variables.** Add them by hand under the service's **Environment**.
- While `PEOPLE_API_URL` is empty, everything else works. Deductions wait in `people_deductions`, the log says `PEOPLE_API_URL is not set`, and the Deductions page says the worker never ran.
- Once it's set, the worker sends **all** waiting jobs. Check them on the Deductions page first.

## 3. Cloudflare Pages (frontend)

1. Cloudflare dashboard: **Workers & Pages → Create → Pages** tab, then **Connect to Git**, then select the repository.
2. **Set up builds and deployments:**

   | Setting | Value |
   |---|---|
   | Project name | e.g. `vacation-timeoff`. This decides the URL `https://vacation-timeoff.pages.dev`, which must match `CORS_ORIGINS`. |
   | Production branch | the same branch Render deploys |
   | Framework preset | `None` (or `Vite`) |
   | Build command | `npm run build` |
   | Build output directory | `dist` |
   | Root directory (Advanced) | `frontend` |

3. **Environment variables (advanced).** Set these for **Production** and **Preview**:

   | Variable | Value | Notes |
   |---|---|---|
   | `VITE_API_URL` | `https://vacation-api.onrender.com` | API origin, no trailing slash, no `/api` |
   | `NODE_VERSION` | `22` | also pinned by `frontend/.node-version` |
   | `VITE_SHOW_DEMO_ACCOUNTS` | `false` *(optional)* | hides the "Demo accounts" panel on the login page |
   | `VITE_DEMO_PASSWORD` | *(optional)* | only for a **public** demo: the same value as Render's `DEMO_PASSWORD`, so the panel's buttons fill in the right password |

   `VITE_*` values are compiled into public JavaScript. Never put database or RabbitMQ URLs, `JWT_SECRET`, or a private password here.

4. **Save and Deploy.** Cloudflare runs `npm ci && npm run build` in `frontend/` and serves `dist/`:
   - `public/_headers` adds security headers and long caching for hashed `/assets/*`.
   - Pages serves `index.html` for unknown paths (no `404.html`), so deep links like `/calendar` work.
5. **Changing a `VITE_*` variable needs a rebuild:** go to **Deployments → ⋯ → Retry deployment**.

### Alternative: Cloudflare Workers (static assets), the setup actually connected today

The repository is currently connected to a **Worker** named `vacation-management-system` (GitHub check "Workers Builds: vacation-management-system"), not a Pages project. Workers Builds runs `npx wrangler deploy` (production branch) or `npx wrangler versions upload` (other branches, previews) from the project's **root directory**, which defaults to the repo root.

- The repo root has `wrangler.jsonc` for exactly that: its `build.command` runs `npm ci` and `npm run build` in `frontend/`, and `frontend/dist` is served as static assets with SPA fallback. No build command is needed in the dashboard. (Before this file existed, every Workers build failed with wrangler's "Missing entry-point" error because there was no config at the root.)
- If the dashboard's root directory is set to `frontend` instead, `frontend/wrangler.jsonc` is used; it also builds by itself (`npm ci && npm run build`).
- **Build variables** (Settings → Build → Variables and secrets): `VITE_API_URL` (the Render API origin, e.g. `https://<your-service>.onrender.com`) and the optional `VITE_*` values below. They are compiled into the bundle, so a change needs a new build. Without `VITE_API_URL` the site loads but every API call goes to `/api` on workers.dev and fails.
- **CORS on Render:** add the Worker URL (`https://vacation-management-system.<account-subdomain>.workers.dev`) to `CORS_ORIGINS`. Preview URLs look like `https://<version-prefix>-vacation-management-system.<account-subdomain>.workers.dev`; allow them with `CORS_ORIGIN_REGEX`, e.g. `^https://([a-z0-9-]+-)?vacation-management-system\.<account-subdomain>\.workers\.dev$`.
- This repo's Worker is actually configured (Settings → Build) with root directory `/frontend`, build command `npm run build` and deploy command `npx wrangler preview` (Worker Previews, open beta). That command refuses a config without a `previews` block, which is why every preview build failed after a successful build; `frontend/wrangler.jsonc` now has `"previews": {}`.
- CI (`.github/workflows/ci.yml`) runs the same `wrangler deploy --dry-run` from the repo root, so a broken Cloudflare build shows up there too.

## 4. Fix the cross-origin link if needed

If the real Pages URL differs from what you entered: Render → **vacation-api → Environment**, set `CORS_ORIGINS` to the exact Pages origin and **Save, rebuild and deploy**. If the Render URL differs: Pages → **Settings → Environment variables**, fix `VITE_API_URL`, then **Retry deployment**.

**Preview deployments** (`https://<hash>.vacation-timeoff.pages.dev`) are a different origin. To let them call the production API, add on vacation-api:
`CORS_ORIGIN_REGEX` = `^https://[a-z0-9-]+\.vacation-timeoff\.pages\.dev$`.

**Custom domains** (optional): Pages → **Custom domains**, and Render → vacation-api → **Settings → Custom Domains**. Then update `CORS_ORIGINS` and `VITE_API_URL` to the new origins.

## 5. Verify

Automated check through the real UI, using Playwright:

```bash
npm i -D playwright && npx playwright install chromium      # once, anywhere
FRONTEND_URL=https://vacation-timeoff.pages.dev \
API_URL=https://vacation-api.onrender.com \
DEMO_PASSWORD='<DEMO_PASSWORD from Render>' \
node scripts/smoke-test.mjs
```

It checks, in order: API and database health; the SPA and a deep link; employee login (a real cross-origin call, so CORS is tested); employee creates a request; manager approves it in the UI; the calendar contains it; the worker turns the RabbitMQ event into a notification the employee sees in the bell menu. It leaves one approved request with notes "smoke test …", 400+ days in the future.

To check by hand: log in as `noa@company.test`, create a request, log out, log in as `manager@company.test`, approve it, open the **Calendar**, log back in as Noa and open the bell. The notification appears within about 15 s (the polling interval).

---

## Environment variable reference

### Backend (Render: vacation-api and vacation-worker)

| Variable | API | Worker | Required in prod | Default (dev only) | Meaning |
|---|---|---|---|---|---|
| `ENVIRONMENT` | ✓ | ✓ | `production` | `development` | turns on the production checks |
| `DATABASE_URL` | ✓ | ✓ | ✓ | local Postgres | `postgres://`, `postgresql://` or `postgresql+psycopg://` |
| `RABBITMQ_URL` | ✓ | ✓ | ✓ | local RabbitMQ | `amqp://` or `amqps://` (TLS) |
| `JWT_SECRET` | ✓ | | ✓ (≥32 chars) | none: required everywhere | HS256 signing key |
| `JWT_EXPIRE_MINUTES` | ✓ | | | `60` | token lifetime |
| `CORS_ORIGINS` | ✓ | | ✓ (https) | `http://localhost:5173` | comma-separated exact origins |
| `CORS_ORIGIN_REGEX` | ✓ | | | none | extra allowed origins (preview URLs) |
| `SEED_DEMO_DATA` | pre-deploy | | | `true` in dev, `false` in prod | create demo users and requests if the DB has no users |
| `DEMO_PASSWORD` | pre-deploy | | if seeding | `password123` in dev | demo accounts' password |
| `LOG_LEVEL` | ✓ | ✓ | | `INFO` | Python log level |
| `WEB_CONCURRENCY` | ✓ | | | `1` | uvicorn worker processes per instance |
| `PORT` | ✓ | | | `8000` | set by Render |
| `FORWARDED_ALLOW_IPS` | ✓ | | | `*` (image) | trust `X-Forwarded-*` from the platform proxy |

### Frontend (Cloudflare Pages, build time)

| Variable | Required | Meaning |
|---|---|---|
| `VITE_API_URL` | ✓ | API origin. When unset, the app calls same-origin `/api` (local Vite proxy and nginx). |
| `NODE_VERSION` | recommended | `22` |
| `VITE_SHOW_DEMO_ACCOUNTS` | | `false` hides the login page's demo panel |
| `VITE_DEMO_PASSWORD` | | password shown and filled in by the demo panel (public!) |

## Demo data

The pre-deploy command runs `python -m app.seed` after migrations. It creates 7 demo users (`manager@company.test`, `manager2@…`, `noa@…`, `daniel@…`, `yael@…`, `omer@…`, `tamar@…`) and sample requests, **only if the users table is empty**. Later deploys do nothing. Changing `DEMO_PASSWORD` afterwards does **not** change existing passwords.

- **Forgot or changed the demo password?** Set `DEMO_PASSWORD` to the password you want, add `DEMO_RESET_PASSWORDS=true`, then Save, rebuild and deploy. All 7 demo accounts get that password. Remove `DEMO_RESET_PASSWORDS` afterwards.
- **Public demo** (e.g. a portfolio or assignment): set `DEMO_PASSWORD` and the same `VITE_DEMO_PASSWORD`. Anyone can log in.
- **Private:** use a strong `DEMO_PASSWORD`, set `VITE_SHOW_DEMO_ACCOUNTS=false`, and share the password privately.
- **No demo data:** set `SEED_DEMO_DATA=false` on vacation-api *before the first deploy*. The app currently has no user sign-up or admin screen, so you'd create users with SQL or a script.

## Migrations

- They run **only** in the API's pre-deploy command, once per deploy, never on API or worker startup, so several instances never race to migrate. The worker doesn't migrate.
- Add a migration locally: `cd backend && alembic revision --autogenerate -m "..."`. Review the file, commit, push. The next deploy applies it before the new code takes traffic.
- Keep migrations backward compatible (add columns before using them, drop them a release later): during the switch, the old code briefly runs against the new schema.
- Run one by hand: Render → vacation-api → **Shell** → `alembic current`, `alembic upgrade head`, or `alembic downgrade -1` (careful: a downgrade can drop data).

## Health checks, restarts and logging

- **API:** Render checks `/health/live` (no database access) for zero-downtime deploys and restarts the instance if it stops answering. `/health` also runs `SELECT 1`; use it for external monitoring. On SIGTERM, uvicorn finishes in-flight requests (20 s grace).
- **Worker:** Render restarts it if the process exits. The worker never exits on broker problems. On any connection or channel error it reconnects with backoff (1, 2, 4 … 30 s). Unacknowledged messages go back to the queue. On SIGTERM it closes the connection cleanly. Duplicate deliveries are harmless (unique notification per request).
- **Publishing:** if RabbitMQ is unreachable when a manager decides, the decision still succeeds. The API retries the publish 4 times over about 8 s, then logs `NOTIFICATION LOST …`. Search the logs for that string. The full fix (transactional outbox) is listed in the README.
- **Logs:** Render → service → **Logs**: timestamped `LEVEL logger: message` lines on stdout, uvicorn access logs, and `[fake email]` lines from the worker. Passwords and tokens are never logged.
- **Database:** Render Postgres → **Info** (connections, storage) and **Recovery** (backups and point-in-time restore on paid plans).

## Rotating secrets

| Secret | How | Effect |
|---|---|---|
| `JWT_SECRET` | vacation-api → Environment → **Generate** a new value → Save and deploy | all users are logged out |
| Database password | Render Postgres → **Info → Credentials**. `DATABASE_URL` updates through `fromDatabase`; redeploy both services. | |
| RabbitMQ password | CloudAMQP → instance → **Rotate password**, then update `RABBITMQ_URL` on both services | messages in the queue are kept |

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Login says "Can't reach the server", and the browser console shows a CORS error | `CORS_ORIGINS` doesn't exactly match the page origin (scheme, host, no trailing slash). Fix it on vacation-api and redeploy. |
| Login calls go to `https://xxx.pages.dev/api/...` and get 404/405 | `VITE_API_URL` wasn't set at build time. Set it and **Retry deployment**. |
| API deploy fails at "pre-deploy" | Read the log. Usually `DATABASE_URL`, a migration, or `DEMO_PASSWORD` too short. The previous version is still live. |
| API crashes with `Invalid configuration` | The message lists exactly which variable is wrong. |
| No notifications | vacation-worker logs: `RabbitMQ error … reconnecting` means a wrong `RABBITMQ_URL` (it must be identical on both services). In the API logs, `NOTIFICATION LOST` means the broker was down at publish time. |
| First request after a while is slow | Starter instances don't sleep. Check the instance plan isn't "Free". |

## Shutting down

Render dashboard: delete **vacation-api**, **vacation-worker** (production file only) and **vacation-db** (Settings → Delete), then the Blueprint itself. Deleting a Blueprint doesn't delete its resources. Optionally delete the Cloudflare Pages project and the CloudAMQP instance.
