# Putting PharmaAssistant online

The page stays on GitHub Pages. Accounts, emailed codes, saved photos and the assistant need a server, which runs on [Render](https://render.com), with its database on [Neon](https://neon.com). Both have a free plan without a card (checked in December 2026).

## Steps

1. **Database.** Sign in to [Neon](https://console.neon.tech) and create a project in *AWS Europe (Frankfurt)*. Press **Connect** and copy the connection string.
2. **Email.** Render's free plan blocks the ports that Gmail needs, so a small script in your own Google account sends the email. Open [script.google.com](https://script.google.com/home/projects/create), paste [`deploy/google-mail.gs`](../deploy/google-mail.gs), then **Deploy > New deployment > Web app**, *Execute as: Me*, *Who has access: Anyone*. Put the address that ends with `/exec` in `MAIL_HOOK_URL` in [`render.yaml`](../render.yaml). It is no secret: the script sends only what the server named in it (`SERVER`) has waiting.
3. **Assistant.** Make a key at [Google AI Studio](https://aistudio.google.com/apikey).
4. **Server.** Open [Deploy to Render](https://render.com/deploy?repo=https://github.com/AbdulrahmanBASHEER/pharmaAssist_0) and sign in. It reads [`render.yaml`](../render.yaml) and asks for `DATABASE_URL`, `GEMINI_API_KEY` and `OWNER_EMAIL`. The first start fills the empty database. When Render gives the server another name than `pharmaassistant-ps`, change `SERVER` in the script and deploy a new version of it.
5. **Page.** Put the server's address in `own` in [`frontend/prototype/server.js`](../frontend/prototype/server.js) and publish the page again.

Make your account on the page with the `OWNER_EMAIL` address. When its email is confirmed it becomes a pharmacist account, which can review box photos.

## What to expect

- The free server stops after 15 minutes without visitors. The next visitor wakes it, which takes about a minute. The page works with its demo data until then, and says so on the sign-in form.
- The server has 512 MB of memory, so it does not run the box reader. The page reads the photo in the browser.
- Google sends up to 100 emails a day from a normal Gmail account.
- Google's free Gemini plan uses what is sent to it to improve its products.
- Pushing to `main` updates the server by itself.
- New snapshots in `data/openfda` do not reach a database that is already filled. Import them with `database/import_labels.py`; new files in `data/palestine` are loaded at start.

## Files

| File | What it does |
|---|---|
| `Dockerfile` | Builds the catalogue once and packs the server with it |
| `deploy/build_seed.sh` | Makes the ready database file during the build |
| `deploy/start.sh` | Fills an empty database, then starts the server |
| `.github/workflows/container.yml` | Builds and starts the same container with 512 MB and a tenth of a processor |
