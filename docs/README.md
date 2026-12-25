# PHOTO OSINT ARENA — Documentation Index

**Investigate. Discover. Verify.**

This folder contains the operating and engineering documentation. Start with the root [README.md](../README.md) for the project overview and local installation, then use the guides below.

| Document | Use it for |
|---|---|
| [DATABASE.md](DATABASE.md) | Tables, relationships, constraints, migrations, UTC timestamps, backups |
| [API.md](API.md) | Every REST endpoint, permissions, validation, examples, CSV exports |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Supabase, Render, Netlify setup from zero, environment variables, free-tier limits, pre-event checklist |
| [TESTING.md](TESTING.md) | Automated test suite, requirement coverage, manual end-to-end smoke checklist |
| [../README.md](../README.md) | Overview, features, stack, project structure, local setup |

## The fastest local start

```bash
# Terminal 1 — backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example .env        # For local SQLite: DATABASE_URL=sqlite:///./photo_osint_arena.db, STORAGE_BACKEND=local
alembic upgrade head
python -m app.cli create-admin --email admin@example.com --username organizer --name "Lead Organizer"
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Terminal 2 — frontend (repository root)
python3 scripts/dev_server.py --port 3000 --backend http://127.0.0.1:8000
# Open http://localhost:3000
```

## Production start (summary)

1. Create a Supabase project, private storage bucket `challenge-images`, and copy the PostgreSQL connection string and `service_role` key.
2. Deploy the backend to Render with `ENVIRONMENT=production`, `DATABASE_URL` (Supabase), `SECRET_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `STORAGE_BACKEND=supabase`, `PUBLIC_BASE_URL`, `CORS_ORIGINS`, `TRUSTED_HOSTS`. The supplied `render.yaml` blueprint builds the service and runs the Alembic migration.
3. Deploy the frontend to Netlify with `API_BASE_URL=https://<your-render-service>.onrender.com/api/v1`. The build command `bash scripts/build-frontend.sh` writes `frontend/config/runtime.js`.
4. Verify `https://<your-render-service>.onrender.com/health`, sign in as admin, create accounts and challenges, and follow the pre-event checklist in [DEPLOYMENT.md](DEPLOYMENT.md#pre-event-checklist).

## Key rules to remember

- There are **no rounds** and **no elimination**. One continuous session runs from start to end.
- Participants never see official answers, other participants' data, or the global leaderboard. They see only their own released results, and only when the organizer enables result release.
- Multiple attempts are kept separately and are immutable. Only the highest valid finalized evaluation per challenge counts.
- Judges save independent evaluations. Only an administrator's explicit **Finalize** action makes an evaluation count.
- The backend never fetches participant evidence URLs.
- Never put secrets in Git or in frontend code. Use environment variables in Render (backend) and Netlify (`API_BASE_URL` only).

## Pre-event checklist (short form)

- [ ] Backend `/health` returns `status: ok`; frontend loads and signs in as admin.
- [ ] Admin password changed from any bootstrap/temporary value; unused bootstrap variables removed.
- [ ] Supabase project awake and not paused; bucket is private; migrations applied (`alembic current` shows `0001`).
- [ ] `CORS_ORIGINS` exactly matches the Netlify site URL; `TRUSTED_HOSTS` matches the Render hostname.
- [ ] Participant and judge accounts created; temporary passwords distributed securely.
- [ ] Challenges uploaded and checked; rubrics total the maximum marks; only intended challenges are published.
- [ ] Competition settings verified; timer/pause/resume tested with a dummy account; deadline behaviour understood.
- [ ] Result release is **off** until the organizer is ready.
- [ ] CSV export tested; audit log reachable; backup plan agreed.

Full checklist: [DEPLOYMENT.md → Pre-event checklist](DEPLOYMENT.md#pre-event-checklist).
