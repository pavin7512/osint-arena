# Deployment Guide — Zero-Cost Free-Tier Setup

This guide deploys PHOTO OSINT ARENA for free:

| Part | Provider | Plan |
|---|---|---|
| Frontend (static HTML/CSS/JS) | Netlify | Free |
| Backend (FastAPI) | Render | Free web service |
| Database (PostgreSQL) | Supabase | Free |
| Image storage (private bucket) | Supabase Storage | Free |
| Source code | GitHub | Free |

No paid domain is needed: the free `*.netlify.app` and `*.onrender.com` hostnames work. Provider limits and dashboards change over time; verify the current free-tier limits before the event.

**Order of work:** GitHub → Supabase → Render → Netlify → final Render env update → setup and checks.

```
Netlify (https://<site>.netlify.app)  ──HTTPS API calls──▶  Render (https://<service>.onrender.com)
                                                                  │
                                                                  ├──▶ Supabase PostgreSQL (pooler, SSL)
                                                                  └──▶ Supabase Storage (private bucket)
```

---

## 1. Push the code to GitHub

```bash
git init                      # if the folder is not a repository yet
git add .
git status                    # confirm that .env, *.db, logs, storage_data and QA files are NOT staged
git commit -m "Initial PHOTO OSINT ARENA implementation"
git branch -M main
git remote add origin https://github.com/<your-account>/photo-osint-arena.git
git push -u origin main
```

Important:
- `.gitignore` excludes `.env`, SQLite databases, `storage_data/`, logs, `screenshots/`, `qa/` and Python caches. Never commit real secrets.
- The repository can be **private**. Render and Netlify can both connect to a private GitHub repository with the account that owns it.

---

## 2. Supabase — database and private storage

Create a project at <https://supabase.com> with the **Free** plan. Save the database password in a password manager.

### 2.1 Copy the database connection string

1. Open the project → **Connect** (top bar) or **Project Settings → Database**.
2. Choose **Session pooler** (port `5432`) and copy the URI. It looks like:

   ```text
   postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres
   ```

   The session pooler uses IPv4 and works from Render's free instances. Copy the exact host from your dashboard; the region code varies.
3. Replace `<password>` with your database password. **Percent-encode special characters** (for example `@` → `%40`, `#` → `%23`, `/` → `%2F`). A quick encoder:

   ```bash
   python3 -c "import urllib.parse,getpass; print(urllib.parse.quote(getpass.getpass(), safe=''))"
   ```
4. Append `?sslmode=require` if it is not already in the URI. This is your `DATABASE_URL`.

> Use the session pooler or direct connection, not the transaction pooler on port 6543 for migrations and normal SQLAlchemy sessions. The app automatically converts `postgresql://` to `postgresql+psycopg://`.

### 2.2 Create the private storage bucket

Recommended: let the backend create it with the correct restrictions.

```bash
cd backend
DATABASE_URL='<your-supabase-url>?sslmode=require' \
SECRET_KEY='<any-long-random-string-for-this-command>' \
STORAGE_BACKEND=supabase \
SUPABASE_URL='https://<project-ref>.supabase.co' \
SUPABASE_SERVICE_ROLE_KEY='<service-role-or-secret-key>' \
SUPABASE_STORAGE_BUCKET='challenge-images' \
python -m app.cli ensure-bucket
```

Expected output: `{"backend": "supabase", "bucket": "challenge-images", "created": true}` (or `created: false` when it already exists).

Or create it by hand in **Storage → New bucket**:
- Name: `challenge-images`
- **Public bucket: OFF** (must stay private)
- File size limit: `8 MB` (or your `MAX_IMAGE_BYTES` value)
- Allowed MIME types: `image/jpeg`, `image/png`, `image/webp`

Do not add storage policies that allow anonymous or authenticated reads/writes. Only the backend, using the server-side secret key, uploads images and generates signed URLs.

### 2.3 Copy the server-side key

Open **Project Settings → API** (or **API Keys**). Copy the server-side secret:
- `service_role` key (legacy JWT format), or the new **secret key** (`sb_secret_...`) if your project uses the new API key system.

This is your `SUPABASE_SERVICE_ROLE_KEY`. It bypasses Row Level Security — **backend only**. Never put it in Netlify, frontend code, screenshots or chat messages. Never use the `anon`/publishable key for storage writes.

Also copy the **Project URL** (`https://<project-ref>.supabase.co`) → `SUPABASE_URL`.

### 2.4 Apply the database migration

Run from your computer, in `backend/`, with the backend dependencies installed:

```bash
cd backend
export DATABASE_URL='postgresql://postgres.<project-ref>:<encoded-password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require'
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
alembic upgrade head
alembic current
```

`alembic current` must show `0001 (head)`. This creates the 12 tables, indexes and constraints. It does not create any round or elimination table. The Render build later runs `alembic upgrade head` again; it is safe and idempotent (no-op when already at head).

### 2.5 Optional hardening: Row Level Security

The API connects as the table owner via `DATABASE_URL`, not through Supabase's auto-generated REST API. If you want extra protection in case an anon key is ever leaked, enable RLS on each table in **Table Editor → RLS** with **no permissive policies** for `anon` and `authenticated`. The backend is unaffected. Never enable public bucket access.

---

## 3. Render — FastAPI backend (free)

### Option A — Blueprint (recommended)

The repository contains `render.yaml`.

1. Sign in at <https://render.com> → **New +** → **Blueprint**.
2. Connect GitHub and select the repository.
3. Render reads `render.yaml` and shows the service `photo-osint-arena-api` (Python, Free plan, region `singapore`; change the region in the file if you prefer another free region).
4. Fill the environment variables that are marked **sync: false**:

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | Supabase connection string from step 2.1 (with `?sslmode=require`) |
   | `SECRET_KEY` | Output of `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` (48+ random characters) |
   | `PUBLIC_BASE_URL` | `https://photo-osint-arena-api.onrender.com` (or your actual Render URL after creation) |
   | `CORS_ORIGINS` | `https://<your-netlify-site>.netlify.app` — exact origin, no trailing slash. You can set `https://placeholder.netlify.app` now and correct it in step 5. |
   | `TRUSTED_HOSTS` | `photo-osint-arena-api.onrender.com` (your Render hostname, or `*` if unsure; set the exact host before the event) |
   | `SUPABASE_URL` | `https://<project-ref>.supabase.co` |
   | `SUPABASE_SERVICE_ROLE_KEY` | Supabase `service_role` / secret key |

5. Click **Apply**. Render creates the service, runs:

   ```bash
   pip install -r requirements.txt && alembic upgrade head
   ```

   and starts:

   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers
   ```

6. Wait for the deploy log to show **Live**. Render checks `GET /health`.

### Option B — Manual web service

If you prefer not to use the Blueprint:

- **New + → Web Service** → connect the repository.
- Root directory: `backend`
- Runtime: Python 3.11 (set `PYTHON_VERSION=3.11.9`)
- Build command: `pip install -r requirements.txt && alembic upgrade head`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers`
- Health check path: `/health`
- Plan: **Free**
- Add the environment variables from the table above plus the defaults from `render.yaml` (`ENVIRONMENT=production`, `STORAGE_BACKEND=supabase`, `SUPABASE_STORAGE_BUCKET=challenge-images`, `SIGNED_URL_TTL_SECONDS=900`, `ACCESS_TOKEN_EXPIRE_MINUTES=480`, `LOGIN_MAX_ATTEMPTS=5`, `LOGIN_WINDOW_SECONDS=300`, `MAX_IMAGE_BYTES=8388608`, `MAX_REQUEST_BYTES=12582912`).

### Verify the backend

```bash
curl -s https://<your-service>.onrender.com/health
# {"status":"ok","database":"ok",...}
```

If the first request is slow, Render was waking from idle (see limitations). If `/health` returns 503, the database connection failed; check `DATABASE_URL`, the password encoding and `sslmode=require` in the Render logs.

### Production config guard

With `ENVIRONMENT=production`, the backend refuses to start when:
- `SECRET_KEY` is missing, shorter than 32 characters, or a known default/weak value;
- `DATABASE_URL` points to SQLite;
- CORS contains `*`.

This is intentional. Generate a fresh secret; do not reuse the development value.

### Optional environment variables (backend)

All variables are documented in [`.env.example`](../.env.example). The most important ones:

| Variable | Production value | Notes |
|---|---|---|
| `ENVIRONMENT` | `production` | Enables strict validation |
| `DATABASE_URL` | Supabase PostgreSQL URI | Must include `sslmode=require` |
| `SECRET_KEY` | 48+ random chars | Rotating it signs out every session |
| `PUBLIC_BASE_URL` | `https://<service>.onrender.com` | Public backend URL |
| `CORS_ORIGINS` | `https://<site>.netlify.app` | Comma-separated exact origins; no `*` |
| `TRUSTED_HOSTS` | `<service>.onrender.com` | Comma-separated hostnames; `*` disables the check |
| `STORAGE_BACKEND` | `supabase` | Forces Supabase Storage; fails loudly if keys are missing |
| `SUPABASE_URL` | `https://<project-ref>.supabase.co` | Project URL |
| `SUPABASE_SERVICE_ROLE_KEY` | secret key | Backend only |
| `SUPABASE_STORAGE_BUCKET` | `challenge-images` | Private bucket |
| `SIGNED_URL_TTL_SECONDS` | `900` | Image URL lifetime; pages refresh URLs when reopened |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `480` | 8 hours — longer than the event |
| `LOGIN_MAX_ATTEMPTS` / `LOGIN_WINDOW_SECONDS` | `5` / `300` | Login rate limit |
| `MAX_IMAGE_BYTES` / `MAX_REQUEST_BYTES` | `8388608` / `12582912` | 8 MB image, 12 MB request |
| `DATABASE_ECHO` | `false` | Keep off in production (SQL logs are noisy) |
| `BOOTSTRAP_ADMIN_*` | temporary only | See "Create the first administrator" below; remove after use |

---

## 4. Netlify — static frontend (free)

1. Sign in at <https://app.netlify.com> → **Add new site → Import an existing project** → GitHub → select the repository.
2. Netlify reads `netlify.toml`:
   - Build command: `bash scripts/build-frontend.sh`
   - Publish directory: `frontend`
3. Before the first deploy, open **Site configuration → Environment variables** and add:

   | Key | Value |
   |---|---|
   | `API_BASE_URL` | `https://<your-service>.onrender.com/api/v1` |

   Use your real Render URL. The build script fails with a clear error if `API_BASE_URL` is missing on Netlify. It validates the URL and writes `frontend/config/runtime.js`:

   ```js
   window.POA_RUNTIME = { API_BASE_URL: "https://<your-service>.onrender.com/api/v1" };
   ```

4. Click **Deploy site**. When it finishes, copy the site URL, for example `https://photo-osint-arena-xyz123.netlify.app`.
5. Open the site URL. You should see the login page. (Site name can be changed in **Site configuration → Site details → Change site name**; the free `*.netlify.app` domain is enough.)

`frontend/_headers` adds security headers on Netlify: a Content-Security-Policy that allows scripts only from the site itself and `https://unpkg.com` (Lucide icons), styles/fonts from Google Fonts, image sources `https:`/`http:`/`data:`/`blob:`, and API connections over `https:`/`http:`; plus `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, a strict referrer policy and a restrictive permissions policy. If you add another CDN or analytics later, update the CSP in `_headers` at the same time.

### Connect Netlify and Render (CORS)

1. In Render → your service → **Environment**, set:
   - `CORS_ORIGINS=https://<your-site>.netlify.app` (exact Netlify URL, no trailing slash; add more comma-separated origins only if truly needed)
   - `PUBLIC_BASE_URL=https://<your-service>.onrender.com`
   - `TRUSTED_HOSTS=<your-service>.onrender.com`
2. Save changes. Render redeploys the service automatically.
3. After the redeploy, open the Netlify site and try a login. A CORS error in the browser console means `CORS_ORIGINS` does not match the browser origin exactly (check `https://`, no trailing slash, no `www` difference).

> Netlify **deploy previews** use different `*.netlify.app` hostnames and will not be in `CORS_ORIGINS`. Use the main production URL for the event; do not add broad wildcards such as `https://*.netlify.app` because that trusts unrelated sites.

---

## 5. Create the first administrator

Choose one method.

### Method A — Bootstrap environment variables (simplest on Render)

In Render → **Environment**, add (temporary):

| Key | Value |
|---|---|
| `BOOTSTRAP_ADMIN_EMAIL` | `admin@yourcollege.edu` |
| `BOOTSTRAP_ADMIN_USERNAME` | `organizer` |
| `BOOTSTRAP_ADMIN_PASSWORD` | A strong 12+ character password (follows the password policy) |
| `BOOTSTRAP_ADMIN_NAME` | `Lead Organizer` |

Save and redeploy. On startup, if no administrator exists, the backend creates this account. The password must meet the policy (10–128 characters, at least three of lowercase/uppercase/digits/special `!@#$%^&*()-_=+`, and must not contain the name/username/email). If the password is weak, startup fails with a clear error in the Render log — fix the variable and redeploy.

After you confirm you can sign in:
1. Change the password (use **Change password** in the account menu, or open `/change-password.html` while signed in).
2. **Delete the four `BOOTSTRAP_ADMIN_*` variables from Render** and redeploy. They are ignored once an admin exists, but they should not stay in the environment.

### Method B — CLI against Supabase (from your computer)

```bash
cd backend
DATABASE_URL='postgresql://...pooler.supabase.com:5432/postgres?sslmode=require' \
SECRET_KEY='<temporary random string>' \
python -m app.cli create-admin \
  --email admin@yourcollege.edu \
  --username organizer \
  --name "Lead Organizer"
# Enter the password when prompted (input is hidden).
```

The admin can then sign in at the Netlify site using the email or username.

---

## 6. Post-deploy setup (organizer)

1. Sign in as admin → **Competition Settings** → set name, description, date, duration (e.g. 120–180 minutes), maximum participants, instructions and rules. Save. The event stays in `DRAFT` until you are ready.
2. **Participants** → add each participant (full name, email, username, college, department, year). Copy the shown temporary password and send it privately. Participant IDs are assigned in order: `POA-2026-001`, `POA-2026-002`, …
3. **Judges** → add judge accounts. Share temporary passwords privately.
4. **Challenge Management** → create challenges: upload the image (JPEG/PNG/WebP, ≤ 8 MB), add description, difficulty, category, questions with official answers, answer key, hints and rubric. Keep `sanitize_image` off if the original metadata should stay available to participants. Verify the rubric totals the maximum marks. Save as draft, preview the image, then **Publish**.
5. Ask each participant and judge to sign in once in advance and replace the temporary password. They cannot use other pages until they change it.
6. Run a dry test with one dummy participant account and one dummy challenge, then remove/disable what you do not need (or unpublish the dummy challenge). A quick test flow is in [TESTING.md](TESTING.md#manual-end-to-end-smoke-test).
7. Keep **Release personal results** off until you are ready to publish results.
8. When everyone is ready: **Competition Settings → Start competition**. The countdown begins from server time.

---

## 7. Free-tier limitations and facts to plan for

Check the provider pages before the event; free plans and quotas change.

### Render (free web service)
- The service **spins down after about 15 minutes of inactivity**. The next request takes roughly **30–60 seconds** (cold start) and can seem to hang. Open the site and sign in **15–20 minutes before the event** to wake it, and keep it warm with a request every few minutes (for example an organizer tab open on the dashboard, or a cron/uptime pinger hitting `/health` every 5–10 minutes).
- Free instances have limited CPU/RAM (about 0.1 CPU / 512 MB). Argon2id login hashing takes a short moment; that is expected. Start the event early enough to absorb cold starts.
- The disk is ephemeral. Local storage (`STORAGE_BACKEND=local`) is only for development; production must use Supabase Storage.
- The login rate limiter is in memory and per process. A restart clears it, and it is not shared between multiple instances. The free plan runs one instance.
- One free service per account constraints apply; check your account's free instance hours.
- Render's free `*.onrender.com` domain is shared infrastructure; URLs can change if the service is renamed. Update Netlify's `API_BASE_URL` and `CORS_ORIGINS` if the hostname changes.

### Supabase (free)
- Free projects have a storage/database quota (commonly 500 MB database, 1 GB file storage, limited egress; check the current plan page). Challenge images are typically a few MB in total, so 8 MB per image is generous for this event.
- **Free projects pause after about 7 days without activity.** Open the Supabase dashboard and make a request (for example `/health`) a few days before the event and again on event day. A paused project makes the backend `/health` return 503 until resumed from the dashboard.
- No point-in-time recovery on the free plan. Take a `pg_dump` backup before the event (see [DATABASE.md](DATABASE.md#7-backups-and-data-retention)).
- Supabase may show a banner about free-plan network restrictions; keep using the session pooler/direct SSL connection from Render. If connections fail, verify the pooler host and region.

### Netlify (free)
- Static hosting with a generous monthly bandwidth/build allowance for a site this size. Challenge images come from Supabase signed URLs, not Netlify, so Netlify bandwidth stays small.
- Deploy previews are not covered by CORS. Use the production site URL.

### Browser and network notes
- Every participant needs a laptop and a stable internet connection. The platform does not fetch OSINT tools for them; they use public sources in other tabs.
- Signed image URLs expire after `SIGNED_URL_TTL_SECONDS` (900 s by default). Reopening a challenge page issues fresh URLs; a long-open full-screen view can show an expired image — reload the page.
- The API allows a 12 MB JSON request and 8 MB images. Evidence URLs are capped at 20 items per attempt and 2048 characters each.

---

## 8. Event-day operation

### Before participants arrive

- [ ] Wake Render (open the site) 15–20 minutes early; confirm `/health` is `ok`.
- [ ] Confirm the Supabase project is active (not paused).
- [ ] Sign in as admin; confirm dashboard statistics and that all accounts exist.
- [ ] Confirm each challenge is published and its image preview loads; check every rubric totals the maximum marks.
- [ ] Confirm `results_visible` is **off**.
- [ ] Confirm `CORS_ORIGINS`, `TRUSTED_HOSTS`, `PUBLIC_BASE_URL` and `API_BASE_URL` still match the current hostnames.
- [ ] Create a fresh `pg_dump` backup (if available) and test one CSV export.
- [ ] Have a backup judge account and a plan for temporary password resets.
- [ ] Share the rules, duration and start time with participants and judges.

### Start and run

- [ ] Press **Start competition** at the announced time. Confirm the status is `LIVE` and the countdown decreases.
- [ ] (Optional) **Pause** if a short technical break is needed. Submissions are rejected while paused and the countdown freezes. Press **Resume** to continue from the frozen time. Verify the timer and status after resume.
- [ ] Participants submit attempts. Judges evaluate from **Assigned Submissions**. Watch for suspicious flags.
- [ ] Admin reviews **Submissions** and **Evaluation Management**. Finalize the chosen evaluation for each valid attempt.
- [ ] Additional challenges can be created and published during the live event (no rounds). Unpublishing a challenge removes its scores until it is published again.

### End and publish

- [ ] The event closes automatically when the countdown reaches zero, or press **End competition** when the time is up. New submissions are rejected after this.
- [ ] Finish evaluations and finalize all wanted submissions. Check **Private Leaderboard** and **Reports**.
- [ ] Export CSV files: leaderboard, submissions, scores. Save them in a safe place.
- [ ] Enable **Release personal results** in **Platform settings** when organizers approve. Participants then see only their own results. The leaderboard stays private.
- [ ] Keep the audit log and exports for records.

---

## 9. Docker (optional, self-hosting)

`backend/Dockerfile` builds a non-root Python 3.11 image that runs `alembic upgrade head` and starts Uvicorn on port 8000.

```bash
docker build -t photo-osint-arena-api ./backend
docker run --rm -p 8000:8000 --env-file .env.docker photo-osint-arena-api
```

For a container intended for more than local testing, set `ENVIRONMENT=production`, a PostgreSQL `DATABASE_URL`, Supabase Storage variables and `STORAGE_BACKEND=supabase`. Local disk storage inside a container is not durable unless you mount a volume.

---

## 10. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Browser console: CORS policy / "No 'Access-Control-Allow-Origin'" | `CORS_ORIGINS` does not match the site origin | Set `CORS_ORIGINS` to the exact `https://<site>.netlify.app` and redeploy Render |
| Login returns generic "Request failed" or network error | Render is cold-starting, or API URL is wrong | Wait 30–60 s and retry; check `API_BASE_URL` in Netlify env and the generated `runtime.js` |
| `/health` returns 503 | Supabase paused, bad `DATABASE_URL`, wrong password encoding or missing SSL | Resume the Supabase project; re-encode the password; include `?sslmode=require`; read Render logs |
| Render deploy/build fails: `alembic upgrade head` cannot connect | Pooler host/region wrong, or using transaction pooler | Copy the Session pooler string again; check the username `postgres.<project-ref>` |
| Backend refuses to start in production | Weak/default `SECRET_KEY`, SQLite URL or wildcard CORS | Set a 48+ random `SECRET_KEY`, PostgreSQL URL, explicit origins |
| Admin pages load but image previews are blank | Bucket missing/private-key issue, or signed URL expired | Run `ensure-bucket`; check `SUPABASE_SERVICE_ROLE_KEY`; reload the page for a fresh URL |
| Upload error "Storage backend is not configured" | `STORAGE_BACKEND=supabase` but keys are missing | Set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` in Render and redeploy |
| 413 or "Image is too large" | File over 8 MB or request over 12 MB | Compress the challenge image; limits come from `MAX_IMAGE_BYTES` / `MAX_REQUEST_BYTES` |
| 403 `PASSWORD_CHANGE_REQUIRED` after login | Temporary password not changed yet | The UI redirects to `change-password.html`; complete the change |
| 429 on login | Login rate limit reached for that IP + identifier | Wait `LOGIN_WINDOW_SECONDS` (default 5 minutes) or ask the admin to reset the password (a reset does not clear the IP counter by itself) |
| Netlify build fails: "Set API_BASE_URL in Netlify" | Environment variable missing | Add `API_BASE_URL` in Netlify and redeploy |
| CSP errors in the browser console | A new external resource is not allowed in `frontend/_headers` | Add the exact source to the right CSP directive and redeploy Netlify |
| HTML page loads but page content stays on "Loading…" | API unreachable or returned 401; session token expired | Sign in again; check `/health` and API logs; token lifetime is 480 minutes |

For deeper diagnosis, open Render → **Logs** and the browser developer console (Network tab). Never paste secrets or tokens into issues or chat.
