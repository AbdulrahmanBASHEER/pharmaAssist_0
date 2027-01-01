# PharmaAssist backend

The HTTP API behind the PharmaAssist frontend. It is a Python FastAPI service that reads the PostgreSQL catalogue in `database/`, answers medicine questions from approved label text, compares two medicines, lists pharmacy availability, understands Arabic medicine names, and keeps accounts (with password reset by email), conversations, search history, saved medicines and feedback.

```
frontend/prototype ──HTTP──▶ backend (FastAPI)
                                                 ├─ pharma_api.*  approved labels only (search, details, alternatives)
                                                 ├─ app.*         accounts, chats, history, saved medicines, feedback
                                                 └─ pharma.*      staff review and publication functions
```

## Run locally

You need Python 3.10 or newer and the catalogue database from the [root README](../README.md) (`init.sql`, then `import_labels.py`). `init.sql` also runs the backend's migrations: `004_app.sql` (accounts and history), `005_app_security.sql` (password resets, rate limits, translation cache), `006_curation.sql` (reviewed interactions and alternatives, pharmacy offers) `007_name_aliases.sql` (Arabic and regional medicine names) and `008_palestine.sql` (medicines in Palestine). On a database built before these existed, run the missing files in order with `psql -f`.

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
| `SITE_URL`, `OWNER_EMAIL`, `CLIENT_IP_HEADER`, `MAIL_HOOK_URL` | empty | For a public server ([docs/hosting.md](../docs/hosting.md)): where the page is, the account that becomes a pharmacist when its email is confirmed, the proxy header with the visitor's address, and an https address that sends the email |
| `ANSWER_CACHE_MINUTES` | `360` | How long the answer to a first question is kept in memory for the next person who asks the same. It saves waiting and free AI requests. `0` turns it off |
| `SETUP_TOKEN` | empty | Turns on `/prototype/setup.html`, which takes the Gemini key and the Gmail app password, tries them and writes them to `backend/.env`. It answers only to the same computer, with this token. A launcher sets a new one at every start; leave it empty on a public server |
| `GEMINI_API_KEY` | empty | Turns on answers by Google Gemini; nothing else is needed for it |
| `OPENAI_API_KEY` | empty | The same with another provider. Without it, answers quote the label |
| `OPENAI_MODEL`, `OPENAI_BASE_URL` | `gpt-4o-mini`, OpenAI | Any OpenAI-compatible chat completions endpoint. A Google Gemini address is asked in Gemini's own way, which takes the newer `AQ.` keys too |
| `OPENAI_MAX_TOKENS`, `OPENAI_REASONING_EFFORT` | `2500`, not sent | Limit on the answer plus a reasoning model's thinking. An answer cut off by the limit is dropped and the label is quoted instead |
| `OPENAI_FALLBACK_MODELS` | light Gemini models on Gemini, else none | Comma-separated models tried in order when the first is overloaded, slow (12 seconds) or out of quota. A model that failed is tried last for the next two minutes |
| `CORS_ORIGINS` | localhost:8000 | Comma-separated origins allowed to call the API from another host |
| `SERVE_FRONTEND` | `true` | Serve the app at `/prototype`, a page that opens it at `/`, and the first design at `/old/website/` and `/old/prototype/` |
| `WEB_LOOKUP`, `WEB_TIMEOUT_SECONDS` | `true`, `7` | Let the assistant look in openFDA, MedlinePlus and Wikipedia for what the data here does not have. They need no key |
| `CHAT_RATE_PER_MINUTE`, `AUTH_RATE_PER_MINUTE` | `20`, `10` | Per user or IP address |
| `RATE_LIMIT_STORE` | `memory` | `database` shares the limits between every worker through `app.rate_limits` |
| `APP_BASE_URL`, `RESET_TOKEN_MINUTES` | localhost:8000, `30` | Where reset links point, and how long they work |
| `CONFIRM_EMAIL`, `EMAIL_CODE_MINUTES` | `true`, `15` | A new account works after the code sent to its email is typed in, and how long the code lasts |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`, `SMTP_SSL` | empty, `587` | Mail server for account codes and reset emails. Empty host: the email is written to the server log |
| `TRANSLATION_PROVIDER`, `LIBRETRANSLATE_URL`, `LIBRETRANSLATE_API_KEY` | `auto`, empty | Machine translation of label text into Arabic (below) |
| `OFFER_MAX_AGE_DAYS` | `30` | Older pharmacy offers are hidden |
| `IMAGE_RECOGNIZER` | `auto` | What reads photos for search by photo: `auto` (the print on the box, with the box classifier beside it, once `requirements-photo.txt` is installed, else Tesseract), `ocr` (the print alone), `none`, or `package.module:Name` for your own model ([docs/photo-search.md](../docs/photo-search.md)) |
| `IMAGE_MAX_BYTES`, `IMAGE_RATE_PER_MINUTE` | 8 MB, `20` | Largest photo, and photos per minute per IP address |
| `PHOTO_MODEL_DIR`, `PHOTO_MIN_CONFIDENCE` | `models/box-classifier`, `0.5` | The trained box classifier's files, and how sure it must be  |

## API

All routes are under `/api`. Signed-in routes take `Authorization: Bearer <access_token>` from register or login. `medicine_id` is the stable SPL set ID; `label_id` is the label version.

| Route | What it does |
| --- | --- |
| `GET /health` | Service status, database status, assistant mode and published label count |
| `GET /medicines/search?q=&limit=` | Ranked search: exact name, normalized name, brand variant, ingredient, then similar names. Returns `level` 1–3, `approximate_only` and `did_you_mean`. Saved to history when signed in |
| `POST /medicines/search-by-image` | Search by photo: send a JPEG, PNG or WebP of the box as the body. Returns what was read, the best catalogue search (`query`) and its results; `503` when photo search is not set up ([docs/photo-search.md](../docs/photo-search.md)) |
| `POST /medicines/box-photos` | Keeps the photo of a box that was not known, with the name the person typed and their consent, for review |
| `GET /medicines/{medicine_id}` | The published label: attributes, sections, and a patient `summary` with uses, warnings and safety excerpts for pregnancy, children, older adults and chronic conditions. `404` when not published |
| `GET /medicines/{medicine_id}/alternatives` | Pharmacist-verified alternatives, plus other published products with the same active ingredients, marked unverified |
| `GET /medicines/{medicine_id}/offers` | Pharmacy availability: the latest report from each pharmacy in the last `OFFER_MAX_AGE_DAYS`, in stock first, then cheapest. `status` is `listed` or `none` |
| `GET /api/medicines/{id}/arabic` | Plain Arabic summary of the label's sections, written per active ingredient in `app/services/arabic_leaflets.py`; needs no translation service, holds no doses, not pharmacist-reviewed yet |
| `GET /api/medicines/suggest?q=` | Suggestions while typing, Arabic or English: names, needs (`الصداع`) and names that sound alike (`app/services/arabic_terms.py`) |
| `GET /medicines/{medicine_id}/translation?language=ar` | Machine translation of the label: the start of every section and all safety excerpts, or one whole section with `&field=warnings`; `503` when no translation provider is set |
| `GET /interactions?first=&second=` | Two-medicine check: pharmacist-reviewed records, shared active ingredients, and label passages that name the other medicine, its ingredient or its drug class. `status` is `reviewed`, `label_mentions` or `none_found` |
| `POST /chat` | The assistant (below) |
| `POST /auth/register` | Creates an account that waits for its email (`status: confirm_email`), or signs in at once with `CONFIRM_EMAIL=false` |
| `POST /auth/confirm-email`, `POST /auth/resend-code` | The six digits from the email turn the account on and return an access token; or send new ones |
| `POST /auth/login` | Signs in and returns an access token and the user; `403` and a new code when the email is not confirmed |
| `POST /auth/forgot-password` | Emails a reset link. Always answers `202` with the same text, so it never shows whether an account exists |
| `POST /auth/reset-password` | Sets a new password with the link's token, signs out every other session and returns a new access token |
| `GET`, `PATCH`, `DELETE /me`; `POST /me/password` | Profile, language, history and notification preferences, password change (returns a new token and signs out other sessions), account deletion (needs the password) |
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
| `POST`, `GET /staff/curation`; `POST /staff/curation/{id}/decision`; `DELETE /staff/curation/{kind}/{first}/{second}` | A pharmacist proposes a reviewed interaction (with severity) or a verified alternative, with an https evidence link; a different admin approves or rejects it, or removes a live one |
| `GET /staff/box-photos`, `…/{id}/image`; `POST …/{id}/approve`; `DELETE …/{id}` | Photos of boxes that were not known: staff look at them; a pharmacist teaches the box to the search, or deletes the photo |
| `POST`, `GET /staff/offers`; `DELETE /staff/offers/{id}` | Staff record a pharmacy's price or stock with the page where it was seen; admins remove any offer, pharmacists their own |

Errors use FastAPI's shape, `{"detail": "..."}`, with `401`, `403`, `404`, `409`, `422`, `429` (with `Retry-After`) and `503` when the database is unreachable.

## The assistant

`POST /api/chat` takes `message`, `language` (`en` or `ar`), and optionally `medicine_id`, `context_medicine_id`, `conversation_id` and `history`. It works in this order:

1. **Urgent messages first.** Overdose, poisoning or self-harm wording returns `urgent` with emergency, Poison Help (1-800-222-1222) and 988 contacts, and no medicine content.
2. **Find the medicine.** An explicit `medicine_id` wins. Otherwise the message is matched against approved names and ingredients. One clear product is answered. Several products with the same name return `needs_selection` with `candidates`, because the project report requires the person to pick their product before any explanation. Only similar names return `needs_confirmation`. A follow-up that names no medicine uses `context_medicine_id`, or the conversation's last medicine. Nothing found returns `no_match`.
3. **A named medicine: answer only from the label.** With a model key set, the model gets the label sections that fit the question first and then the rest of the label (never the dosing section), answers the question in plain language and cites them as `[1]`, `[2]`; only the sections it cites come back in `sources`. Without a key, or if every model fails, the answer quotes the label directly and `ai_busy` says so. `mode` is `llm` or `label_excerpt`.
4. **What the data here does not have: look it up.** A question about an illness, a symptom or a medicine we do not have, and the parts of a question our own source leaves open, are looked up in openFDA, MedlinePlus and Wikipedia (`services/research.py`). The answer quotes or summarises what was found with a numbered source for each part, has `mode: web`, and says that no pharmacist reviewed it. With a model key the model chooses what to look up and writes the answer from those sources only; without one the sources are quoted. Amounts are left out. Only the name of the medicine or the topic is sent, never the message. Answers are kept for a day, and a site that asks for a pause (429) gets one.
5. **Medical questions only.** Anything else gets a polite refusal. Greetings get a short reply.
6. **Safety rules.** It never gives a personal dose, diagnosis or prescription, never presents a same-ingredient product as a substitute, and always ends with the advice to confirm with a pharmacist or doctor.

The response carries `status`, `text`, `confidence`, `medicine`, `candidates`, `warnings`, `sources` (with label version, source URL and effective date), `follow_up` suggestions, `detected` groups and intents, and a `disclaimer`. Guests are never stored; the browser sends recent turns in `history`. Signed-in users with history on get `conversation_id` and `message_id` back.

Two-medicine questions ("Can I take Advil with warfarin?", "هل آخذ بنادول مع بروفين؟") are compared with the interaction check below. When a name matches several products, the answer is `needs_selection` with `pair_medicine_id` set to the medicine already identified; the client sends the picked product as `medicine_id` and `pair_medicine_id` as `with_medicine_id`. The response's `interaction` field holds the full check.

The labels are US openFDA text in English. Arabic answers put Arabic headings and guidance around the label text. With a translation provider set, the quoted passages are machine-translated (`translated: true`, marked in the text); with a language model set, the model writes the whole answer in Arabic.

## Two-medicine check

`GET /api/interactions` and the assistant use the same check:

1. **Pharmacist-reviewed records.** Pairs a pharmacist proposed and a different admin approved (`pharma.curated_interactions`), with severity, summary and evidence. They stay tied to the label versions that were reviewed, so a new label version needs a new review.
2. **Shared active ingredients.** Two products with the same ingredient are flagged, with the labels' own "other products containing…" warnings.
3. **Label passages.** Both labels' warning and interaction sections are searched for the other medicine's ingredient or brand name, and for the drug classes labels use instead of names (NSAIDs, blood thinners, MAO inhibitors, SSRIs, diuretics and others in `services/interactions.py`).

Each passage comes with its label, section and source link. `none_found` says plainly that nothing found does not mean the pair is safe.

## Accounts

`POST /api/auth/register` makes an account that waits. A six-digit code goes to its email, and `POST /api/auth/confirm-email` turns it on and signs in. A code lasts 15 minutes and stops after five wrong tries; only a keyed hash of it is stored. `POST /api/auth/resend-code` sends another. Signing in before that answers 403 and sends a new code. An address that was never confirmed can be registered again, so nobody can hold someone else's address, and unconfirmed accounts are removed after two days. Accounts made before this was added, and those made with `app.cli create-user`, are valid.

Tables that were added later (`012_accounts_and_photos.sql`) are created when the app starts (`services/schema.py`). If the API's login may not create tables, run that file once as the owner, and `database/backend_roles.sql` after it.

## Pharmacy offers

Offers are reports entered by staff through `POST /api/staff/offers` or `python -m app.cli import-offers --file offers.csv --by pharmacist@example.com`, each with the https page where the price or stock was seen. Nothing is invented: a medicine with no recent report shows "No pharmacy has reported this medicine". The CSV needs `medicine_id`, `pharmacy_name` and `source_url`, and can add `city`, `country_code`, `availability`, `price`, `currency` and `observed_at`. Reviewed pairs can be loaded the same way with `propose-curation` (columns `kind`, `first_medicine_id`, `second_medicine_id`, `severity`, `statement`, `evidence_url`); an admin still approves each one. These commands use `DATABASE_URL`, so run them with a login that may call the staff functions.

## Arabic names and translation

US labels only use US names, so `بروفين`, `باراسيتامول`, `paracetamol` or `Panadol` would find nothing. `pharma.name_aliases` (`007_name_aliases.sql`) maps 185 Arabic names, international names and regional brands to the catalogue's ingredients. Search and the assistant normalise Arabic letter forms, strip the article and allow small spelling slips, then search in English; the search response says what it did in `interpreted_as`. The names were written for this project from common pharmacy spellings: a pharmacist should check and extend the table.

Brands sold in Palestine are in `data/palestine/brands.csv`: 159 names from studies of the Palestinian market, each with its ingredient, its source and, where known, its company. When no label here has the ingredient, the reply is a plain "we know this medicine" with its general group.

A name that is misspelled or split (`امكسي كيير`, `amoxi cer`) is read as the nearest trade name when only one is close, and the answer says so; otherwise the nearest names are offered. `data/ordinary_words` lists common Arabic and English words that look or sound like a medicine (`السرطان` like losartan, `فرنسا` like efavirenz), so only an exact name counts for those. A name we know but have no label for is never read as a similar one (إسيتالوبرام is not سيتالوبرام).

`palestine.py` loads and reads the `palestine` schema (`008_palestine.sql`, `009_leaflets.sql`, `010_notices.sql`). When the app starts it compares the files in `data/palestine` with the last load and fills the tables again if they changed; `python -m app.cli load-palestine` does the same by hand, which is needed when the API's login may not create tables. `GET /api/local/medicines?q=` searches by trade name (an Arabic spelling by its sound), ingredient or formulary name, and `GET /api/medicines/{id}/local` gives the same for a label's ingredients: the formulary's facts with page numbers (or the companies' leaflets, the US label of the same ingredient or the ministry's register for a medicine it does not have: `basis`), the ministry's recalls and warnings (`notices`), whether it is a controlled medicine, links to the leaflets, products, study findings and sources. The assistant explains a medicine that has no US label from the same facts, and says who makes a medicine (`مين بصنع أوجمين`) and whether the ministry recalled it (`هل تم سحب بارامول`), with `mode: palestine`. No price and no dose is stored. `medicine_keys.py` gives one key to one set of active ingredients, so a combination is never listed as one of its parts. See [docs/medicines-in-palestine.md](../docs/medicines-in-palestine.md) for the sources and limits.

In Arabic, a label page opens with a short summary. For 99 ingredients it was written by hand (`arabic_leaflets.py`). For the rest `label_terms.py` compares the label's own sections with the terms in `data/palestine/terms.csv` and lists their Arabic names, for example the side effects the label gives first. It translates no sentence and leaves doses out, and where it finds nothing it sends the person to the English text.

For the label text itself, set a translation provider. LibreTranslate is free and runs on your own server (`docker run -p 5000:5000 libretranslate/libretranslate`, then `LIBRETRANSLATE_URL=http://localhost:5000`); `TRANSLATION_PROVIDER=llm` uses the configured model instead. Long sections are split into pieces, translated a few at a time, and finished pieces are kept if a later one fails. `GET /interactions?...&language=ar` translates the label passages too. Translations are cached in `app.translations`, so each passage is translated once. The English label is always the reference.

## Password reset

`forgot-password` stores only a SHA-256 hash of a random token, valid once for `RESET_TOKEN_MINUTES`; asking again cancels the older link. The email (English or Arabic, by the account's language) links to `/prototype/#reset?token=…`; the token stays in the address fragment, so it never reaches server logs. Resetting or changing the password bumps the account's token version, which ends every session signed in before. Requests are limited per IP address and per email address.

## Security and privacy

- Passwords are hashed with scrypt and a random salt. Login takes the same time whether or not the email exists.
- Rate-limit hits are committed on their own connection, so failed logins count even though their request is rolled back.
- Access tokens are signed JWTs (HS256) carrying only the user ID. Staff roles are read from `pharma.staff_members` on every request, so a removed role takes effect at once.
- The API reads only published labels through `pharma_api`. Staff changes go through the database's `SECURITY DEFINER` workflow functions, which check the actor's role again.
- Turning history off stops new conversations and searches from being stored. Deleting the account removes all of the user's data. Active staff must be removed from the staff list before deleting their account.
- A photo of a box is kept only when the person agreed to it, without the place and time in it, and is deleted with their account.
- With a language model set up, the question and the last messages of the conversation go to its provider. The privacy page says so.
- Every API answer carries security headers and an `X-Request-ID`. An unexpected error shows only that reference, and the reason is in the log under it. Answers of the published catalogue may be kept for five minutes; everything else is `no-store`.
- `database/backend_roles.sql` creates least-privilege roles for the API and staff logins. Run it as the migration owner and grant the roles to your service logins.

## Tests

The tests run against a real PostgreSQL database. The fixture **drops and rebuilds** the `app`, `pharma` and `pharma_api` schemas in it, imports the bundled snapshots and publishes them, so use an empty database made for testing.

```bash
createdb pharma_test
export PHARMA_TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/pharma_test
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

238 tests cover search ranking and misspellings, search by photo (stand-in models, an Arabic box, the box classifier with OCR fallback, the names file for the 150 dataset packs, which medicine the lines of print name, and the real reader when installed; the 5 ONNX classifier tests need `requirements-photo.txt`), Arabic and regional names, label details and safety excerpts, alternatives, accounts, email confirmation, password reset (including real SMTP delivery to a local test server), photos of boxes that were not known and what is learned from them, session invalidation, every assistant status (including a mocked language model and its fallback), two-medicine checks, machine translation and its cache, saved conversations, history settings, saved medicines and label-change notices, feedback ownership, pharmacy offers, the Palestinian database, the products on the Israeli list, the shared rate limiter, and the staff review, publish, withdraw and curation rules.

## Still needs real-world input

- Pharmacy offers and reviewed interactions are empty until pharmacies and pharmacists enter them. The routes, rules and imports are ready.
- Account codes and reset emails need a mail server (`SMTP_HOST`); until then the code or link is in the server log. When `APP_BASE_URL` is this computer and an email cannot go out, the code is written there too, so a demo works without internet.
- Arabic translation of label text needs LibreTranslate or a language model.
- Search by photo needs `pip install -r requirements-photo.txt` to read boxes well; until then the server uses Tesseract, and without that the page reads the photo in the browser ([docs/photo-search.md](../docs/photo-search.md)). It was measured on changed pictures and drawn boxes, not yet on real phone photos of boxes bought here. Arabic and Hebrew print is not read.
- Pharmacist and admin screens in the frontend, left out on purpose for now. Their work goes through `/docs` or the CLI.
