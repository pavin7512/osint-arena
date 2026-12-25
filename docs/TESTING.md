# Testing Guide

Two layers protect PHOTO OSINT ARENA:

1. **Automated backend tests (pytest)** — 26 tests that run against a temporary SQLite database and local image storage. They exercise the real FastAPI application, models, services, permissions and scoring.
2. **Manual browser smoke test** — a short end-to-end check of the three dashboards in a real browser before an event.

The frontend is vanilla JavaScript with no build step. Syntax is checked with `node --check`; there is no committed browser-automation suite.

---

## 1. Run the automated tests

### Requirements

- Python 3.11+
- The backend virtual environment with `requirements-dev.txt` installed (it includes pytest and the runtime dependencies, including `httpx` for `TestClient`).

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

### Run

```bash
cd backend
pytest -x -q
```

or without activating the environment:

```bash
cd backend && ../.venv/bin/pytest -x -q
```

Last verified result on this codebase: **26 passed**.

Useful variants:

```bash
pytest -q                     # summary
pytest -x -q tests/test_competition.py   # one file
pytest -vv                    # test names
```

### How the tests are isolated

- `tests/conftest.py` sets the environment before importing the app: `ENVIRONMENT=test`, a temporary SQLite file at `tests/test_poa.db`, `STORAGE_BACKEND=local`, a temporary `LOCAL_STORAGE_DIR` at `tests/_test_storage`, and a test `SECRET_KEY`. The login rate limiter is cleared and both temporary files are recreated before each test.
- The schema is created from the SQLAlchemy models in the test fixture; migrations themselves are not executed by pytest. Apply and inspect migrations separately with `alembic upgrade head` in development and on Supabase.
- Tests create the admin through the service layer, then create participants, judges and challenges through the real API endpoints.
- No test touches a production database, Render, Supabase or the network. Evidence URLs in tests are never fetched by the backend.

---

## 2. What the automated tests cover

### Authentication — `tests/test_auth.py` (7 tests)

| Test | What it proves |
|---|---|
| `test_admin_login_and_me` | Valid login returns a token; `/auth/me` returns the admin profile |
| `test_login_rate_limiting` | Repeated invalid logins return `429` after the configured limit |
| `test_disabled_account_cannot_login_and_existing_token_is_ended` | Disabling a participant blocks new logins (`403`) and invalidates the existing token immediately (`401`); re-enabling restores login |
| `test_first_login_password_change_and_role_isolation` | Temporary passwords force a password change (`403 PASSWORD_CHANGE_REQUIRED`), a changed password clears it, old token is rejected, and participant/judge/admin areas stay separated (403/401) |
| `test_logout_invalidates_token` | Logout bumps `token_version`; the old token can no longer call protected endpoints |
| `test_participant_codes_temporary_passwords_and_argon2id` | Codes are `POA-<year>-001…`; temporary passwords are random; stored hashes are Argon2id (`$argon2id$`), never plaintext |
| `test_duplicate_identity_and_weak_password_are_rejected` | Duplicate email/username and weak passwords are rejected |

This file also covers invalid login (`401`) and role restrictions.

### Competition — `tests/test_competition.py` (4 tests)

| Test | What it proves |
|---|---|
| `test_single_competition_lifecycle_pause_resume_and_end` | `draft → ready → live → paused → live → completed`; invalid transitions rejected; pause freezes remaining time; resume continues correctly; end stops the timer |
| `test_timer_persists_across_requests_and_pause_blocks_submissions` | The countdown is computed from server state across requests; paused events reject submissions (`409`); remaining time is preserved |
| `test_server_deadline_auto_completes_and_rejects_late_submissions` | When server time passes `ends_at`, the event auto-completes and late submissions are rejected |
| `test_settings_validation_after_start` | Timer-related settings cannot change after start; validation rules hold |

### Challenges — `tests/test_challenges.py` (5 tests)

| Test | What it proves |
|---|---|
| `test_upload_private_image_publish_and_no_answer_leak` | Create with multipart image upload, publish, image served through signed endpoint; participant responses contain no official answers or answer key; draft challenges are hidden from participants |
| `test_unpublish_archive_and_rubric_updates` | Unpublish hides a challenge from participants; republishing restores access; question text can be edited and a question added; a rubric/max-mark mismatch is rejected (`422`); a matching rubric update succeeds; archived challenges reject edits and deletion (`409`) |
| `test_challenge_validation_and_image_types` | Image type validation (magic bytes), size limit, rubric sum validation, difficulty/category checks, required questions |
| `test_metadata_sanitised_copy_is_opt_in` | Original file bytes are kept by default; `sanitize_image=true` produces a metadata-stripped copy |
| `test_only_admin_can_manage_challenges` | Participants and judges receive `403` on admin challenge endpoints |

### Submissions — `tests/test_submissions.py` (5 tests)

| Test | What it proves |
|---|---|
| `test_multiple_attempts_are_stored_separately_and_never_overwritten` | Attempt 1, 2, 3 are stored as separate rows with server timestamps; earlier attempts do not change |
| `test_invalid_submissions_are_rejected` | Missing evidence, bad URL schemes, invalid coordinates, short methodology, unknown questions, duplicate answers and missing required answers return `422` |
| `test_submission_window_challenge_availability_and_deadline` | Submissions are rejected before start, on unpublished/archived challenges, and after the deadline; accepted while live |
| `test_participants_only_see_their_own_submissions` | A participant cannot read another participant's submission (`404`) |
| `test_result_visibility_and_released_score_details` | Scores and judge comments are hidden until results are released and an evaluation is final; released results show only the participant's own data |

### Evaluation — `tests/test_evaluations.py` (2 tests)

| Test | What it proves |
|---|---|
| `test_judge_evaluation_validation_finalization_and_audit` | Partial marks are accepted; marks above a criterion maximum or challenge maximum are rejected; drafts cannot be finalized; completed evaluations finalize once and recalculate scores; already-finalized and finalized-to-draft cases return `409`; audit entries are written; another judge's evaluation is stored separately, not overwritten |
| `test_judge_authorization_ownership_revision_and_suspicious_flag` | Judges can evaluate submissions; participants and admins-only actions are restricted appropriately; judges cannot revise another judge's evaluation (`403`); revisions and suspicious flags with reasons work; finalized evaluations recalculate immediately when revised |

### Leaderboard — `tests/test_leaderboard.py` (3 tests)

| Test | What it proves |
|---|---|
| `test_highest_valid_evaluated_attempt_counts_once` | For one participant and challenge, only the highest **valid finalized** attempt counts (attempts are not summed); rejected/unfinalized attempts do not count |
| `test_ranking_rules_and_tie_breakers` | Ranking by total score, then evidence score, then geographical accuracy score, then earlier valid submission time |
| `test_private_leaderboard_exports_reports_and_audit` | Participants and judges are denied the leaderboard (`403`); admin can read it, export CSV, read reports and export reports; audit logging works |

### Requirement coverage summary

| Requirement area | Covered by |
|---|---|
| Valid/invalid login, disabled accounts, role restrictions | `test_auth.py` |
| Competition start, pause, resume, end, timer persistence, deadline | `test_competition.py` |
| Challenge create, image upload, publish, unpublished protection | `test_challenges.py` |
| Multiple attempts, history, invalid submissions, deadline, evidence validation | `test_submissions.py` |
| Judge authorization, partial marks, maximum marks validation, evaluation history | `test_evaluations.py` |
| Correct ranking, tie-breaking, participant denied, admin permitted | `test_leaderboard.py` |

---

## 3. Static checks

### Python

```bash
cd backend
../.venv/bin/python -m compileall -q app alembic tests
```

### Frontend JavaScript

```bash
for f in frontend/assets/js/*.js frontend/config/*.js; do node --check "$f" || exit 1; done
```

### Shell scripts

```bash
sh -n scripts/build-frontend.sh
```

### Migration smoke check (development database)

```bash
cd backend
rm -f photo_osint_arena.db
alembic upgrade head
alembic current        # 0001 (head)
alembic downgrade base
alembic upgrade head
```

Do not run the downgrade on production data.

---

## 4. Manual end-to-end smoke test

Run this in a development environment (or on the deployed site a day before the event) with a real browser. It takes about 15 minutes and follows the same path as the browser QA done for this project.

### Setup

1. Start the backend and frontend (see the root [README.md](../README.md#2-frontend) or use the deployed URLs).
2. Sign in as admin.
3. Open Admin → **Competition Settings** and confirm status is `DRAFT`.

### Admin creates accounts and a challenge

4. **Participants → Add participant.** Fill name, email, username, college, department, year. Submit. Verify:
   - the success dialog shows a participant ID like `POA-2026-001` and a temporary password;
   - the participant appears in the list without a page reload.
5. **Judges → Add judge.** Verify the judge appears in the list.
6. **Challenges → New challenge.** Fill title, description, difficulty, category, max marks, hints, two or more questions with official answers, answer key and rubric (total must equal max marks). Upload a JPEG/PNG/WebP image and confirm the preview appears. Save as draft, then **Publish** and confirm the status badge changes.

### Forced password change and role guards

7. In a private window, sign in as the new participant with the temporary password. Verify you are redirected to the change-password page and cannot open another page first. Choose a valid new password. Verify the dashboard loads.
8. While signed in as the participant, open `/admin/leaderboard.html` directly. Verify you are redirected to the participant dashboard. The participant navigation must show no leaderboard link.
9. Sign out. Try an old temporary password. Verify login fails.

### Start, pause, resume (server timer)

10. As admin on **Competition Settings**, click **Start competition**. Verify status `LIVE` and a decreasing countdown.
11. Click **Pause**. Verify status `PAUSED` and the timer text stays the same after a few seconds (reload the page and compare the remaining time). Verify a participant page shows that submissions are blocked while paused.
12. Click **Resume**. Verify the timer continues from the frozen value.

### Participant attempts

13. As the participant, open **All Challenges →** the published challenge. Verify:
    - the photograph loads;
    - zoom in/out, pan, reset and full screen work;
    - the countdown shown matches the server timer.
14. Submit attempt 1 with answers, both coordinates, at least one valid evidence URL with a description, and a methodology. Also try invalid inputs first (for example `ftp://` or `javascript:` evidence URL, blank methodology); the client and API must reject them. Verify success and that attempt number is **#1**.
15. Submit attempt 2 with different answers/coordinates. Verify both attempts appear in **My Submissions** and the form now offers attempt #3. Confirm attempt 1 still has its original data.
16. Verify **My Results** says results are not released yet (when `results_visible` is off).

### Judge evaluation

17. In another private window, sign in as the judge (change temporary password first). The dashboard and queue show pending submissions. Open attempt 2.
18. Verify the review page shows the participant's answers, evidence links, methodology, official answers and official key. Enter a rubric score above a criterion maximum and save — the API must reject it with a clear message. Enter valid partial marks for all criteria and mark the evaluation **Completed**. Verify the queue shows it evaluated.
19. Open attempt 1, enter a higher valid score and complete it. Verify **Evaluation History** lists both evaluations and neither is finalized yet.

### Finalization, best-attempt scoring and leaderboard

20. As admin, open **Evaluation Management**. Open attempt 2 and finalize its evaluation. Open **Private Leaderboard** and verify the participant's score equals that evaluation (not a sum of attempts).
21. Back in **Submissions / Evaluation Management**, finalize attempt 1 with the higher mark. Refresh the leaderboard and verify the participant's total is now the **higher single attempt** and "challenges completed" stays `1 / 1`. Verify the other participants appear with 0 and "Not Started".
22. Use the leaderboard search, college filter and sorting. Click **Export CSV** and open the file to verify columns and values. Repeat one export from **Reports** (submissions or scores).
23. Open **Audit Logs**. Verify login, account creation, challenge publish, submission, evaluation, finalization and export entries exist. Open a JSON detail view.
24. As the judge, open `/admin/evaluations.html` directly. Verify you are redirected to the judge dashboard. Confirm participant pages are also inaccessible to the judge (redirect to the judge dashboard). The admin APIs return `403` for a judge token.

### Results release and negative checks

25. As admin, in **Platform settings** enable **Release personal results** and save.
26. As participant, refresh **My Results**. Verify your own total, best attempt, percentage and criteria breakdown appear. Verify no other participant's data or rank appears anywhere in the participant area, and that the participant API endpoints (`/api/v1/admin/leaderboard`, `/api/v1/admin/dashboard`) return `403` if called with the participant token.
27. As admin, **Pause** then **End competition** (or test end after the main flow). Verify submissions are rejected after completion (`409` from the API; the submit form is disabled). For a repeat test, use a separate development database, because a completed event cannot restart.
28. Optional: disable a participant or judge account and verify its existing session stops working (next API call returns `401`).

### What was verified during development

The automated suite above passed (`26 passed`). In addition, these flows were checked manually in a browser against the local dev server during development:
- admin login, participant/judge creation, temporary-password change, credential copy dialogs;
- multipart challenge create with preview, publish, edit modal;
- start → pause (timer frozen) → resume (timer continues);
- two participant attempts on a challenge, client-side URL validation, workspace zoom/reset;
- judge rubric validation, draft/complete evaluation, history list;
- admin review modal, finalization of both attempts, leaderboard showing the best attempt only;
- results release, participant results page, admin-route redirect for a participant, CSV download from the leaderboard;
- admin reports, audit log listing, settings update.

The browser QA was exploratory: most visual checks used desktop-size screenshots; some pages were only partly inspected visually. Automated browser tests are not part of the repository. Re-run the manual smoke test after you deploy, because deployment adds CORS, HTTPS, Supabase Storage and real network latency that local tests cannot cover.

---

## 5. Production readiness checks (before the event)

- [ ] Automated backend tests pass locally (or in CI if you add a workflow).
- [ ] `GET https://<service>.onrender.com/health` returns `{"status":"ok","database":"ok"}`.
- [ ] The Netlify site loads, the login page renders, and signing in as admin works (CORS correct).
- [ ] Admin creates a test participant and test judge; both can sign in and change their temporary passwords.
- [ ] A test challenge with an image can be created, published and opened by the test participant; the image is served from the private Supabase bucket through a signed URL and does not load without it.
- [ ] One test submission, judge evaluation, admin finalization and leaderboard row work end to end on the deployed site.
- [ ] CSV export downloads valid CSV in the deployed environment.
- [ ] Participant and judge tokens receive `403` from admin endpoints (check with a browser console `fetch` or curl).
- [ ] Result release is off; a test participant sees "not released yet".
- [ ] The pre-event checklist in [DEPLOYMENT.md](DEPLOYMENT.md#pre-event-checklist) is complete.
- [ ] A backup (`pg_dump`) is taken, and exports are scheduled for after the event.

---

## 6. Known test limitations

- **No committed browser automation.** Frontend interactions were verified manually during development. Re-run the manual smoke test after deployment.
- **SQLite in tests, PostgreSQL in production.** Alembic's `0001` migration is written for PostgreSQL and SQLite; the circular `submissions.final_evaluation_id → evaluations.id` foreign key is added with `ALTER TABLE` on PostgreSQL and omitted on SQLite. Row-locking behaviour (`FOR UPDATE`) on PostgreSQL is not exercised by the SQLite tests; concurrent account/attempt creation is covered by unique constraints and the lock code path, but not by a load test.
- **Rate limiting is in-memory.** Tests verify the login limit inside one process. It resets on restart and is not shared across instances (Render free runs one instance).
- **Supabase Storage and Supabase PostgreSQL are not reached by tests.** Storage tests use the local HMAC-signed backend; PostgreSQL-specific behaviour is checked only by running the migrations against Supabase as described in [DEPLOYMENT.md](DEPLOYMENT.md).
- **Argon2id hashing cost in tests.** Tests use the same Argon2id parameters as production, so the suite takes a few seconds; this is expected.
