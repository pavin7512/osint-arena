# PHOTO OSINT ARENA

**Investigate. Discover. Verify.**

A full-stack, production-oriented platform for running an inter-college **Photo-Based Open-Source Intelligence (OSINT)** competition. Participants receive photographs, investigate them with public sources, submit findings with evidence, judges mark attempts against a configurable rubric, and the organizer finalizes scores on a private leaderboard.

Built only with free and open-source technologies: **FastAPI + PostgreSQL (Supabase) + private Supabase Storage + Vanilla HTML/CSS/JavaScript**. No React, Vue, Angular, Next.js, paid APIs or paid UI kits.

---

## Highlights

- **One continuous competition session** — `DRAFT → READY → LIVE → PAUSED → COMPLETED`. No rounds, no elimination, no round-wise unlocking.
- **Server-authoritative countdown** — the timer is computed from backend time, keeps running across refreshes/restarts, freezes while paused and resumes from the remaining duration. Late submissions are rejected.
- **Three roles, strict separation** — `ADMIN`, `PARTICIPANT`, `JUDGE`. Accounts are created only by administrators. There is no public sign-up and no participant-visible leaderboard.
- **Challenge management** — image upload to private storage, difficulty, category, maximum marks, hints, multiple investigation questions (with official answers), official answer key and a per-challenge rubric.
- **Multiple attempts** — every attempt is stored separately and never overwritten. Only the **highest valid finalized** attempt per challenge counts toward the total.
- **Evidence-first submissions** — answers, optional latitude/longitude, multiple evidence URLs with descriptions/notes, and a written methodology. The backend **never fetches** participant URLs (SSRF prevention).
- **Judging and explicit finalization** — judges save drafts or completed evaluations independently; administrators compare and finalize one evaluation per submission. Revisions and score changes are written to the audit log.
- **Automatic scoring engine** — best valid attempt per challenge, total score, maximum available marks, percentage, and tie-breakers: total score → evidence score → geographical accuracy score → earlier valid submission.
- **Private leaderboard** — organizer-only, sortable, filterable, with CSV export. Participants can see only their own results after the organizer releases them.
- **Audit logs, reports and platform settings** — every important action is recorded with actor, entity and IP address.
- **Premium dark cybersecurity UI** — responsive, accessible forms, confirmation dialogs, empty/loading/error states, image viewer with zoom, pan, full screen and keyboard controls.

## Tech stack

| Layer | Technology | Free tier |
|---|---|---|
| Frontend | HTML5, CSS3, Vanilla ES6+ JavaScript, Fetch API, Lucide icons (CDN) | Netlify free |
| Backend | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, Alembic, psycopg 3, Argon2id (`argon2-cffi`), PyJWT, Pillow | Render free |
| Database | PostgreSQL via Supabase (SQLite only for automated tests) | Supabase free |
| Image storage | Private Supabase Storage bucket, signed URLs (local disk + HMAC URLs for development) | Supabase free |
| Version control | Git / GitHub | GitHub free |

Chart.js is not required; reports use lightweight CSS bars.

## Architecture

```
Browser (Netlify: static HTML/CSS/JS)
        │  HTTPS + Bearer JWT (sessionStorage)
        ▼
FastAPI API (Render free web service, /api/v1)
        ├── PostgreSQL (Supabase) ── users, participants, judges, competition, challenges,
        │                             questions, submissions, answers, evidence, evaluations,
        │                             challenge_scores, audit_logs
        └── Private Storage (Supabase bucket "challenge-images")
                └── short-lived signed URLs returned by the backend only
```

- Database and storage are reached **only** from the backend. The Supabase service-role key never reaches the browser.
- Locally, `scripts/dev_server.py` serves `frontend/` and reverse-proxies `/api/*` to FastAPI, so the browser uses one origin (`/api/v1`) and no CORS setup is needed.
- In production the static frontend calls the Render URL directly; `scripts/build-frontend.sh` writes that URL into `frontend/config/runtime.js` from the Netlify `API_BASE_URL` variable.

## Project structure

```
photo-osint-arena/
├── frontend/
│   ├── index.html                     # session redirect (role-aware)
│   ├── login.html, change-password.html
│   ├── _headers                       # Netlify CSP + security headers
│   ├── admin/                         # dashboard, competition, participants, judges, challenges,
│   │                                  # submissions, evaluations, leaderboard, reports, audit, settings
│   ├── participant/                   # dashboard, challenges, challenge-view, submissions, results, profile
│   ├── judge/                         # dashboard, submissions, evaluation, history
│   ├── assets/css/styles.css
│   ├── assets/js/                     # ui.js, api.js, shell.js, auth.js, redirect.js, admin.js, participant.js, judge.js
│   ├── assets/images/                 # logo.svg, favicon.svg
│   └── config/                        # runtime.js (API base URL), api.js
├── backend/
│   ├── app/
│   │   ├── main.py                    # FastAPI app, CORS, security middleware, /health
│   │   ├── cli.py                     # create-admin, ensure-bucket
│   │   ├── core/                      # config.py, security.py, dependencies.py, middleware.py, rate_limit.py
│   │   ├── api/                       # auth, admin, competition, challenges, participants, submissions, evaluations
│   │   ├── models/                    # SQLAlchemy ORM (no round or elimination tables)
│   │   ├── schemas/                   # Pydantic request/response models
│   │   ├── services/                  # auth, competition, storage, scoring, audit, presenter
│   │   ├── repositories/              # query helpers
│   │   └── database/                  # engine/session, Base, UTCDateTime
│   ├── alembic/                       # env.py + versions/0001_initial_initial_schema.py
│   ├── tests/                         # pytest suite (26 tests)
│   ├── requirements.txt, requirements-dev.txt
│   ├── alembic.ini
│   └── Dockerfile                     # optional container image
├── scripts/
│   ├── dev_server.py                  # local static server + /api reverse proxy (stdlib only)
│   └── build-frontend.sh              # writes frontend/config/runtime.js from API_BASE_URL
├── docs/                              # README, DATABASE, API, DEPLOYMENT, TESTING
├── netlify.toml
├── render.yaml
├── .env.example
└── .gitignore
```

## Local installation and startup

### Requirements

- Python **3.11+** (3.12 also works)
- Git
- Optional: Node.js 18+ (only for `node --check` syntax checks; the frontend has no build step)
- No database server is needed locally: SQLite is used for development; automated tests use SQLite too.

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt  # runtime dependencies + pytest
cp ../.env.example .env
```

Edit `backend/.env` for local development:

```dotenv
ENVIRONMENT=development
DATABASE_URL=sqlite:///./photo_osint_arena.db
STORAGE_BACKEND=local
SECRET_KEY=replace-with-any-long-random-local-value
PUBLIC_BASE_URL=http://localhost:8000
```

Create the schema and the first administrator. The password must be 10–128 characters, include at least three of: lowercase letters, uppercase letters, numbers, special characters (`!@#$%^&*()-_=+`), and must not contain your name, username or email:

```bash
alembic upgrade head
python -m app.cli create-admin --email admin@example.com --username organizer --name "Lead Organizer"
# You will be prompted for the password without echo.
```

Start the API:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Verify: <http://localhost:8000/health> returns `{"status":"ok", ...}`. Interactive API documentation is at <http://localhost:8000/docs>.

### 2. Frontend

From the repository root in a second terminal (uses only the Python standard library):

```bash
python3 scripts/dev_server.py --port 3000 --backend http://127.0.0.1:8000
```

Open <http://localhost:3000>. The dev server serves `frontend/` and proxies `/api/*` to FastAPI, so CORS is not involved. On first login as an administrator, create participant and judge accounts, create and publish a challenge, then start the competition.

> **Separate static hosting locally:** if you prefer `python -m http.server 3000 --directory frontend`, generate an absolute API URL with `API_BASE_URL=http://localhost:8000/api/v1 bash scripts/build-frontend.sh` and add your frontend origin to `CORS_ORIGINS` in `backend/.env`. To restore the proxy default, set `frontend/config/runtime.js` back to `/api/v1` (Netlify always regenerates this file during its build).

### 3. Run the backend tests

```bash
cd backend
../.venv/bin/pytest -x -q      # or: pytest -x -q inside an activated venv
```

Latest verified result on this codebase: **26 passed**. See [docs/TESTING.md](docs/TESTING.md).

## How the competition works

1. **Admin** signs in, opens **Competition Settings**, sets name, description, duration, participant limit, instructions and rules. The event starts in `DRAFT`.
2. **Admin** creates participant accounts (auto IDs `POA-2026-001`, `POA-2026-002`, …; year configurable in Settings) and judge accounts. Temporary passwords are shown once; the account holder must change it at first login.
3. **Admin** creates challenges with private images, questions, official answers, answer key and rubric (default 25+25+20+15+10+5 = 100, editable per challenge; the rubric must add up to the challenge maximum). Challenges are saved as drafts and then published.
4. **Admin** marks the event ready and presses **Start**. The server starts a single countdown. Pause freezes the remaining time; resume continues from the frozen value; end closes submissions. Reaching the deadline closes the event automatically.
5. **Participants** open any published challenge, zoom/pan the photograph, answer the questions, optionally give coordinates, add one or more evidence URLs with descriptions and notes, and explain their methodology. They may submit multiple attempts while the event is open; earlier attempts are never modified.
6. **Judges** review attempts from the queue, see the challenge image, official key and official answers, open evidence links in their browser, award partial marks per rubric criterion, add comments, optionally flag suspicious submissions, and save a draft or mark the evaluation complete.
7. **Admin** opens **Evaluation Management**, reviews independent evaluations, and explicitly **finalizes** one completed evaluation per submission (or unfinalizes, rejects or reopens). The scoring engine keeps the highest valid finalized attempt per challenge and recalculates the leaderboard.
8. At the end, **Admin** optionally enables **Release personal results** in Settings. Each participant then sees only their own total and counting attempts on **My Results**. The global leaderboard always stays private to organizers.
9. **Admin** exports CSV files from the leaderboard and reports, and reviews the audit trail.

### Scoring policy

- Each challenge has a rubric. A judge's evaluation stores marks per criterion and their total; totals cannot exceed the challenge maximum.
- Multiple judges' evaluations are stored independently and never overwrite each other. Only an evaluation explicitly finalized by an administrator counts.
- For each participant and challenge, `challenge_scores` stores the single best valid finalized attempt. Attempts are never summed.
- Total score = sum of counting challenge scores. Maximum available marks = sum of max marks of currently published challenges. Percentage = total ÷ maximum × 100. Scores for unpublished or archived challenges are removed until republished.
- Leaderboard ranking: **total score ↓ → evidence verification score ↓ → geographical accuracy score ↓ → earlier valid submission ↑**.

## Security summary

- Argon2id password hashing; password policy enforced on all account creation, resets and changes.
- JWT bearer tokens signed with `SECRET_KEY`, stored in `sessionStorage` (not cookies, so cross-site request forgery does not apply). Logout, password change, account disable and admin password reset bump `token_version`, invalidating old tokens immediately.
- Role checks are enforced in backend dependencies on every protected endpoint; frontend route guards are extra convenience only.
- Login rate limiting per IP + identifier (in-memory, per backend process).
- Security headers and request size limits via middleware; strict CORS allow-list; optional trusted-host filtering in production.
- Uploads: JPEG/PNG/WebP magic-byte validation, 8 MB image limit, 12 MB request limit, randomized storage paths, private bucket, short-lived signed URLs. Original bytes are preserved unless the admin explicitly requests a sanitised copy (metadata stripped).
- Participant responses never include `official_answer`, `official_answer_key`, rubric text or other participants' data. The private leaderboard endpoints require the admin role.
- Evidence URLs are validated for `http(s)` + public-looking host only; the server never fetches them.
- Important actions are recorded in `audit_logs`.
- Production config validator refuses SQLite and weak `SECRET_KEY` when `ENVIRONMENT=production`.

## Documentation

| Document | Contents |
|---|---|
| [docs/README.md](docs/README.md) | Documentation index and quick-start checklist |
| [docs/DATABASE.md](docs/DATABASE.md) | Schema, relationships, constraints, migrations, backups |
| [docs/API.md](docs/API.md) | All endpoints, request/response examples, errors, permissions |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Supabase, Render, Netlify setup, environment variables, free-tier limits, pre-event checklist |
| [docs/TESTING.md](docs/TESTING.md) | Test suite, coverage map, manual smoke checklist |

## Deployment (summary)

The application is designed for zero-cost hosting: **Netlify** (frontend) + **Render free web service** (backend) + **Supabase free tier** (PostgreSQL + private Storage) + **GitHub**. Step-by-step instructions, environment values, and a pre-event checklist are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## License and credits

Free and open-source stack only. Lucide icons and Google Fonts (Inter, JetBrains Mono, Space Grotesk) are loaded from free public CDNs. No paid services, paid APIs or subscription features are used.
