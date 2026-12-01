# PhantomSplat: deployment guide

PhantomSplat is a conversational spatial-intelligence app over 3D Gaussian Splatting scenes.
**The LLM interprets. The geometry engine calculates. The viewer visualises.**

```
Browser (Vercel, React + Three.js + Spark)
   |  1. API calls (JSON)                        2. scene files, direct, via short-lived signed links
   v                                                              |
FastAPI backend (Render) ------ list / sign / read small JSON ----> Backblaze B2 (private bucket)
   |  3. interpret + explain
   v
LLM provider (OpenAI-compatible API)
```

* The browser downloads the large splat (`3dgs_compressed.ply`, 30-80 MB) **straight from B2** through an expiring URL. It never passes through the API.
* The API downloads only the two small JSON files per scene (`labels.json`, `structure.json`, well under 1 MB) that the geometry engine needs, and caches them on local disk. A Render restart empties that cache; it is refilled on the next query.
* B2 credentials and the LLM key exist only in the backend's environment. The bucket is private; nothing in it is public.

Contents: [Repository layout](#repository-layout) · [Environment variables](#environment-variables) · [Local setup](#local-setup) · [Backblaze B2](#backblaze-b2) · [Render](#render-backend) · [Vercel](#vercel-frontend) · [Post-deployment verification](#post-deployment-verification) · [Demo script](#demo-script) · [Troubleshooting](#troubleshooting) · [Known limits](#known-limits-and-what-has-not-been-verified)

---

## Repository layout

| Path | What it is |
|---|---|
| `frontend/` | React + TypeScript + Vite app. Vercel root directory. |
| `backend/` | FastAPI app (`app/main.py`), geometry engine, planner, LLM client, storage layer. Render root directory. |
| `backend/scripts/` | `b2_check.py` (test B2 access), `sync_assets.py` (upload scenes), `smoke_test.py` (test a deployment). |
| `render.yaml` | Render Blueprint for the API. |
| `frontend/vercel.json`, `frontend/.vercelignore` | Vercel build settings and upload exclusions. |

Scene storage layout (bucket `phantomsplat-scenes`, prefix `assets/`):

```
assets/<scene_id>/3dgs_compressed.ply     required
assets/<scene_id>/labels.json             required
assets/<scene_id>/structure.json          required
assets/<scene_id>/occupancy.json          optional
assets/<scene_id>/occupancy.png           optional (floor-plan preview on the scene card)
```

`scene_id` is letters, digits, `_` and `-` only (for example `0001_839920`). Only the five file names above are ever signed or read.

---

## Environment variables

### Frontend (`frontend/.env.example`)

| Variable | Required | Meaning |
|---|---|---|
| `VITE_API_BASE_URL` | Production: yes. Local: leave empty | Backend base URL, no trailing slash (for example `https://phantomsplat-api.onrender.com`). Locally Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`. A production build without it shows a clear error screen instead of failing on every request. |

`VITE_` values are embedded in the public bundle. There are no secrets in the frontend.

### Backend (`backend/.env.example`)

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `APP_ENV` | production: `production` | `development` | `production` validates everything below at startup and never reads a `.env` file. |
| `STORAGE_BACKEND` | no | `b2` in production, else `local` | `local` reads `SPATIAL_RAG_ROOT/public/assets`; `b2` uses Backblaze. Production requires `b2`. |
| `B2_KEY_ID` | with `b2` | none | Application key ID. |
| `B2_APPLICATION_KEY` | with `b2` | none | Application key secret. |
| `B2_BUCKET` | no | `phantomsplat-scenes` | Bucket name. |
| `B2_ENDPOINT_URL` | no | `https://s3.us-east-005.backblazeb2.com` | S3-compatible endpoint (must be https). |
| `B2_REGION` | no | `us-east-005` | Region used for request signing. |
| `B2_ASSET_PREFIX` | no | `assets/` | Key prefix holding the scene folders. |
| `PRESIGN_EXPIRY_SECONDS` | no | `3600` | Lifetime of download links (60 to 604800). |
| `CACHE_DIR` | no | system temp dir | Where `labels.json` / `structure.json` are cached. Safe to lose. |
| `LLM_API_KEY` | production: yes | none | LLM provider key (`OPENROUTER_API_KEY` is accepted as an alias). Without it the API still answers using its rule-based parser and template answers. |
| `LLM_BASE_URL` | no | `https://openrouter.ai/api/v1` | OpenAI-compatible base URL. |
| `LLM_MODEL` | no | `openai/gpt-4o-mini` | Model name. |
| `LLM_PLAN_TIMEOUT_SECONDS` | no | `30` | Wait for the planner before using the rule-based parser. A timeout is not retried. |
| `LLM_ANSWER_TIMEOUT_SECONDS` | no | `45` | Wait for the answer writer before keeping the template answer. |
| `CORS_ORIGINS` | production: yes | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated exact origins allowed to call the API. `*` is rejected. |
| `CORS_ORIGIN_REGEX` | no | none | Extra origins by regex (Vercel preview URLs). |
| `SPATIAL_RAG_ROOT` | local mode | `<repo>/frontend` | Folder containing `public/assets/<scene_id>/`. |
| `SPATIAL_RAG_SCENE_ID` | no | none | Scene preloaded in local mode; fallback when a query names no scene. |
| `DEMO_SCENE_ID` | no | `SPATIAL_RAG_SCENE_ID`, else first ready scene | Scene behind the "Start the demo" button. |
| `SEATING_RADIUS` | no | `1.5` | Metres within which a chair counts as seated at a table. |

If a required production variable is missing or malformed, the service **refuses to start** and prints one message listing every problem, for example:

```
ConfigError: Invalid configuration (production mode):
  - B2_KEY_ID is required when STORAGE_BACKEND=b2
  - CORS_ORIGINS is required in production (comma-separated, e.g. https://your-app.vercel.app)
```

Real `.env` files are git-ignored. Only the `.env.example` templates are committed.

---

## Local setup

**Required:** Node.js 22 or newer (developed on 24) with npm, and Python 3.13 or newer (developed on 3.14).

### Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt   # runtime packages + pytest + httpx
copy .env.example .env                # then fill in LLM_API_KEY (optional for a first run)
uvicorn app.main:app --reload --port 8000
```

By default (`STORAGE_BACKEND=local`) the API reads scenes from `frontend/public/assets/<scene_id>/`. That folder is git-ignored; copy scenes into it or switch to B2 (below). With no local files the API still starts and lists no scenes.

### Frontend

```powershell
cd frontend
npm ci
npm run dev                           # http://localhost:5173, proxies /api and /health to :8000
```

### Using B2 locally

Put `STORAGE_BACKEND=b2`, `B2_KEY_ID` and `B2_APPLICATION_KEY` in `backend/.env`, then check access:

```powershell
cd backend
python scripts/b2_check.py            # lists scenes, reports missing files, signs a link and fetches 1 KB through it
```

In B2 mode the viewer downloads the splat from B2 directly, so the bucket's CORS must allow `http://localhost:5173` (next section).

### Tests and builds

```powershell
cd backend;  python -m pytest -q                  # no B2 or LLM credentials needed
cd frontend; npx tsc -b; npx vitest --run; npm run build; npm run lint
```

---

## Backblaze B2

### Bucket

* Name `phantomsplat-scenes`, region `us-east-005`, endpoint `https://s3.us-east-005.backblazeb2.com`.
* **Files in bucket: Private.** Do not make it public. The backend hands out expiring signed links instead.

### Application keys (two keys, least privilege)

| Key | Used by | Capabilities |
|---|---|---|
| `phantomsplat-api-read` | Render (`B2_KEY_ID` / `B2_APPLICATION_KEY`) | Restrict to the bucket `phantomsplat-scenes`; **Read Only** (list + read). The service never writes. |
| `phantomsplat-upload` | You, when running `sync_assets.py` | Same bucket, Read and Write. Keep it on your machine only. |

The secret is shown once when the key is created. Store it in Render's environment, never in git.

### CORS (needed for the browser to download from B2)

The viewer fetches `3dgs_compressed.ply`, `labels.json` and `structure.json` with ordinary cross-origin `GET` requests from the Vercel origin, so the bucket must send `Access-Control-Allow-Origin` for it. Checked against the Spark renderer's source: it sends a plain `GET` with no custom headers and **no `Range` header**, so no preflight request and no `Range` support is required. (`HEAD` is also not used by the app; signed links are valid for `GET` only.) The rule below also allows `HEAD` and any header so that tools and future loaders keep working.

In the B2 web console: *Buckets > phantomsplat-scenes > Bucket Settings > CORS Rules > Add a rule* (custom rule), or with the B2 CLI:

```powershell
b2 bucket update --cors-rules '[{
  "corsRuleName": "phantomsplat-web",
  "allowedOrigins": ["https://YOUR-APP.vercel.app", "http://localhost:5173"],
  "allowedOperations": ["s3_get", "s3_head"],
  "allowedHeaders": ["*"],
  "exposeHeaders": ["Content-Length", "Content-Range", "ETag"],
  "maxAgeSeconds": 3600
}]' phantomsplat-scenes allPrivate
```

Use your real Vercel production origin (no trailing slash and no path). Add custom domains the same way. If you use Vercel preview URLs, add them or use a rule with a wider origin you are comfortable with. Command syntax differs between B2 CLI versions; if it is rejected, use the console.

### How presigned URLs work

For each file the backend computes an AWS Signature V4 query string (`X-Amz-Signature`, `X-Amz-Expires`, ...) from the application key. This is a local computation: no request to B2 is made, and the secret never leaves the server. Whoever holds the URL can `GET` that one object until it expires (`PRESIGN_EXPIRY_SECONDS`, default 1 hour), and nothing else. `GET /api/scenes/{id}/assets` signs only files that exist in the bucket and returns `Cache-Control: no-store`. Expired links return HTTP 403 from B2; the viewer then asks the backend for new links and retries once.

### Upload or synchronise scenes

```powershell
cd backend
$env:B2_KEY_ID = "<upload key id>"; $env:B2_APPLICATION_KEY = "<upload key secret>"
python scripts/sync_assets.py --source ../frontend/public/assets --dry-run   # preview
python scripts/sync_assets.py --source ../frontend/public/assets             # upload new or changed files
```

Only the five allow-listed file names are uploaded, and files whose size already matches are skipped. You can also upload with any S3 tool or the B2 web UI, as long as the layout matches `assets/<scene_id>/<file>`.

### Verify

```powershell
python scripts/b2_check.py     # uses the read key from backend/.env; lists every scene and what is missing
```

---

## Render (backend)

Create a **Web Service** from the GitHub repository (or *New > Blueprint*, which reads `render.yaml`).

| Setting | Value |
|---|---|
| Root directory | `backend` |
| Runtime | Python |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |
| Python version | env var `PYTHON_VERSION=3.13.5` (use a full version number Render supports) |
| Plan | Free works; see cold starts below |

**Environment variables** (Environment tab): `APP_ENV=production`, `STORAGE_BACKEND=b2`, `B2_KEY_ID`, `B2_APPLICATION_KEY`, `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `CORS_ORIGINS=https://YOUR-APP.vercel.app`, optionally `DEMO_SCENE_ID` and the other values in the table above. `B2_BUCKET`, `B2_ENDPOINT_URL`, `B2_REGION` and `B2_ASSET_PREFIX` default to the project's bucket.

* **`/health`** returns `{"status":"ok", ...}` immediately. It reads no files, calls no LLM and makes no B2 request, so health checks cannot be slowed or broken by storage or the LLM.
* **CORS:** `CORS_ORIGINS` must contain the exact Vercel production origin. After a deploy to a new URL, update it and redeploy the service. Credentials are not used, so there is no wildcard-with-credentials risk.
* **Cold starts (free plan):** an idle free service sleeps and takes about a minute to wake. The frontend shows "Connecting to the backend... still waking up (try N of 8)" and retries `/health` with exponential backoff (1.5 s, 3 s, 6 s, 12 s, ...) for roughly two minutes, then shows an error with *Try again*. It never waits forever and never shows a timeout as an empty result.
* **No persistent disk is needed.** After a restart the cache is empty; the first query for a scene re-downloads its two small JSON files (about 0.4 MB) from B2. PLY files are never loaded into the backend, and only the scenes actually opened are kept in memory (the 4 most recently used).
* A single instance is assumed: scene switching holds a lock while a question is answered. Do not scale to several instances without moving that state out of process.

---

## Vercel (frontend)

| Setting | Value |
|---|---|
| Root directory | `frontend` |
| Framework preset | Vite |
| Install command | `npm ci` |
| Build command | `npm run build` |
| Output directory | `dist` |
| Environment variable | `VITE_API_BASE_URL=https://YOUR-SERVICE.onrender.com` (Production, and Preview if you use previews) |

`frontend/vercel.json` sets these, so importing the repository with root directory `frontend` is enough. Then:

1. Add `VITE_API_BASE_URL`, deploy.
2. Copy the production URL into Render's `CORS_ORIGINS` and into the B2 CORS rule, then redeploy Render.
3. Run the smoke test below.

CLI alternative: `cd frontend; npx vercel --prod` (`.vercelignore` keeps local scene copies out of the upload). The production build never contains scene files: the build removes any `public/assets/<scene>` folders, and there are no `/assets/...` or localhost URLs in the bundle.

The app uses hash routes (`#/` library, `#/scene/<id>` viewer, `?demo=1` demo), so no rewrite rules are needed.

---

## Post-deployment verification

Replace the two URLs. Everything below needs no credentials.

```powershell
$api = "https://YOUR-SERVICE.onrender.com"; $web = "https://YOUR-APP.vercel.app"

# 1. Health (first call may take ~1 minute on a sleeping free service)
curl.exe -s "$api/health"                                  # {"status":"ok","storage":"b2",...}

# 2. Scene listing: ready=true for complete scenes, preview_url is a signed link
curl.exe -s "$api/api/scenes"

# 3. Presigned URL generation for one scene
curl.exe -s "$api/api/scenes/0001_839920/assets"           # urls.ply, urls.labels, urls.structure ... + expires_in

# 4. Direct asset download from B2 with the frontend's origin (expect 200/206 and Access-Control-Allow-Origin)
$url = (curl.exe -s "$api/api/scenes/0001_839920/assets" | ConvertFrom-Json).urls.ply
curl.exe -s -D - -o NUL -H "Origin: $web" -H "Range: bytes=0-1023" "$url"

# 5. CORS preflight to the API
curl.exe -s -D - -o NUL -X OPTIONS "$api/api/query" -H "Origin: $web" -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: content-type"

# 6-8. Scene loading, spatial query and multi-turn context, scripted:
python backend/scripts/smoke_test.py --api $api --origin $web
```

The smoke test checks health (waiting out a cold start), the scene list, signed links, CORS for your origin, a direct download from storage, a spatial query, "table with the most chairs", and a follow-up ("What is on that table?") that must use the previous answer. Use `--skip-query` to test hosting and storage only (no LLM).

Then open `$web` in a browser, start the demo, and watch the five loading steps (connect, scene links, Gaussian scene with a progress bar, annotations, ready).

---

## Demo script

Open the app, press **Start the demo** (scene `DEMO_SCENE_ID`). The chat shows four example questions; they are ordinary questions sent to the real backend, and every answer is calculated from the scene's annotations.

| Flow | Do | Expect |
|---|---|---|
| A. Exploration | Choose a scene card (or start the demo) | Five loading steps, then the splat; the first demo scene is marked "Demo scene". |
| B. Seating | Ask *Identify the seating arrangements.* | Every table with its chairs and seating pattern; tables violet, chairs cyan, Spatial Evidence drawer under the answer. |
| C. Counting | Click a table in the scene or the object list, then ask *How many objects are on this table?* | Objects resting on **that** table, lines from the table to each object. |
| D. Spatial reasoning | Ask *How many and what kind of chairs are near the windows?* | Chairs within the search radius of any window with distances (the answer says when the search was widened). |
| E. Comparison | Ask *Find the table with the most chairs around it.* | The winning table highlighted and focused, with its chair count and pattern. |

**Reset:** the *Reset demo* button (top bar, demo mode) clears the selection, highlights, lines, colours and the conversation and returns the camera. Seating questions stay scene-wide even if a table is still selected; only "this table", "it" or "that table" narrows them. Errors never need a page refresh: loading screens have *Try again*, and a failed question keeps your text in the box.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Loading screen says "This deployment has no backend configured" | `VITE_API_BASE_URL` is not set on Vercel. Add it and redeploy (it is read at build time). |
| "Cannot reach the backend" on the first visit, then it works | Free Render instance was asleep. Wait for the retries, or open `/health` once to wake it. |
| Browser console: CORS error on `/api/...` | The Vercel origin is not in `CORS_ORIGINS` (exact match, `https://`, no trailing path). Update and redeploy Render. |
| CORS error on the `.ply` / `.json` download from `backblazeb2.com` | Bucket CORS rule missing the origin or the `s3_get` operation. Add it (see CORS above); re-check with step 4 of the verification. |
| `Scene ... was not found` | The folder is missing under `assets/` in the bucket or the id has a typo. Run `b2_check.py`. |
| Scene card says "Files missing in storage" / HTTP 409 | The scene lacks `3dgs_compressed.ply`, `labels.json` or `structure.json`. Upload the missing file. |
| Download fails with 403 | The signed link expired (the viewer retries once with new links), the system clock is wrong, or the application key does not cover the bucket. |
| Backend exits at startup with `ConfigError` | Read the listed variables and set them in Render's Environment tab. |
| `/api/scenes` returns 503 "Scene storage is unavailable" | B2 unreachable or the key lacks list access. Run `b2_check.py` with the same key. |
| Question answers are plain templates, not sentences | The LLM call failed or timed out; see the Render logs (`[llm] ...` lines). The geometry result is unaffected. |
| Planner log shows timeouts | Raise `LLM_PLAN_TIMEOUT_SECONDS` or use a faster model. The rule-based parser answers in the meantime. |
| Render build fails on the Python version | Set `PYTHON_VERSION` to a full version that Render lists as supported. |

---

## Known limits and what has not been verified

* **Verified locally:** backend tests (including mocked-S3 storage, presigned-URL shape and signing with the real boto3 client, configuration validation, scene switching, CORS), frontend type-check, tests and production build, the local smoke test against a running backend.
* **Not verified (needs your accounts):** a real B2 bucket (listing, signed downloads, bucket CORS), Render's Python version string, a cold start on Render's free plan, a Vercel deployment, and the LLM provider you chose. Run `b2_check.py` and `smoke_test.py` after deploying; do not treat the deployment as working until they pass.
* The production bundle is a single ~3.5 MB script (Three.js + Spark); first load on a slow connection takes a moment. Code-splitting is a possible later improvement.
* The Gaussian-level highlight index (which splats belong to which object) is computed in the browser from the loaded splat and the object boxes; it is a visual aid, not a spatial answer.

## Security notes

* `backend/.env` was committed in the repository's first commit and contained an LLM API key. It is no longer tracked and is git-ignored, but **it remains in git history. Revoke that key and issue a new one**, and treat anything else that was ever in that file as exposed. (Rewriting history is possible but is a separate decision, and does not help if the repository was ever pushed to a public remote.)
* Never commit `.env` files, B2 keys or the LLM key. Rotate a B2 key immediately if it is ever pasted into a chat, log or commit.