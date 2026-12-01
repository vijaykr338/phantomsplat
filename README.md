# PhantomSplat

**See beyond the scene.** Conversational spatial intelligence for 3D Gaussian Splatting: explore a reconstructed room, select objects, ask questions in natural language, and see grounded answers drawn in the viewer.

> The LLM interprets. The geometry engine calculates. The viewer visualises.

* `frontend/`: React, TypeScript, Vite, Three.js and the Spark Gaussian splat renderer.
* `backend/`: FastAPI, the deterministic geometry engine, the query planner and the LLM integration.
* Scene files live in a private Backblaze B2 bucket; the backend hands the browser short-lived signed links.

**Deploying (Vercel + Render + Backblaze B2), local setup, environment variables, the demo script and troubleshooting: see [DEPLOYMENT.md](DEPLOYMENT.md).**

Quick start (local, with scene folders in `frontend/public/assets/`):

```powershell
cd backend;  python -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -r requirements-dev.txt; copy .env.example .env; uvicorn app.main:app --reload
cd frontend; npm ci; npm run dev
```