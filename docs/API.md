# API Reference

Base path: **`/api/v1`**

- Local: `http://localhost:8000/api/v1` (or same-origin `/api/v1` through `scripts/dev_server.py`)
- Production example: `https://<your-render-service>.onrender.com/api/v1`

Interactive OpenAPI documentation is served at `/docs` and `/redoc`, with the schema at `/openapi.json`. System endpoints outside the prefix: `GET /`, `GET /health`.

## Authentication and conventions

- All protected endpoints require `Authorization: Bearer <access_token>`.
- Tokens are returned by `POST /auth/login` and `POST /auth/change-password`. Default lifetime is 480 minutes (`ACCESS_TOKEN_EXPIRE_MINUTES`).
- If an account has `must_change_password = true`, every protected endpoint except `/auth/me`, `/auth/logout` and `/auth/change-password` returns **403** with a `PASSWORD_CHANGE_REQUIRED` code. The frontend redirects to `change-password.html`.
- Logout, password change, password reset and account disable increment `token_version`; all older tokens for that user become invalid (401).
- JSON request bodies use `Content-Type: application/json`, except challenge create/update which use `multipart/form-data`.
- Errors use `{"detail": "..."}`. Validation errors return 422 with `{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}`.
- Common status codes: `400` bad request, `401` missing/invalid token, `403` wrong role or password-change required, `404` not found / not available to this role, `409` state conflict (deadline, duplicate evaluation, already finalized, etc.), `413` request too large, `422` validation error, `429` login rate limit.
- Pagination: `page` (default 1) and `page_size` (default 10–25, maximum 100). List responses include `items`, `total`, `page`, `page_size` unless noted otherwise.
- All timestamps are UTC ISO-8601 with an explicit offset.
- Login rate limit: `LOGIN_MAX_ATTEMPTS` (default 5) failures per `LOGIN_WINDOW_SECONDS` (default 300) per client IP + identifier. Successful login clears the counter for that key. In-memory per backend process.

### Role summary

| Area | Anonymous | Participant | Judge | Admin |
|---|---|---|---|---|
| `/auth/*` | login only | own session | own session | own session |
| `/competition/status`, signed image URL | yes | yes | yes | yes |
| `/participant/*` | — | own data only | — | — |
| `/judge/*` | — | — | evaluate | — |
| `/admin/*` | — | — | — | full |

Backend dependencies enforce roles on every endpoint. Frontend page guards are not a security boundary.

---

## 1. System

| Method | Path | Description |
|---|---|---|
| GET | `/` | Service name, tagline, version, links |
| GET | `/health` | Database ping; `200 {"status":"ok","database":"ok",...}` or `503` if the DB is unavailable |

## 2. Authentication

### `POST /auth/login`
Body: `{"identifier": "email or username", "password": "..."}`

Returns:
```json
{
  "access_token": "<jwt>",
  "token_type": "bearer",
  "expires_in": 28800,
  "user": {
    "id": "uuid", "email": "kabir.singh@example.edu", "username": "kabir.singh",
    "full_name": "Kabir Singh", "role": "participant", "is_active": true,
    "must_change_password": false, "participant_code": "POA-2026-003",
    "college": "Hansraj College", "designation": null, "organization": null,
    "last_login_at": "2026-12-24T09:01:00Z"
  }
}
```
`401` for bad credentials (generic message), `403` when the account is disabled (detail mentions "disabled"), `429` when rate-limited (with a `Retry-After` header).

### `POST /auth/logout`
Protected. Bumps `token_version`, writes an audit entry. Returns `{"message": "You have been logged out."}`.

### `GET /auth/me`
Protected. Returns the current `user` object shown above. Allowed even while a password change is required.

### `POST /auth/change-password`
Protected. Body: `{"current_password": "...", "new_password": "..."}`.
- New password policy: 10–128 characters; at least three of lowercase, uppercase, digits, special characters; must not contain the user's full name parts, username or email; must differ from the current password.
- Returns `{"message": "Password changed successfully.", "access_token": "<new jwt>", "token_type": "bearer", "expires_in": 28800, "user": {...}}`. Old tokens are invalidated.

---

## 3. Competition

### `GET /competition/status` (public)
Returns the public competition state: `name`, `status`, `server_time`, `scheduled_start_at`, `scheduled_end_at`, `started_at`, `ends_at`, `remaining_seconds`, `timer_running`.

The full `CompetitionOut` object (also returned by admin endpoints and `GET /participant/dashboard`) contains:
`id, name, description, competition_date, scheduled_start_at, scheduled_end_at, duration_minutes, max_participants, instructions, rules, status, participant_id_year, results_visible, started_at, ends_at, paused_at, completed_at, server_time, remaining_seconds, timer_running, can_submit, published_challenges_count`.

Time rules:
- `remaining_seconds` is computed by the backend. For a live event it is `max(0, ends_at - now)`; while paused it is the frozen remaining duration; before start it is the full configured duration with `timer_running=false`; after the deadline `sync_competition_state` marks the event `completed`.
- `can_submit` is true only for `live` events before `ends_at`.
- Transitions: `draft → ready`, `draft|ready → live`, `live → paused`, `paused → live`, `live|paused → completed`. Invalid transitions return `409`.

### Admin competition settings
| Method | Path | Description |
|---|---|---|
| GET | `/admin/competition/settings` | Get the settings and live timer state (`CompetitionOut`) |
| PATCH | `/admin/competition/settings` | Update configuration |
| POST | `/admin/competition/ready` | Mark `ready` |
| POST | `/admin/competition/start` | Start the session |
| POST | `/admin/competition/pause` | Freeze timer and block submissions |
| POST | `/admin/competition/resume` | Continue from the frozen remaining time |
| POST | `/admin/competition/end` | Close the event permanently |

`PATCH` body fields (all optional): `name`, `description`, `competition_date` (`YYYY-MM-DD` or null), `scheduled_start_at`, `scheduled_end_at`, `duration_minutes` (5–1440), `max_participants`, `instructions`, `rules`, `participant_id_year`, `results_visible`.
- After the event has started, timer-related fields (`duration_minutes`, `scheduled_start_at`, `scheduled_end_at`) cannot be changed. Name, description, instructions, rules and participant limit can still be adjusted.
- `participant_id_year` affects only participants created afterwards.
- Action endpoints return `{"message": "...", "competition": {...}}`.

---

## 4. Admin — participants and judges

### Participants
| Method | Path | Description |
|---|---|---|
| GET | `/admin/participants` | List participants. Query: `search`, `is_active`, `page`, `page_size` |
| POST | `/admin/participants` | Create an account and participant ID |
| PATCH | `/admin/participants/{participant_id}` | Edit details or enable/disable the account |
| POST | `/admin/participants/{participant_id}/reset-password` | Generate a new temporary password |

Create body:
```json
{
  "full_name": "Kabir Singh", "email": "kabir.singh@example.edu", "username": "kabir.singh",
  "password": "optional-initial-password", "college": "Hansraj College",
  "department": "Forensic Science", "year_of_study": 3, "phone": "+91..."
}
```
- `password` is optional; if omitted a secure temporary password is generated and returned once.
- Returns `201 {"participant": {...}, "temporary_password": "..." | null, "message": "..."}`.
- The next code in the configured year is assigned (e.g. `POA-2026-003`). Account creation fails with `409` when `max_participants` is reached or the email/username already exists.
- PATCH accepts `full_name`, `email`, `username`, `college`, `department`, `year_of_study`, `phone`, `is_active`. Disabling sets `is_active=false`, bumps `token_version` and forces existing sessions to end. A password reset sets a new random temporary password, sets `must_change_password=true`, bumps `token_version` (existing sessions end) and is audited; a disabled account still cannot sign in until an admin re-enables it. Newly created accounts with a generated or supplied password must change it at first login.
- Reset password response: `{"temporary_password": "...", "message": "..."}` and sets `must_change_password=true`.

### Judges
| Method | Path | Description |
|---|---|---|
| GET | `/admin/judges` | List judges. Query: `search`, `is_active`, `page`, `page_size` |
| POST | `/admin/judges` | Create a judge account |
| PATCH | `/admin/judges/{judge_id}` | Edit details or enable/disable |
| POST | `/admin/judges/{judge_id}/reset-password` | Generate a new temporary password |

Create body: `full_name`, `email`, `username`, optional `password`, `designation`, `organization`. Returns `{"judge": {...}, "temporary_password": "...", "message": "..."}`.

---

## 5. Admin — dashboard, submissions and evaluation management

### `GET /admin/dashboard`
Returns:
`total_participants, active_participants, total_judges, active_judges, total_challenges, published_challenges, total_submissions, pending_evaluations, completed_evaluations, rejected_submissions, suspicious_evaluations, competition (CompetitionOut), recent_submissions (AdminSubmissionSummary[])`.

### Admin submissions
| Method | Path | Description |
|---|---|---|
| GET | `/admin/submissions` | List every attempt. Query: `search`, `status` (`submitted|under_review|evaluated|rejected`), `challenge_id`, `participant_id`, `has_evaluations` (bool), `page`, `page_size` |
| GET | `/admin/submissions/{submission_id}` | Full detail including official keys, answers, evidence and all judge evaluations |
| POST | `/admin/submissions/{submission_id}/finalize` | Body `{"evaluation_id": "uuid"}` — explicitly finalize a completed evaluation |
| POST | `/admin/submissions/{submission_id}/unfinalize` | Remove finalization, return to `under_review`, recalculate |
| POST | `/admin/submissions/{submission_id}/reject` | Body `{"reason": "..."}` (3–1000 chars) — exclude from scores; evaluations are kept |
| POST | `/admin/submissions/{submission_id}/reopen` | Return a rejected submission to review (not counted until finalized again) |

List item (`AdminSubmissionSummary`): `id, participant_id, participant_code, participant_name, college, challenge_id, challenge_title, attempt_number, status, submitted_at, evaluation_count, completed_evaluation_count, finalized_evaluation_id, final_score, is_suspicious, finalized_at`.

Detail (`AdminSubmissionDetail`): all list fields plus `latitude, longitude, methodology, answers (with question_type and official_answer), evidence, image_url, official_answer_key, evaluation_criteria, max_marks, evaluations (EvaluationOut[]), rejected_reason`. This is the only area where official answers and keys are returned to the organizer, alongside judge review.

Finalization rules:
- Only a **completed** evaluation can be finalized. Drafts return `409`.
- Finalizing a different completed evaluation replaces the previous final choice. Already-finalized returns `409`.
- Finalization sets status `evaluated`, recalculates `challenge_scores` and writes audit entries. The response is `{"message": "Evaluation finalized with X.XX/100 marks. Scores recalculated."}`.
- Rejecting a finalized submission clears finalization and recalculates; judge evaluations are retained.
- Reopening sets `under_review` when evaluations exist, otherwise `submitted`.

---

## 6. Admin — challenges

| Method | Path | Description |
|---|---|---|
| GET | `/admin/challenges` | List. Query: `search`, `status`, `difficulty`, `category`, `page`, `page_size` |
| POST | `/admin/challenges` | Create challenge (multipart, draft) |
| PATCH | `/admin/challenges/{challenge_id}` | Update challenge (multipart) |
| POST | `/admin/challenges/{challenge_id}/publish` | Publish (`draft` or `unpublished` → `published`) |
| POST | `/admin/challenges/{challenge_id}/unpublish` | Hide from participants |
| POST | `/admin/challenges/{challenge_id}/archive` | Archive permanently |
| DELETE | `/admin/challenges/{challenge_id}` | Same as archive (soft delete; history retained) |

Multipart fields for `POST` and `PATCH`:

| Field | Required on create | Notes |
|---|---|---|
| `title` | yes | 3–200 chars |
| `description` | yes | 10–10000 chars |
| `difficulty` | yes | `easy`, `medium`, `hard`, `expert` |
| `category` | yes | one of the seven categories |
| `max_marks` | yes | 1–1000; must equal the rubric sum |
| `image` | yes (create) | JPEG, PNG or WebP, validated by magic bytes, ≤ `MAX_IMAGE_BYTES` (default 8 MB) |
| `sanitize_image` | no | `"true"` creates a metadata-stripped copy; default keeps original bytes and metadata |
| `hints` | no | JSON array of strings |
| `questions` | yes | JSON array (1–30 items) of `{id?, prompt, question_type, required, official_answer}`; `question_type` is `text|textarea|url|number`; prompt 3–1000 chars; existing question `id`s are updated in place when supplied, new ones created, omitted ones removed. On update, a question that already has participant answers cannot be removed (`409`) — edit its text instead |
| `official_answer_key` | no | String, ≤ 20000 chars |
| `evaluation_criteria` | no | JSON array of `{key,label,max_marks,description}`; when omitted, creation uses the default 100-mark rubric. Keys: lowercase letters, numbers, underscores, 2–40 chars, unique. Marks are integers ≥ 0 and the sum **must** equal `max_marks`. Maximum 12 criteria |

Admin challenge object: `id, title, description, difficulty, category, category_label, max_marks, status, hints, image_url (short-lived signed URL), image_filename, image_mime, image_size, image_sanitized, official_answer_key, evaluation_criteria, created_at, updated_at, published_at, archived_at, questions (with official_answer), submission_count`.
- Archived challenges cannot be edited or republished. Publishing requires at least one question and a valid rubric; publishing an already published challenge returns `409`. Unpublish only applies to a published challenge.
- On `PATCH`, if `image` is omitted the existing image is kept; if a new image is supplied, the old object is removed after a successful commit and `sanitize_image` applies to the new file. Changing `max_marks` without sending a matching rubric is rejected unless the existing rubric still adds up.
- Unpublishing or archiving immediately triggers score recalculation so unpublished challenge scores do not appear on the leaderboard. Republishing restores eligibility.

Example:
```bash
curl -X POST "$API/admin/challenges" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -F "title=The Harbour Clock Tower" \
  -F "description=A red-brick clock tower beside a working harbour..." \
  -F "difficulty=medium" -F "category=landmark_identification" -F "max_marks=100" \
  -F 'hints=["Look at the street sign","Consider a western European port city"]' \
  -F 'questions=[{"prompt":"Name the city and country.","question_type":"text","required":true,"official_answer":"Bristol, United Kingdom"}]' \
  -F "official_answer_key=Bristol, United Kingdom, approximately 51.4497 N, 2.5972 W" \
  -F 'evaluation_criteria=[{"key":"correct_identification","label":"Correct identification","max_marks":25,"description":""},{"key":"geographical_accuracy","label":"Geographical accuracy","max_marks":25,"description":""},{"key":"evidence_verification","label":"Evidence verification","max_marks":20,"description":""},{"key":"investigation_methodology","label":"Investigation methodology","max_marks":15,"description":""},{"key":"time_management","label":"Time management","max_marks":10,"description":""},{"key":"submission_quality","label":"Submission quality","max_marks":5,"description":""}]' \
  -F "sanitize_image=false" \
  -F "image=@harbour-tower.png;type=image/png"
```
The rubric must add up to `max_marks` (100 in this example). Omit `evaluation_criteria` on create to use the default 100-mark rubric. After creation, call `POST /admin/challenges/{id}/publish` to make the challenge available to participants once the event is live.

### Signed media delivery
`GET /challenges/{challenge_id}/image?exp=<unix>&sig=<hmac>` (no auth header needed; short-lived signature).
- Used only when `STORAGE_BACKEND` resolves to **local** (development/tests). The backend verifies the HMAC and expiry (default 900 s) and serves the file from local storage. It is not exposed in OpenAPI.
- With Supabase Storage, `image_url` fields contain a Supabase signed URL valid for `SIGNED_URL_TTL_SECONDS` (default 900 s). The bucket stays private.

---

## 7. Admin — private leaderboard, reports, audit, settings

### `GET /admin/leaderboard` (Admin only)
Query: `search` (participant code, name, college), `college`, `sort`, `order` (`asc|desc`), `page`, `page_size`.
`sort` accepts: `rank`, `participant_code`, `participant_name`, `college`, `total_score`, `percentage`, `challenges_completed`, `evaluation_status`, `last_submission_at`, `evidence_score`, `geo_accuracy_score`. Default: `rank asc`.

Response:
```json
{
  "entries": [{
    "rank": 1, "participant_id": "uuid", "participant_code": "POA-2026-003",
    "participant_name": "Kabir Singh", "college": "Hansraj College",
    "total_score": 85.0, "max_available": 100.0, "percentage": 85.0,
    "challenges_completed": 1, "evaluation_status": "Complete",
    "last_submission_at": "2026-12-24T09:08:00Z",
    "evidence_score": 18.0, "geo_accuracy_score": 23.0
  }],
  "total": 3, "page": 1, "page_size": 15,
  "max_available": 100.0, "total_published_challenges": 1,
  "generated_at": "2026-12-24T09:13:00Z"
}
```
- Ranking: total score ↓, evidence verification score ↓, geographical accuracy score ↓, earlier valid submission time ↑. `rank` reflects this official ordering; other `sort` values reorder the visible list without changing official rank.
- All active participants appear, including those with no submissions (0 score, `Not Started`).
- `evaluation_status` is `Complete` when every attempted/published challenge is finalized, `In Progress` when some evaluated attempts exist, otherwise `Not Started`.
- **Participants and judges receive 403** on every leaderboard endpoint. Never expose this data through participant APIs.

### `GET /admin/leaderboard/export`
Same filters as the leaderboard (no pagination). Returns CSV (`text/csv`, UTF-8 with BOM so Excel opens it correctly) with columns: `Rank, Participant ID, Participant Name, College, Total Score, Maximum Available Marks, Percentage, Challenges Completed, Evaluation Status, Last Submission Time, Evidence Score, Geographical Accuracy Score`. Filename like `photo-osint-leaderboard-YYYYMMDD-HHMMSS.csv`.

### `GET /admin/reports`
Returns: `competition, participants_registered, participants_with_submissions, participation_rate, total_submissions, pending_submissions, evaluated_submissions, rejected_submissions, evaluation_completion_rate, total_evaluations, completed_evaluations, challenges[{challenge_id,title,status,difficulty,category,max_marks,submissions,participants_attempted,finalized_submissions,average_score,highest_score}], score_distribution[{label,count}], generated_at`.

### `GET /admin/reports/export?type=leaderboard|submissions|scores`
Returns a CSV download (`text/csv`, UTF-8 with BOM):
- `type=leaderboard` (default) — `Rank, Participant ID, Participant Name, College, Total Score, Maximum Available Marks, Percentage, Challenges Completed, Evaluation Status, Last Submission Time`; filename `photo-osint-results-YYYYMMDD-HHMMSS.csv`.
- `type=submissions` — `Submission ID, Participant ID, Participant Name, College, Challenge, Attempt, Status, Submitted At, Final Score, Maximum Marks, Finalized At, Evaluations, Suspicious Flag`; filename `photo-osint-submissions-YYYYMMDD-HHMMSS.csv`.
- `type=scores` — `Participant ID, Participant Name, College, Challenge, Best Score, Maximum Marks, Percentage, Evidence Score, Geographical Accuracy Score, Updated At`; filename `photo-osint-challenge-scores-YYYYMMDD-HHMMSS.csv`.

### `GET /admin/audit-logs`
Query: `action` (exact action name), `search`, `page`, `page_size`.
Response: `{items:[{id, actor_user_id, actor_name, actor_role, action, entity_type, entity_id, details, ip_address, created_at}], total, page, page_size, actions:[distinct action names]}`.

### Platform settings
| Method | Path | Description |
|---|---|---|
| GET | `/admin/settings` | `{participant_id_year, results_visible, admin_name, admin_email, admin_username}` |
| PATCH | `/admin/settings` | Body: any of `{participant_id_year (2020–2100), results_visible (bool)}` |

When `results_visible` is false, participants see only pending messages for scores and results. When true, each participant sees only their own total and counting attempts.

---

## 8. Participant endpoints

All participant endpoints require a participant token, apply only to the authenticated participant, and never contain official answers, official keys, rubric text, other participants' data or leaderboard data.

### `GET /participant/dashboard`
Returns:
`participant_code, full_name, college, competition (CompetitionOut), results_visible, total_score (number|null), max_available, percentage (number|null), stats{available_challenges, attempts_submitted, challenges_attempted, pending_evaluations}, challenges (ParticipantChallengeSummary[]), recent_submissions (SubmissionParticipantOut[], up to 5)`.
`total_score`/`percentage` are null unless `results_visible` is true. `available_challenges` counts published challenges, but the list is empty until the event has started (`live`, `paused` or `completed`).

### `GET /participant/challenges`
Returns `{items: ParticipantChallengeSummary[], total, competition_status, is_open}`.
`ParticipantChallengeSummary`: `id, title, description, difficulty, category, category_label, max_marks, image_url, attempt_count, latest_status, best_score (only when results are released), score_released, evaluation_status` (`Not attempted`, `Awaiting Review`, `Under Review`, `In Review`, `Evaluated`, `Rejected`).
Items are empty before the event starts. Only `published` challenges appear.

### `GET /participant/challenges/{challenge_id}`
Returns `ParticipantChallengeDetail`: `id, title, description, difficulty, category, category_label, max_marks, hints, image_url, image_filename, questions[{id, prompt, question_type, required, order_index}], attempt_count, competition_status, can_submit, server_time, remaining_seconds, published_at`.
- Returns 404 when the event has not started or the challenge is not published.
- No official answers or rubric are included.

### `POST /participant/submissions`
Body:
```json
{
  "challenge_id": "uuid",
  "answers": [
    {"question_id": "uuid", "answer_text": "Bristol, United Kingdom"},
    {"question_id": "uuid", "answer_text": "51.4497, -2.5972"}
  ],
  "latitude": 51.4497,
  "longitude": -2.5972,
  "evidence": [
    {
      "source_url": "https://www.openstreetmap.org/?mlat=51.4497&mlon=-2.5972#map=17/51.4497/-2.5972",
      "source_description": "OpenStreetMap view of the harbour quay and clock tower",
      "question_id": null,
      "notes": "Tower footprint matches the photograph."
    }
  ],
  "methodology": "I read the street sign, compared the tower with OpenStreetMap imagery..."
}
```
Validation and rules:
- Challenge must be `published`; event must be `live` and before the deadline. Otherwise `404`/`409` with a clear message (not started, paused, ended, deadline passed).
- `answers`: max 50; each question at most once; every `required` question must be answered with non-blank text (1–5000 chars); unknown question IDs are rejected. Optional questions may be omitted.
- `latitude` (−90…90) and `longitude` (−180…180): provide both or neither.
- `evidence`: 1–20 items. `source_url` must be an `http://` or `https://` URL with a dotted host, no spaces/control characters, ≤ 2048 chars (private/loopback hosts are not fetched). `source_description` 2–300 chars. `question_id` must belong to the challenge if supplied. `notes` ≤ 1000 chars. **The backend never sends a request to these URLs.**
- `methodology`: 10–5000 chars after trimming.
- The attempt number is allocated on the server; `submitted_at` is server time. All attempts are kept; no update/delete endpoint exists for participants.
- Returns `201 SubmissionParticipantOut`:
  `id, challenge_id, challenge_title, attempt_number, status, submitted_at, latitude, longitude, methodology, answers[{id,question_id,question_prompt,answer_text}], evidence[{id,source_url,source_description,question_id,notes}], score_released, final_score, max_marks, criteria_scores, judge_comments, finalized_at`.
  Score fields (`final_score`, `criteria_scores`, `judge_comments`, `finalized_at`) are present only when the submission is finalized and `results_visible` is true.

### `GET /participant/submissions`
Query: `challenge_id`, `status` (`submitted|under_review|evaluated|rejected`), `page`, `page_size`. Returns only the caller's attempts, newest first, as `SubmissionParticipantOut` items. Scores are redacted unless finalized and results are released.

### `GET /participant/submissions/{submission_id}`
Returns one of the caller's own attempts. Another participant's ID returns `404`.

### `GET /participant/results`
If `results_visible` is false: `{visible: false, message: "Results have not been released by the organizer.", participant_code}`.
If true: `{visible: true, participant_code, total_score, max_available, percentage, challenges:[{challenge_id, title, max_marks, best_score, percentage, selected_attempt, submission_id, evidence_score, geo_accuracy_score, submitted_at, finalized_at}]}`. One entry per published challenge; unattempted challenges have only `challenge_id`, `title`, `max_marks`. Never includes other participants or global ranks.

---

## 9. Judge endpoints

Judges can list and read all submissions and challenges, but only create/revise their **own** evaluations. They cannot finalize, reject, change competition settings, manage accounts or view the leaderboard.

### `GET /judge/dashboard`
Returns `{pending_submissions, completed_evaluations, draft_evaluations, total_submissions, submissions_evaluated_by_me, assigned_challenges:[{challenge_id,title,submission_count,pending_count,finalized_count}], pending_queue: JudgeSubmissionSummary[]}`. `completed_evaluations` counts this judge's own completed evaluations. `pending_queue` lists up to 8 pending submissions.

### `GET /judge/submissions`
Query: `search` (participant code/name, challenge title), `challenge_id`, `status`, `page`, `page_size`.
`JudgeSubmissionSummary`: `id, participant_code, participant_name, college, challenge_id, challenge_title, attempt_number, status, submitted_at, my_evaluation_id, my_evaluation_status, my_total_score, is_final, finalized_at`.
- All submissions are visible to every active judge. `my_*` fields refer only to the requesting judge's evaluation.

### `GET /judge/submissions/{submission_id}`
Returns `JudgeSubmissionDetail`:
`id, participant_code, participant_name, college, challenge_id, challenge_title, challenge_description, challenge_category, challenge_difficulty, category_label, attempt_number, status, submitted_at, latitude, longitude, methodology, answers[{id, question_id, question_prompt, answer_text, question_type, official_answer}], evidence, image_url, hints, official_answer_key, evaluation_criteria, max_marks, my_evaluation (EvaluationOut|null), finalized, finalized_at, can_evaluate, rejected_reason`.
- `can_evaluate` is false for rejected submissions.
- This endpoint exposes official answers and keys to judges; it is not available to participants.

### `POST /judge/evaluations`
Body:
```json
{
  "submission_id": "uuid",
  "criteria_scores": {
    "correct_identification": 22, "geographical_accuracy": 23, "evidence_verification": 18,
    "investigation_methodology": 13, "time_management": 6, "submission_quality": 3
  },
  "comments": "Strong identification...",
  "complete": true,
  "is_suspicious": false,
  "suspicious_reason": null
}
```
- All rubric keys must be supplied as numbers within `0…criterion.max_marks` (partial and decimal marks allowed, rounded to 2 decimals). Unknown keys are rejected. A missing key defaults to 0. Total cannot exceed `challenge.max_marks`.
- `complete: false` stores a draft; `true` marks it completed. Completing is what makes it eligible for administrator finalization.
- `is_suspicious: true` requires `suspicious_reason` (non-blank, ≤ 2000 chars).
- A judge may have only one evaluation per submission; a second POST returns `409` — use PATCH to revise. Rejected submissions cannot be evaluated (`409`).
- The submission moves from `submitted` to `under_review`. Returns `201 EvaluationOut`.
- If another judge already evaluated the submission, this creates a separate row; nothing is overwritten.

`EvaluationOut`: `id, submission_id, judge_id, judge_name, criteria_scores, total_score, comments, status (draft|completed), is_suspicious, suspicious_reason, is_final, created_at, updated_at`.

### `PATCH /judge/evaluations/{evaluation_id}`
Revises the judge's own evaluation. Another judge's evaluation returns `403`. Body fields (all optional): `criteria_scores`, `comments`, `complete`, `is_suspicious`, `suspicious_reason`.
- New criteria scores are validated again against the current rubric and challenge maximum.
- A finalized evaluation cannot be returned to draft (`409`); ask an administrator to unfinalize it. Revising a finalized completed evaluation recalculates the participant's score immediately. Rejected submissions cannot be revised (`409`).
- Audit log records `EVALUATION_REVISED`, `EVALUATION_COMPLETED` or `EVALUATION_RETURNED_TO_DRAFT` with old/new totals and criteria scores.
- Returns `EvaluationOut`.

### `GET /judge/evaluations`
Query: `page`, `page_size`. Returns this judge's evaluation history, newest updated first:
`items[{id, submission_id, participant_code, participant_name, challenge_title, attempt_number, total_score, status, is_suspicious, is_final, created_at, updated_at}], total, page, page_size`.

---

## 10. Permissions and data-protection tests

The automated suite (`backend/tests`) covers the key API protections, including:
- participant access to leaderboard, admin and judge endpoints is denied;
- participant submissions remain private to their owner;
- unreleased scores and judge comments are redacted for participants;
- official answers never appear in participant challenge payloads;
- judges can only revise their own evaluations;
- only admins can finalize, reject, unfinalize or reopen;
- multiple attempts and the "highest valid finalized attempt counts once" rule.

See [TESTING.md](TESTING.md) for test names and commands.
