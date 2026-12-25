# Database Guide

PHOTO OSINT ARENA uses **Supabase PostgreSQL** in production. **SQLite** is supported only for local development and the automated tests. The schema is created and changed exclusively through **Alembic** migrations; the application does not call `create_all()` at startup.

The competition is a **single continuous session**. There are no round tables, no elimination tables and no round-wise unlocking columns.

## 1. Entity overview

```
users ──1:1── participants ──1:N── submissions ──1:N── answers ──N:1── questions ──N:1── challenges
  │                                  │  │  │                                              │
  │                                  │  │  └──1:N── evidence                                 │
  │                                  │  └─────1:N── evaluations ──N:1── judges ──1:1── users
  │                                  └──────────── final_evaluation_id ──0:1── evaluations
  │
  ├──1:1── judges
  └──1:N── audit_logs (actor_user_id, nullable)

participants ──1:N── challenge_scores ──N:1── challenges
participants ──1:N── submissions          (unique attempt number per participant + challenge)
competition_settings (singleton row, id = 1)
```

Default rubric (also stored per challenge and configurable per challenge):

| key | Label | Marks |
|---|---|---|
| `correct_identification` | Correct identification | 25 |
| `geographical_accuracy` | Geographical accuracy | 25 |
| `evidence_verification` | Evidence verification | 20 |
| `investigation_methodology` | Investigation methodology | 15 |
| `time_management` | Time management | 10 |
| `submission_quality` | Submission quality | 5 |

The keys `evidence_verification` and `geographical_accuracy` are also used for leaderboard tie-breaking. Keep these keys if you want those tie-breakers to work for a challenge.

## 2. Tables

All primary keys are UUID4 except `competition_settings.id` (integer singleton). All timestamps are stored in UTC (`UTCDateTime`, backed by `TIMESTAMP WITH TIME ZONE` on PostgreSQL).

### `users`
Login and identity record for all three roles.
- `id` UUID PK
- `email` unique, not null (lower-cased)
- `username` unique, not null (lower-cased)
- `full_name`
- `password_hash` — Argon2id hash, never plaintext
- `role` enum: `admin`, `participant`, `judge`
- `is_active` (disabled accounts cannot log in; setting false bumps `token_version`)
- `must_change_password` (temporary password must be changed at next login)
- `token_version` (bumped on logout, password change, password reset, disable; embedded in JWTs)
- `last_login_at`, `created_at`, `updated_at`

### `participants`
- `id` UUID PK; `user_id` FK → `users.id` (unique, cascade delete)
- `participant_code` unique — `POA-<year>-<sequence>` (e.g. `POA-2026-001`)
- `college`, `department`, `year_of_study`, `phone`
- `created_at`, `updated_at`
- Codes are generated while locking the singleton competition row, so concurrent creations cannot duplicate a code.

### `judges`
- `id` UUID PK; `user_id` FK → `users.id` (unique, cascade delete)
- `designation`, `organization`
- `created_at`, `updated_at`

### `competition_settings` (singleton, id = 1)
- `name`, `description`, `competition_date`
- `scheduled_start_at`, `scheduled_end_at` (planning fields)
- `duration_minutes`, `max_participants`
- `instructions`, `rules`
- `status` enum: `draft`, `ready`, `live`, `paused`, `completed`
- `started_at`, `ends_at`, `paused_at`, `completed_at`
- `remaining_seconds` frozen value snapshot helpers are derived in the service from `ends_at`, `paused_at` and `duration_minutes`
- `participant_id_year`, `results_visible`
- `updated_at`

Timer semantics (enforced by `app/services/competition_service.py`):
- **Start**: allowed from `draft` or `ready`; sets `started_at`, `ends_at = started_at + duration_minutes`, status `live`.
- **Pause**: allowed from `live`; stores `paused_at`, status `paused`. Remaining time stops decreasing and submissions are rejected.
- **Resume**: allowed from `paused`; shifts `ends_at` forward by the pause duration, clears `paused_at`, status `live`.
- **End**: allowed from `live` or `paused`; status `completed`, countdown stopped, submissions rejected.
- **Deadline**: any request while `live` first calls `sync_competition_state`; if server time ≥ `ends_at`, the event becomes `completed` and late submissions are rejected.
- Refreshing the browser never changes server state; clients recalculate the displayed countdown from the returned `remaining_seconds`.

### `challenges`
- `id` UUID PK
- `title`, `description`
- `difficulty` enum: `easy`, `medium`, `hard`, `expert`
- `category` enum: `landmark_identification`, `building_identification`, `geolocation`, `image_metadata`, `reverse_image_investigation`, `geographic_intelligence`, `multi_clue_investigation`
- `max_marks` (integer, must equal the sum of rubric marks)
- `status` enum: `draft`, `published`, `unpublished`, `archived`
- `image_path`, `image_filename`, `image_mime`, `image_size`, `image_sanitized` (private storage object path and metadata)
- `hints` JSON list of strings
- `official_answer_key` text — **never returned by participant endpoints**
- `evaluation_criteria` JSON list of `{key, label, max_marks, description}`
- `created_by` FK → `users.id`
- `created_at`, `updated_at`, `published_at`, `archived_at`

Lifecycle: create → draft; publish → published; unpublish → unpublished; archive (also `DELETE`) → archived. Archived challenges cannot be edited or republished. Scores for challenges that are not `published` are removed from leaderboards by the scoring engine until they are published again.

### `questions`
- `id` UUID PK; `challenge_id` FK → `challenges.id` (cascade delete)
- `prompt`, `question_type` enum: `text`, `textarea`, `url`, `number`
- `required` boolean
- `official_answer` nullable text — **never returned by participant endpoints**
- `order_index`, `created_at`, `updated_at`
- Edits to questions are stored in `submissions.answers` snapshots only as references; the answer text is stored on the answer row, so historical attempts remain readable.

### `submissions`
A single attempt. Rows are immutable from the participant's point of view: there is no participant update or delete endpoint.
- `id` UUID PK
- `participant_id` FK → `participants.id`; `challenge_id` FK → `challenges.id`
- `attempt_number` integer — unique constraint `(participant_id, challenge_id, attempt_number)`
- `latitude`, `longitude` numeric, both null or both set (validated)
- `methodology` text
- `status` enum: `submitted`, `under_review`, `evaluated`, `rejected`
- `submitted_at` (server time, indexed)
- `final_evaluation_id` nullable FK → `evaluations.id` (circular FK added for PostgreSQL; see migration note)
- `finalized_by` FK → `users.id` nullable, `finalized_at`
- `rejected_reason`
- `created_at`, `updated_at`
- Indexes on participant, challenge, status, submitted_at and `(challenge_id, status)`.

Attempt numbers are allocated while locking the participant row (`SELECT … FOR UPDATE` on PostgreSQL), so two parallel requests cannot share an attempt number.

### `answers`
- `id` UUID PK; `submission_id` FK → `submissions.id` (cascade delete); `question_id` FK → `questions.id`
- `answer_text`
- Unique constraint `(submission_id, question_id)` — each question is answered at most once per attempt.

### `evidence`
- `id` UUID PK; `submission_id` FK → `submissions.id` (cascade delete)
- `source_url` (validated `http://` or `https://` URL with a dotted host; max 2048 chars)
- `source_description`, `notes`
- `question_id` nullable FK → `questions.id`
- URLs are stored as text only. The backend never performs a request to them.

### `evaluations`
Independent marking record by one judge for one submission.
- `id` UUID PK; `submission_id` FK → `submissions.id` (cascade delete); `judge_id` FK → `judges.id`
- `criteria_scores` JSON map `{criterion_key: marks}`
- `total_score` numeric(10,2) — sum of criteria marks, validated against rubric maxima and challenge maximum
- `comments`
- `status` enum: `draft`, `completed`
- `is_suspicious`, `suspicious_reason` (reason required when flagged)
- `created_at`, `updated_at`
- Unique constraint `(submission_id, judge_id)` — a judge has at most one evaluation per submission and revises it in place; every revision is written to `audit_logs`.
- Multiple judges may each hold an evaluation for the same submission. None of them overwrite another.

### `challenge_scores`
The scoring engine's materialized best-attempt table, one row per participant + challenge.
- `id` UUID PK
- `participant_id` FK → `participants.id`; `challenge_id` FK → `challenges.id`
- `submission_id` FK → `submissions.id` (the counting attempt); `evaluation_id` FK → `evaluations.id`
- `score` numeric(10,2), `max_marks` integer, `percentage` numeric(6,2)
- `evidence_score`, `geo_accuracy_score` numeric(10,2) — copied from the counting evaluation's criteria scores for tie-breaking
- `submitted_at` — the counting attempt's submission time (used for the final tie-breaker)
- `evaluated_at`, `updated_at`
- Unique constraint `(participant_id, challenge_id)`
- Recalculated whenever an evaluation is finalized, unfinalized, rejected, reopened, revised while finalized, or when a challenge is published/unpublished/archived. All recalculation actions are audited. Only finalized evaluations of non-rejected submissions on published challenges are eligible.

### `audit_logs`
Append-only trail.
- `id` UUID PK
- `actor_user_id` nullable FK → `users.id`; `actor_role` nullable
- `action` (e.g. `LOGIN_SUCCESS`, `SUBMISSION_CREATED`, `EVALUATION_FINALIZED`, `SCORE_RECALCULATED`)
- `entity_type`, `entity_id` (string UUID or identifier)
- `details` JSON snapshot (old/new totals, reasons, flags, etc.)
- `ip_address`, `user_agent`
- `created_at` indexed
- `actor_name` in API responses is derived from the linked user.

## 3. Enums

| Enum | Values |
|---|---|
| Role | `admin`, `participant`, `judge` |
| CompetitionStatus | `draft`, `ready`, `live`, `paused`, `completed` |
| ChallengeStatus | `draft`, `published`, `unpublished`, `archived` |
| Difficulty | `easy`, `medium`, `hard`, `expert` |
| ChallengeCategory | `landmark_identification`, `building_identification`, `geolocation`, `image_metadata`, `reverse_image_investigation`, `geographic_intelligence`, `multi_clue_investigation` |
| QuestionType | `text`, `textarea`, `url`, `number` |
| SubmissionStatus | `submitted`, `under_review`, `evaluated`, `rejected` |
| EvaluationStatus | `draft`, `completed` |

## 4. Answer-key protection

- Official question answers (`questions.official_answer`) and the challenge answer key (`challenges.official_answer_key`) are only returned by admin endpoints and judge review endpoints.
- Participant schemas (`QuestionParticipantOut`, `ParticipantChallengeDetail`, `SubmissionParticipantOut`, `ParticipantResultsResponse`) contain no official-answer fields. Participant result details include only the final score, criteria scores and judge comments after the organizer releases results.
- Automated tests assert that participant challenge responses do not contain official answer text (`tests/test_challenges.py`).

## 5. Migrations (Alembic)

Migration file: `backend/alembic/versions/0001_initial_initial_schema.py`. The database URL comes from `DATABASE_URL` via `app.core.config`; `alembic.ini` does not store credentials.

### Apply migrations locally (SQLite)

```bash
cd backend
alembic upgrade head
alembic current        # should show 0001 (head)
```

### Apply migrations to Supabase PostgreSQL

Run from a machine with the backend dependencies installed:

```bash
cd backend
export DATABASE_URL='postgresql://postgres.<project-ref>:<url-encoded-password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require'
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
alembic upgrade head
alembic current
```

`postgres://` and `postgresql://` URLs are converted automatically to `postgresql+psycopg://` (psycopg 3). Use the Supabase **Session pooler** (port 5432) or direct connection. Percent-encode special characters in the database password. The supplied `render.yaml` runs `alembic upgrade head` as part of the Render build command.

Migration notes:
- The migration creates all 12 tables, indexes and constraints. It does not create any round or elimination table.
- `submissions.final_evaluation_id → evaluations.id` is circular (evaluations already reference submissions). On PostgreSQL the foreign key is added with `ALTER TABLE` after the `evaluations` table exists and wrapped in a named constraint so that downgrade drops it first. SQLite cannot alter constraints, so the FK is omitted there (the ORM relationship still works).
- Downgrade (`alembic downgrade base`) drops the tables in dependency order and destroys data. Use it only in development or before a fresh deployment.
- If you later change models, generate a revision with `alembic revision --autogenerate -m "describe change"` and review the generated file before applying it.
- Alembic's `env.py` reads the settings object, so the environment must contain `SECRET_KEY` as well as `DATABASE_URL` when running commands (the development default exists, but set a real value).

### Downgrade / re-apply test (development only)

```bash
alembic downgrade base
alembic upgrade head
```

## 6. Timestamps and timezone handling

- The application generates all timestamps with `utcnow()` (timezone-aware UTC).
- `UTCDateTime` (`app/database/base.py`) stores UTC and always returns timezone-aware UTC datetimes, including on SQLite. API responses therefore always include an explicit UTC offset (`Z` or `+00:00`) and browsers display them in the viewer's local timezone.
- Competition timing uses only server time. Never trust the client clock.

## 7. Backups and data retention

- **Before the event:** take a logical backup with `pg_dump` using the Supabase connection string (free plan limits apply), or use the Supabase dashboard export. Store it outside the repository.
- **After the event:** export leaderboard, submissions and scores CSV files from Admin → Private Leaderboard / Reports, and take another `pg_dump` if you need a full archive.
- **Storage:** challenge images live in the private bucket (default `challenge-images`). Database backups do not contain the image bytes; keep the bucket contents or a downloaded archive if you need a full restore.
- **Supabase free tier:** project backups/PITR depend on the current free-plan terms; do not assume point-in-time recovery. Check the Supabase dashboard limits before the competition.
- **Audit logs and submissions** are intentionally never deleted by normal application flows. Only the challenge image file is replaced when an admin uploads a new image; old image objects are removed by the storage service.
- **Local development:** `backend/*.db`, `storage_data/`, `.env`, logs and QA artefacts are ignored by Git. Do not commit participant data or production secrets.

## 8. Least-privilege and Supabase notes

- The frontend never receives database credentials or the Supabase service-role key.
- All database and storage access goes through the FastAPI backend using the server-side `DATABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`.
- Do not expose the Supabase `anon` key or enable public bucket access. The bucket must stay **private**.
- Optionally enable Row Level Security on the `public` tables with no permissive policies for `anon`/`authenticated` roles. The backend connects as the table owner (`postgres`) and is unaffected, while PostgREST access with a leaked anon key is denied by default.
- Restrict who can see the Render and Supabase dashboards; rotate `SECRET_KEY` and the Supabase service-role key if either is ever exposed. Rotating `SECRET_KEY` signs out every session.
