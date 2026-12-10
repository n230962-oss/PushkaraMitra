# Pushkara Mitra (పుష్కర మిత్ర · पुष्कर मित्र) — hackathon prototype

Flask + SQLite + offline-capable PWA for reporting public problems (roads, lights, water, sanitation…),
with optional YOLO photo verification, duplicate-location warnings, priority suggestions, a staff dashboard and a live map.

## 1. Windows setup

```powershell
python -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env      # then open .env and set CW_ADMIN_PASSWORD
python app.py
```

Open `http://127.0.0.1:5000`. `civicwatch.db (file name kept so existing data still works)` and the `uploads/` folder are created automatically.
To try it from a phone on the same Wi-Fi, set `CW_HOST=0.0.0.0` in `.env` (see HTTPS note in section 6).

## 2. Staff (authority) login

- The **Authority dashboard** needs a password. Set `CW_ADMIN_PASSWORD` in `.env`.
- If you don't, a random password is printed in the terminal every time the app starts.
- Set `CW_SECRET_KEY` (any long random text) to stay signed in across restarts.
- Only signed-in staff can see complaint descriptions, reporter type, AI output and uploaded photos, or change a status.
  Everyone else gets a limited public view (id, category, place, status, department, priority).
- Every status change is logged (shown to citizens as a timeline on the Track page).

## 2b. Languages and voice assistant

- The whole site is available in **తెలుగు, हिन्दी and English**. First-time visitors see a big language-choice screen (with a 🔊 button that says the language name aloud); the switcher stays in the header. The choice is remembered on the device.
- Wording is deliberately simple and conversational. All text lives in `static/i18n.js` (one block per language) - edit it to change any word. Backend values (categories, statuses) stay in English in the database; only the display is translated.
- **Voice assistant** (yellow 🎤 button, bottom-right) - for people who cannot read well:
  - It **talks**: reads instructions, results and whole pages aloud (🔊 next to each page heading).
  - It **listens**: say *"tell a problem" / "check my complaint" / "show map"* (or the Hindi/Telugu equivalent) to move around.
  - **Fill the form by voice**: it asks the problem type, what happened, the place, whether to take GPS, and whether to send - then reads out the complaint number.
  - 🎤 buttons beside the description, place and complaint-number boxes let people dictate instead of typing.
- Voice uses the browser's built-in speech tools (no keys, no cost). Limits you should know about:
  - **Listening** works in **Chrome / Edge** (Android Chrome is best), needs **internet** and **HTTPS or localhost** (see section 7), and the person must allow the microphone.
  - **Talking** needs a voice for that language on the phone. Most Android phones have Hindi and Telugu voices; some Windows PCs have no Telugu voice (install it in Windows Settings > Time & language > Speech). If missing, the helper says so and the text stays on screen.
  - Speech recognition of Telugu place names and accents is imperfect - always let the person check the filled form before pressing Send.
  - Photos cannot be added by voice.

## 3. AI model (optional)

`ai_verification.verify_image()` runs on every submitted photo. Real YOLO inference happens only when
`CW_MODEL_PATH` points to a trained `.pt` file; otherwise the app says `review_required` and never invents results.
It also compares detected classes with the chosen category (`matches_category`).

**A trained model needs labelled photos; no code can replace that.** The toolchain below gets you there faster:

1. **Collect photos.** Let staff handle real complaints. On the Authority dashboard click **Export photos for AI training**:
   you get a ZIP of photos from complaints a human has confirmed (Verified or later) plus `manifest.csv`.
   Check for faces / personal data before sharing or labelling them. Add photos from other sources too.
2. **Label boxes** around each issue using a free tool (Roboflow, CVAT, LabelImg) and export in **YOLO** format
   (one `.txt` per image). Class order must be: `0 pothole, 1 garbage, 2 waterlogging, 3 damaged_streetlight, 4 damaged_public_facility`.
3. **Prepare and check** (standard library only):
   ```powershell
   python prepare_dataset.py split --src C:\path\to\labelled_folder   # creates dataset/data.yaml and the train/val split
   python prepare_dataset.py check                                       # finds broken labels, counts boxes per class
   ```
   Aim for at least ~100-300 boxes per class; `check` warns you when a class has too few.
4. **Train:**
   ```powershell
   pip install ultralytics opencv-python
   python train_model.py --data dataset/data.yaml --epochs 60 --imgsz 640
   ```
   Training prints the `CW_MODEL_PATH=...` line to paste into `.env`. Restart the app; `/api/health` then reports `ai_model_configured: true`.

Test on held-out photos before claiming AI verification works. Detection does not prove a photo is recent, authentic or taken
at the claimed place; staff must verify. The example classes cover 5 of the 9 complaint categories.

## 4. Demo data

```powershell
python app.py --seed 500        # add 500 clearly marked fictional complaints
python app.py --clear-demo      # remove all demo complaints again
```

## 5. API

| Endpoint | Who | Notes |
|---|---|---|
| `GET /api/health` | all | backend / model status |
| `GET /api/complaints?page&per_page&q&status` | all (staff get full rows) | paginated, `per_page` max 100, server-side search |
| `POST /api/complaints` | all | multipart: `category`, `description`, optional `photo`, `location`, `latitude`+`longitude`, `reporter_type`, `client_ref` |
| `GET /api/complaints/<id>` | all (staff get full row) | includes status history |
| `PATCH /api/complaints/<id>/status` | staff | JSON `{"status": "..."}` |
| `GET /api/stats` | all | totals, status/category/priority counts |
| `GET /api/map-points` | all | up to 2000 newest complaints with GPS (no descriptions/photos) |
| `POST /api/admin/login`, `/logout`, `GET /api/admin/me` | — | staff session |
| `GET /api/admin/export-photos` | staff | ZIP of staff-confirmed photos + manifest for AI training |
| `GET /uploads/<file>` | staff | photos may show people, so they are private |

## 6. How it behaves (and limits)

- **Photos** are verified as real JPG/PNG/WEBP images, resized to max 2000 px, saved without EXIF/GPS metadata and renamed to the complaint ID.
- **Offline**: reports are queued in the browser (IndexedDB) and uploaded when the connection returns. Each queued report carries a unique
  `client_ref`, so a retry can never create a duplicate. Rejected reports (e.g. invalid photo) stay in the queue with the reason and a *Discard* button.
  Clearing site data before sync loses pending reports.
- **Duplicates**: same category, within 100 m, and not already Resolved/Closed → flagged as "possible duplicate" (nothing is merged or deleted).
- **Priority** is a simple keyword/category rule, not a trained model.
- **Rate limits**: 60 submissions / 10 min and 8 login attempts / 5 min per IP (in memory, per process).
- **Map**: uses Leaflet (street map) when it can be loaded. Tiles always need internet. If Leaflet or the internet is unavailable the page automatically shows a simple built-in plot of the complaints (click a marker for details), so it is never blank. Run `python fetch_vendor.py` once while online to keep Leaflet on your own server instead of a CDN.
- **GPS and the installable app need HTTPS** (or `localhost`) - see section 7.
- SQLite is fine for a prototype; use PostgreSQL/MySQL and a production server (e.g. `waitress`) for heavy multi-user traffic.
- Not implemented: SMS/push notifications, per-officer accounts/roles, CSRF tokens beyond SameSite cookies.
- This is a prototype, **not** an official emergency channel.

## 7. HTTPS, phones and installing the app

Browsers only allow **GPS** and **service workers / "Install app"** on `https://` pages or `localhost`. On plain `http://192.168.x.x`
from a phone, reports still work but GPS and offline mode will not. Pick one option:

| Option | Command | GPS | Install / offline mode | Best for |
|---|---|---|---|---|
| Laptop only | `python app.py` -> `http://localhost:5000` | yes | yes | solo testing |
| Quick HTTPS on Wi-Fi | `pip install cryptography`, set `CW_HOST=0.0.0.0`, run `python app.py --https` | yes (after accepting the certificate warning) | **no** (browsers refuse service workers on untrusted certificates) | quick phone GPS test |
| Trusted local certificate | install [mkcert](https://github.com/FiloSottile/mkcert), `mkcert -install`, `mkcert localhost 192.168.1.50` (your PC's IP), then `python app.py --cert localhost+1.pem --key localhost+1-key.pem` (the phone must also trust mkcert's root certificate) | yes | yes | team demo on your own network |
| Public HTTPS tunnel | run `python app.py`, then `ngrok http 5000` or `cloudflared tunnel --url http://localhost:5000`; set `CW_BEHIND_PROXY=1` and `CW_HTTPS=1` in `.env` | yes | yes (real certificate) | demo to judges / any phone |

For a real deployment use a proper host with a real certificate (or a reverse proxy such as nginx/Caddy), `CW_BEHIND_PROXY=1`, `CW_HTTPS=1`,
and a production server (`waitress`) instead of the built-in one.

Note: complaint numbers now start with `PM-` (older `CW-` numbers still work). Environment variables keep the `CW_` prefix.

## 8. Files

`app.py` backend · `ai_verification.py` YOLO hook · `duplicate_detection.py` · `train_model.py` · `prepare_dataset.py` · `fetch_vendor.py` ·
`templates/index.html` · `static/` (`style.css`, `app.js`, `i18n.js`, `voice.js`, `maps.js`, `sw.js`, `manifest.json`, `icons/`)
