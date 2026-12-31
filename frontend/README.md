# PharmaAssist frontend

Static files. Nothing needs a build step.

| Folder | What it is |
| --- | --- |
| `prototype/` | The app: home, assistant, medication search by name or photo, medication details, alternatives, sign-in, the user dashboard and account settings. Arabic (right to left) and English, light and dark. |
| `website/` | One page that sends `/` to the app's home page. |
| `old/` | The first design (December 2026): its `website/` and `prototype/`, unchanged. The branch `archive/v3-first-app-design` holds the last commit that used it. |

In `prototype/`:

| File | What it holds |
| --- | --- |
| `index.html` | The whole app |
| `research.js` | The assistant of the public demo: it reads a question, looks in the Palestinian data, then in openFDA and Wikipedia. The same rules as `backend/app/services/research.py` |
| `k/psdb.json` | The Palestinian data and the assistant's rules for the demo. Written by `database/palestine/build_demo.py`: run it after either changes |
| `k/local.json`, `b/`, `k/` | Pictures of the packs, and where each one comes from |
| `journey.html`, `m/` | A pill's journey: from the pharmacy shelf through the body, drawn with WebGL 2 while the page scrolls. Arabic and English (`?lang=`). The app opens it first, once in a visit, when its address has no page (`#search`); its end leads to the home page. `mix.html` is its old address |
| `review.html` | Where a pharmacist checks the photos of boxes that were not known |
| `photo.js`, `photo/` | Reads medicine boxes in the browser ([docs/photo-search.md](../docs/photo-search.md)) |
| `i/`, `p/` | Icons and photographs |

## Run locally

With the backend running (see [backend/README.md](../backend/README.md)), open http://localhost:8000/ and http://localhost:8000/prototype/. The prototype then uses the live API.

Without the backend, from the repository root:

```bash
python -m http.server 8000
```

Then open:

- http://localhost:8000/frontend/prototype/?demo

Use a local server rather than opening the file directly, because the app loads its data files.

## Publish with GitHub Pages

In the repository settings, open **Pages**, choose **Deploy from a branch**, pick `main` and the `/ (root)` folder, and save. The pages are then served at `https://<user>.github.io/pharmaAssist_0/frontend/prototype/`.

## Prototype notes

- The app is `prototype/index.html`. It uses React 18 and `htm` from public CDNs (cdnjs and jsdelivr), so it needs an internet connection.
- **Live mode.** On load the prototype calls `/api/health`. When the backend answers, search, medication details, alternatives, the assistant, sign-in and sign-up, saved conversations, saved medicines, notifications and search history all use the API, and the banner says the data is live. The access token is kept in `localStorage`.
- `prototype/server.js` says which server the public page uses. To try a local page with a server on another port, open `http://localhost:…/index.html?api=http://localhost:8000` and add that page's origin to the backend's `CORS_ORIGINS`. The public page ignores `?api`, because it would send the visitor's sign-in there.
- **Demo mode.** When no API answers, or with `?demo` in the address, the app searches all products of the Palestinian data in `k/psdb.json`, and the medicine pages use the sample labels written into the file. The assistant looks up in openFDA and Wikipedia what the data does not have, and answers medical questions only. Only the name of the medicine or the topic is sent to them.
- When no name fits a search, the page offers the nearest names on the Palestinian lists.
- In live mode, a name shared by several products makes the assistant list them and ask which one is on the pack before it explains anything. Two-medicine questions ("Can I take Advil with warfarin?") ask for each product in turn, then compare the two labels.
- Medication pages show pharmacy availability reported by staff and a "Check with another medicine" box. In Arabic, a button shows a machine translation of the label when the backend has a translation provider.
- Search understands Arabic names and regional brands (`بنادول`, `بروفين`, `Panadol`) and says which English name it searched.
- "Reset password" emails a link that opens `#reset?token=…`, where the person picks a new password. Account settings can change the password too; both sign out other devices.
- The search runs the five levels from the project report: exact name, spelling correction, active ingredient, possible alternatives, then an AI explanation.
- The assistant detects pregnancy, children, older adults and chronic conditions in a question and shows the matching warnings. It refuses personal dosing questions, and urgent messages get emergency contacts instead of medicine content.
- Pharmacist and admin screens are left out for now and will be added later.
- Arabic covers every page. Texts are written once in English and `L()` in `prototype/index.html` looks each one up in the `AR` table when it is drawn, so a new text needs one new line there. Product and company names stay as printed on the box. In Arabic a medicine page opens on the backend's plain Arabic summary; the full machine translation (when the backend has a provider) and the English label are one tap away.

