# PharmaAssist backend

The HTTP API behind the PharmaAssist frontend. It is a Python FastAPI service that reads the PostgreSQL catalogue in `database/`, answers medicine questions from approved label text, and keeps accounts, conversations, search history, saved medicines and feedback.

```
frontend/website, frontend/prototype ──HTTP──▶ backend (FastAPI)
                                                 ├─ pharma_api.*  approved labels only (search, details, alternatives)
                                                 ├─ app.*         accounts, chats, history, saved medicines, feedback
                                                 └─ pharma.*      staff review and publication functions
```

## Run locally

You need Python 3.10 or newer and the catalogue database from the [root README](../README.md) (`init.sql`, then `import_labels.py`). `init.sql` now also creates the `app` schema (`database/migrations/004_app.sql`).

From the `backend/` folder, in Bash:

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env          # then set DATABASE_URL and JWT_SECRET
.venv/bin/python -m app.cli create-user --email pharmacist@example.com --name "Pharmacist" --role pharmacist
.venv/bin/python -m app.cli create-user --email admin@example.com --name "Admin" --role admin
.venv/bin/uvicorn app.main:app --reload --port 8000
```

In PowerShell, use `.venv\Scripts\python.exe` and `.venv\Scripts\uvicorn.exe`, and `Copy-Item .env.example .env`. `create-user` asks for the password when `--password` is left out.

Then open:

- http://localhost:8000/ for the landing page
- http://localhost:8000/prototype/ for the app, now connected to the API
- http://localhost:8000/docs for the interactive API reference (OpenAPI at `/openapi.json`)

### Publishing labels

The import puts every label in the review queue, and the public API only shows published labels. A pharmacist reviews each label version and an admin publishes it, through the staff routes below.

For development there is a shortcut that reviews and publishes every imported label in one step:

```bash
.venv/bin/python -m app.cli dev-publish --pharmacist pharmacist@example.com --admin admin@example.com
```

It records the note "Development data load: bulk publication for testing, not a clinical pharmacist review." on every review. Never run it on a database real patients use.

## Configuration

Settings come from environment variables or `backend/.env` (git-ignored). `.env.example` lists them all.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | required | PostgreSQL connection for the API |
| `STAFF_DATABASE_URL` | `DATABASE_URL` | Separate connection for the staff routes |
| `JWT_SECRET` | required | At least 32 random characters; signs access tokens |
| `ACCESS_TOKEN_MINUTES` | `1440` | Token lifetime |
| `OPENAI_API_KEY` | empty | Turns on language-model answers. Without it, answers quote the label |
| `OPENAI_MODEL`, `OPENAI_BASE_URL` | `gpt-4o-mini`, OpenAI | Any OpenAI-compatible chat completions endpoint |
| `CORS_ORIGINS` | localhost:8000 | Comma-separated origins allowed to call the API from another host |
| `SERVE_FRONTEND` | `true` | Serve `frontend/website` at `/` and `frontend/prototype` at `/prototype` |
| `CHAT_RATE_PER_MINUTE`, `AUTH_RATE_PER_MINUTE` | `20`, `10` | Per user or IP address |

## API

All routes are under `/api`. Signed-in routes take `Authorization: Bearer <access_token>` from register or login. `medicine_id` is the stable SPL set ID; `label_id` is the label version.

| Route | What it does |
| --- | --- |
| `GET /health` | Service status, database status, assistant mode and published label count |
| `GET /medicines/search?q=&limit=` | Ranked search: exact name, normalized name, brand variant, ingredient, then similar names. Returns `level` 1–3, `approximate_only` and `did_you_mean`. Saved to history when signed in |
| `GET /medicines/{medicine_id}` | The published label: attributes, sections, and a patient `summary` with uses, warnings and safety excerpts for pregnancy, children, older adults and chronic conditions. `404` when not published |
| `GET /medicines/{medicine_id}/alternatives` | Pharmacist-verified alternatives, plus other published products with the same active ingredients, marked unverified |
| `GET /medicines/{medicine_id}/offers` | Pharmacy offers; `unavailable` until offer data exists |
| `GET /interactions?first=&second=` | A reviewed interaction for the exact pair; `unavailable` when none is on record |
| `POST /chat` | The assistant (below) |
| `POST /auth/register`, `POST /auth/login` | Create an account or sign in; both return an access token and the user |
| `GET`, `PATCH`, `DELETE /me`; `POST /me/password` | Profile, language, history and notification preferences, password change, account deletion (needs the password) |
| `/me/conversations` | List, search (`q`), create, open, rename and delete saved conversations |
| `/me/searches` | Search history: list, delete one, clear |
| `/me/saved-medicines` | Save, list, remove; `status` is `current`, `label_updated` or `withdrawn`; `POST …/{id}/acknowledge` marks a label change as seen |
| `GET /me/notifications` | Label updates and withdrawals for saved medicines, and staff replies to feedback |
| `/me/feedback` | Report a wrong answer, missing information or a bad search result, linked to the user's own message or search |
| `/staff/review-queue`, `/staff/labels/{label_id}` | Pharmacist and admin: the queue, and any label version with its reviews |
| `POST /staff/labels/{label_id}/review` | Pharmacist: `accepted`, `needs_changes` or `rejected`, with notes |
| `POST /staff/labels/{label_id}/publish`, `…/withdraw` | Admin: publish an accepted version, or withdraw the live one |
| `GET /staff/publication-events` | Admin: publication history |
| `PUT /staff/members` | Admin: grant, change or deactivate a staff role |
| `GET /staff/feedback`, `PATCH /staff/feedback/{id}` | Staff: the feedback queue, status and reply |

Errors use FastAPI's shape, `{"detail": "..."}`, with `401`, `403`, `404`, `409`, `422`, `429` (with `Retry-After`) and `503` when the database is unreachable.

## The assistant

`POST /api/chat` takes `message`, `language` (`en` or `ar`), and optionally `medicine_id`, `context_medicine_id`, `conversation_id` and `history`. It works in this order:

1. **Urgent messages first.** Overdose, poisoning or self-harm wording returns `urgent` with emergency, Poison Help (1-800-222-1222) and 988 contacts, and no medicine content.
2. **Find the medicine.** An explicit `medicine_id` wins. Otherwise the message is matched against approved names and ingredients. One clear product is answered. Several products with the same name return `needs_selection` with `candidates`, because the project report requires the person to pick their product before any explanation. Only similar names return `needs_confirmation`. A follow-up that names no medicine uses `context_medicine_id`, or the conversation's last medicine. Nothing found returns `no_match`.
3. **Answer only from the label.** The label sections that fit the question (uses, dosage forms, side effects, warnings, interactions) and the safety excerpts for any group the question mentions are numbered as sources. With `OPENAI_API_KEY`, the model writes a short plain-language answer from those sources only, citing them as `[1]`, `[2]`. Without a key, or if the model fails, the answer quotes the label directly. `mode` says which.
4. **Safety rules.** It never gives a personal dose, diagnosis or prescription, never presents a same-ingredient product as a substitute, and always ends with the advice to confirm with a pharmacist or doctor.

The response carries `status`, `text`, `confidence`, `medicine`, `candidates`, `warnings`, `sources` (with label version, source URL and effective date), `follow_up` suggestions, `detected` groups and intents, and a `disclaimer`. Guests are never stored; the browser sends recent turns in `history`. Signed-in users with history on get `conversation_id` and `message_id` back.

The labels are US openFDA text in English. Arabic answers put Arabic headings and guidance around the quoted English text, or translate it fully when a language model is configured.

## Security and privacy

- Passwords are hashed with scrypt and a random salt. Login takes the same time whether or not the email exists.
- Access tokens are signed JWTs (HS256) carrying only the user ID. Staff roles are read from `pharma.staff_members` on every request, so a removed role takes effect at once.
- The API reads only published labels through `pharma_api`. Staff changes go through the database's `SECURITY DEFINER` workflow functions, which check the actor's role again.
- Turning history off stops new conversations and searches from being stored. Deleting the account removes all of the user's data. Active staff must be removed from the staff list before deleting their account.
- `database/backend_roles.sql` creates least-privilege roles for the API and staff logins. Run it as the migration owner and grant the roles to your service logins.

## Tests

The tests run against a real PostgreSQL database. The fixture **drops and rebuilds** the `app`, `pharma` and `pharma_api` schemas in it, imports the bundled snapshots and publishes them, so use an empty database made for testing.

```bash
createdb pharma_test
export PHARMA_TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/pharma_test
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

37 tests cover search ranking and misspellings, label details and safety excerpts, alternatives, accounts, every assistant status (including a mocked language model and its fallback), saved conversations, history settings, saved medicines and label-change notices, feedback ownership, and the staff review, publish and withdraw rules.

## Not built yet

- Password reset by email. The prototype says so on the reset tab.
- Pharmacy offers and drug-pair interactions return `unavailable` until verified data is loaded into `pharma.market_offers` and `pharma.curated_interactions`.
- The rate limiter keeps its counts in memory, per process. Use a shared store such as Redis before running several workers.
- Pharmacist and admin screens in the frontend. The staff API is ready for them.
