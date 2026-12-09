# PharmaAssist

The PostgreSQL catalogue for the PharmaAssist frontend and backend. It includes the three supplied openFDA snapshots, validation and import tools, and a versioned review-to-publication workflow. The backend reads the catalogue and exposes its own HTTP API to the frontend.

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
| **Total** | **470** | **458** |

The 458 memberships refer to 452 distinct label versions and 451 stable label sets. The academic sample overlaps the pilot. One label set appears in two versions across the pilot and reference batches. `data/openfda/` keeps all nine original JSON files, including source responses and coverage reports. The importer checks the original SHA-256 values and reconciles normalized fields, IDs, and counts against the raw data. The FDA provides the Structured Product Labeling snapshot data. [openFDA SPL dataset](https://open.fda.gov/data/spl/) · [openFDA terms](https://open.fda.gov/terms/)

The initial import places all entries in the review queue. Use the internal preview to build against the reference batch in development. Public catalogue results become available after a pharmacist accepts a label version and an admin publishes it. The inputs provide US label text and identifiers. The curated alternatives, drug-pair interaction, and market offer tables start empty because those inputs require separate evidence.

## Frontend and design

- `frontend/website/`: the public landing page.
- `frontend/prototype/`: a clickable React prototype of the app (assistant, search, medication details, alternatives, sign-in, dashboard), in English and Arabic.
- `design/canvas/`: the source of the product design canvas (brand, design system, desktop, tablet and mobile screens).

Both frontends are static. Serve the repository root with `python -m http.server 8000` and open `http://localhost:8000/frontend/website/`. See [frontend/README.md](frontend/README.md) and [design/README.md](design/README.md).

- [Backend integration and review workflow](docs/backend-integration.md)
- [Requirements from the project report](docs/report-mapping.md)
- [Frontend](frontend/README.md)
- [Design](design/README.md)
