# PharmaAssist frontend

Two static frontends. Neither needs a build step.

| Folder | What it is |
| --- | --- |
| `website/` | The public landing page: what PharmaAssist does, the safety limits, the data sources, accounts and common questions. |
| `prototype/` | A clickable React prototype of the app: AI assistant workspace, medication search, medication details, alternatives comparison, sign-in and the user dashboard. English and Arabic (right to left), light and dark. |

The website's buttons open the prototype.

## Run locally

From the repository root:

```bash
python -m http.server 8000
```

Then open:

- http://localhost:8000/frontend/website/
- http://localhost:8000/frontend/prototype/

Use a local server rather than opening the files directly, because the website loads its scripts as ES modules.

## Publish with GitHub Pages

In the repository settings, open **Pages**, choose **Deploy from a branch**, pick `main` and the `/ (root)` folder, and save. The pages are then served at `https://<user>.github.io/pharmaAssist_0/frontend/website/` and `.../frontend/prototype/`.

## Prototype notes

- One file, `prototype/index.html`. It uses React 18 and `htm` from public CDNs (cdnjs and jsdelivr), so it needs an internet connection.
- All medication data in the prototype is demonstration data written into the file. It is not connected to the PostgreSQL catalogue yet; see `docs/backend-integration.md` for the API the backend will expose.
- The search runs the five levels from the project report: exact name, spelling correction, active ingredient, possible alternatives, then an AI explanation.
- The assistant detects pregnancy, children, older adults and chronic conditions in a question and shows the matching warnings. It refuses personal dosing questions.
- Pharmacist and admin screens are left out for now and will be added later.

## Website notes

- `website/assets/` holds the CSS and JavaScript the page loads, taken from the TasteSkill design kit.
- Fonts: Inter and IBM Plex Sans Arabic from Google Fonts.
