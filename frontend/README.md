# PharmaAssist frontend

Two static frontends. Neither needs a build step.

| Folder | What it is |
| --- | --- |
| `website/` | The public landing page: what PharmaAssist does, the safety limits, the data sources, accounts and common questions. |
| `prototype/` | A clickable React prototype of the app: AI assistant workspace, medication search, medication details, alternatives comparison, sign-in, the user dashboard and account settings. English and Arabic (right to left), light and dark. |

The website's buttons open the prototype.

## Run locally

With the backend running (see [backend/README.md](../backend/README.md)), open http://localhost:8000/ and http://localhost:8000/prototype/. The prototype then uses the live API.

Without the backend, from the repository root:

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
- **Live mode.** On load the prototype calls `/api/health`. When the backend answers, search, medication details, alternatives, the assistant, sign-in and sign-up, saved conversations, saved medicines, notifications and search history all use the API, and the banner says the data is live. The access token is kept in `localStorage`.
- To use an API on another host, open `prototype/index.html?api=http://localhost:8000` and add that page's origin to the backend's `CORS_ORIGINS`.
- **Demo mode.** When no API answers, or with `?demo` in the address, the prototype uses the demonstration data written into the file, which is illustrative and unverified.
- In live mode, a name shared by several products makes the assistant list them and ask which one is on the pack before it explains anything. Two-medicine questions ("Can I take Advil with warfarin?") ask for each product in turn, then compare the two labels.
- Medication pages show pharmacy availability reported by staff and a "Check with another medicine" box. In Arabic, a button shows a machine translation of the label when the backend has a translation provider.
- Search understands Arabic names and regional brands (`بنادول`, `بروفين`, `Panadol`) and says which English name it searched.
- "Reset password" emails a link that opens `#reset?token=…`, where the person picks a new password. Account settings can change the password too; both sign out other devices.
- The search runs the five levels from the project report: exact name, spelling correction, active ingredient, possible alternatives, then an AI explanation.
- The assistant detects pregnancy, children, older adults and chronic conditions in a question and shows the matching warnings. It refuses personal dosing questions, and urgent messages get emergency contacts instead of medicine content.
- Pharmacist and admin screens are left out for now and will be added later.
- Arabic covers every page. Texts are written once in English and `L()` in `prototype/index.html` looks each one up in the `AR` table when it is drawn, so a new text needs one new line there. Product and company names stay as printed on the box. In Arabic a medicine page opens on the backend's plain Arabic summary; the full machine translation (when the backend has a provider) and the English label are one tap away.

## Website notes

- `website/assets/` holds the CSS and JavaScript the page loads, taken from the TasteSkill design kit.
- Fonts: Instrument Sans, IBM Plex Sans Arabic and IBM Plex Mono from Google Fonts, as the brand identity sets them (see `brand/README.md`).
