# PharmaAssist

The PharmaAssist graduation project: a PostgreSQL medicine catalogue, a FastAPI backend, and the web frontend. The catalogue includes three supplied openFDA snapshots and four with medicines used in Palestine, validation and import tools, and a versioned review-to-publication workflow. The backend reads the catalogue and exposes the HTTP API the frontend uses.

| Folder | What it is |
| --- | --- |
| `database/` | Schema, migrations, importer and checks for the catalogue |
| `backend/` | The API: search, label details, alternatives, the assistant, accounts, history, saved medicines, feedback, staff review |
| `frontend/` | The React app, and the first design in `old/` |
| `design/` | The product design canvas and the brand canvas |
| `brand/` | The brand identity: logos, app icon, favicons, icons, design tokens and component styles |

## Run locally

Install PostgreSQL 17 with `psql`, `pg_trgm`, and `fuzzystrmatch`, and Python 3.10 or newer. Create an empty database owned by your migration account. Set `DATABASE_URL` to that database's PostgreSQL connection string in your terminal. In PowerShell, use `$env:DATABASE_URL = '<your connection string>'`. In Bash or Zsh, use `export DATABASE_URL='<your connection string>'`.

From the repository root:

```powershell
python -m venv .venv
& ./.venv/Scripts/python.exe -m pip install -r database/requirements.txt
psql -X -f database/init.sql "$env:DATABASE_URL"
& ./.venv/Scripts/python.exe database/import_labels.py
psql -X -f database/verify.sql "$env:DATABASE_URL"
```

On macOS or Linux, use `.venv/bin/python` in place of `& ./.venv/Scripts/python.exe`, and `"$DATABASE_URL"` for the `psql` connection argument.

`python database/import_labels.py --check-only` validates the files offline using the standard library. `--data-dir` accepts one openFDA snapshot in the same format or a directory of snapshots. Initialization and import can be rerun. The importer validates every input first, then stores the snapshots in one database transaction. `verify.sql` checks the exact bundled baseline before additional batches are imported.

## Catalogue contents

| Supplied snapshot | Rows downloaded | Normalized memberships |
| --- | ---: | ---: |
| US Reference Catalogue | 408 | 400 |
| openFDA Pilot | 56 | 52 |
| Academic Review Sample | 6 | 6 |
| Medicines Used in Palestine | 142 | 142 |
| More Medicines Used in Palestine, parts 1 and 2 | 479 | 479 |
| Medicines on the Israeli Price List | 242 | 242 |
| **Total** | **1,333** | **1,321** |

The 1,321 memberships refer to 1,314 distinct label versions and 1,313 stable label sets. The academic sample overlaps the pilot. One label set appears in two versions across the pilot and reference batches. `data/openfda/` keeps all twenty-one JSON files, including source responses and coverage reports. The importer checks the original SHA-256 values and reconciles normalized fields, IDs, and counts against the raw data. The FDA provides the Structured Product Labeling snapshot data. [openFDA SPL dataset](https://open.fda.gov/data/spl/) · [openFDA terms](https://open.fda.gov/terms/)

The fourth snapshot was fetched on 28 December 2026: up to three oral labels for each of 49 ingredients that are common in Palestine and were missing here. The fifth and sixth, fetched on 29 December 2026, hold one label for each of 479 more ingredients in the Ministry of Health lists, the national formulary or the local companies' leaflets. The seventh, fetched on 31 December 2026, holds one label for each of 242 more ingredients on the Israeli Ministry of Health's list. `database/make_snapshot.py` builds a snapshot folder from saved openFDA responses. When the app starts, it adds snapshots that a demo database built with `dev-publish` does not have yet (`BUNDLED_UPDATES=false` turns this off). A database whose labels a pharmacist reviews is left alone.

The `palestine` part of the database holds what Palestinian sources publish: 360 medicines from the national formulary (uses, who should not take them, cautions, side effects and interactions, each with its page), 3,545 products from the Ministry of Health, its recalls, warnings and controlled medicines, facts from 158 leaflets of companies in Palestine with links to the leaflets, and findings of Palestinian university studies. Beside them, and marked as such, are 1,291 products that only the Israeli Ministry of Health lists. The files are in `data/palestine` and `data/israel`, and the app loads them at start. See [docs/medicines-in-palestine.md](docs/medicines-in-palestine.md).

The initial import places all entries in the review queue. Use the internal preview to build against the reference batch in development. Public catalogue results become available after a pharmacist accepts a label version and an admin publishes it. The inputs provide US label text and identifiers. The curated alternatives, drug-pair interaction, and market offer tables start empty because those inputs require separate evidence.

## Backend

`backend/` is a Python FastAPI service. It searches and serves published labels (including by Arabic and regional names, and from a photo of the box: [docs/photo-search.md](docs/photo-search.md), with a classifier trained in [model/](model/)), runs the assistant (answers grounded in numbered label excerpts, with an optional language model and translation), compares two medicines, lists pharmacy availability, and keeps accounts with password reset by email, conversations, search history, saved medicines with label-change notices, and feedback. Pharmacists review labels, interactions and alternatives, and admins publish them, through its staff routes. It also serves the frontend, so one command runs the whole app:

```bash
cd backend
python -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
cp .env.example .env    # set DATABASE_URL and JWT_SECRET
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Then open http://localhost:8000/prototype/. Setup, publishing labels, the API routes, the assistant's rules and the tests are in [backend/README.md](backend/README.md).

## Frontend and design

- `frontend/prototype/`: the app (home, assistant, search by name or by photo of the box, medication details, alternatives, sign-in, dashboard, account settings), in Arabic and English.
- `frontend/website/`: sends visitors of `/` to the app's home page.
- `frontend/old/`: the first design of December 2026, kept whole. The backend serves it at `/old/website/` and `/old/prototype/`.
- `design/canvas/`: the source of the product design canvas (design system, desktop, tablet and mobile screens).
- `brand/`: the brand identity, its guidelines and every asset; `design/brand-canvas/` is the source of the brand canvas. See [brand/README.md](brand/README.md).

Both frontends are static files. The backend serves them at `/` and `/prototype/`, and the prototype then uses the live API. Without the backend, serve the repository root with `python -m http.server 8000` and open `http://localhost:8000/frontend/prototype/`; the app then uses its saved copy of the Palestinian data. See [frontend/README.md](frontend/README.md) and [design/README.md](design/README.md).

- [Backend](backend/README.md)
- [Database integration and review workflow](docs/backend-integration.md)
- [Requirements from the project report](docs/report-mapping.md)
- [Frontend](frontend/README.md)
- [Design](design/README.md)
- [Brand identity](brand/README.md)
