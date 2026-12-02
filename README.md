<p align="center">
  <img src="images/PhantomSplat%20Logo%20on%20Deep%20Purple.png" alt="PhantomSplat: See Beyond the Scene." width="760">
</p>

<p align="center">
  <b>Conversational spatial intelligence for 3D Gaussian Splatting.</b><br>
  Walk through a reconstructed room, click an object, ask a question in plain English, and watch a grounded answer light up in the scene.
</p>

<p align="center">
  <img alt="React" src="https://img.shields.io/badge/React-TypeScript-7c5cff?style=flat-square&logo=react&logoColor=white">
  <img alt="Three.js" src="https://img.shields.io/badge/Three.js-Spark%20splats-22d3ee?style=flat-square&logo=threedotjs&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-Pydantic-34d399?style=flat-square&logo=fastapi&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13-a78bfa?style=flat-square&logo=python&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-e9ebf6?style=flat-square">
</p>

---

## The idea

> **The LLM interprets. The geometry engine calculates. The viewer visualises.**

Most "chat with a 3D scene" demos let a language model guess. PhantomSplat does not. The model only turns your question into a structured query plan. Every count, distance and relationship comes from deterministic geometry over real object annotations, and every highlighted object in the viewer is an ID the engine actually returned.

<p align="center">
  <img src="images/workflow.png" alt="How PhantomSplat gives reliable answers: natural-language question, LLM query planner, deterministic spatial engine, 3D viewer and spatial evidence." width="100%">
</p>

If the engine cannot verify something, the answer says so. A failed step is never reported as a success, and a number the engine did not produce never reaches the answer.

## What you can do

Explore a Gaussian splat scene, select an object in the viewer or the Scene Explorer, and ask things like:

| You ask | What runs |
|---|---|
| "How many chairs are there?" | Object lookup and category count |
| "What objects are on this table?" (with a table selected) | `on_surface` against the selected table |
| "Find the closest decorative painting." (with an object selected) | Nearest-object query with a measured distance |
| "Is there a curtain nearby?" | `near` from the selection, widening the radius step by step if nothing is close, and saying so |
| "How many and what kind of chairs are near the windows?" | `near` with the windows treated as a group |
| "Identify all seating arrangements." | Chair-to-table association, side coverage and ambiguity |
| "Find the table with the most chairs around it." | Rank tables by confirmed seated chairs |
| "Find the table with the most chairs, then identify objects on it." | Compositional plan: rank, pick the winner, then relate objects to its surface |
| "Find tables which have most amount of objects." | Rank tables by objects resting on them |

Answers come back with clickable result chips that focus the camera and highlight the objects in the splat.

## Features

**Spatial reasoning**
- Object lookup, counting, nearest and near queries with surface-to-surface or centre-to-centre distance.
- Relations: `on_surface`, `on_top_of`, `inside`, `touching`, `overlap`, `above` / `below`, `between`, `around`, directional (world frame, never camera frame), and size comparisons.
- Seating analysis that keeps ambiguous chair and table pairings instead of silently picking one.
- Bounded multi-step plans (`select`, `relate`, `aggregate`) where each step consumes the real IDs from the one before. A failed step stops the plan and is reported as partial.
- Selected-object context resolves "it", "this table" and "that object". An explicit "all tables" in the question is never overridden by the selection.

**Spatial Evidence**
- Every answer ships its receipts: the interpreted intent, the executed plan steps, target and reference IDs, the predicate, the distance and metric, the geometry method (and any fallback), the threshold or tolerance, and any ambiguity.
- The panel shows data the backend returned. It is never filled with illustrative numbers.

**Viewer**
- The real 3D Gaussian Splatting scene, rendered with Spark on Three.js. No point-cloud or mesh stand-in.
- Bounding boxes, object labels, X-ray mode, colour-coded result groups, laser connectors between related objects, and a Gaussian-level glow on the splats of highlighted objects.
- A camera-distance slider, Reset view, click-to-focus, and a collapsible Scene Explorer.
- A scene library, with scene `0001` opening by default.

**Deployment-ready**
- Private Backblaze B2 bucket for scene files. The backend signs short-lived URLs, and the browser downloads the PLY directly. It never passes through the API.
- Explicit CORS, a lightweight `/health`, validated configuration with clear startup errors, and cold-start retries on the frontend.

## Architecture

```mermaid
flowchart LR
    U([You]) -->|question + selection + history| F[Frontend<br/>React, Three.js, Spark]
    F -->|POST /api/query| P[Planner<br/>LLM or rules]
    P -->|validated query plan| E[Spatial engine<br/>deterministic geometry]
    S[(Scene annotations<br/>labels.json, structure.json)] --> E
    E -->|results, evidence, ambiguities, viewer actions| A[Answer generator<br/>grounded in results]
    A --> F
    F -->|highlight, focus, connectors| V[[3DGS viewer]]
    B[(Private B2 bucket)] -. presigned URLs .-> F
```

| Layer | Owns | Never does |
|---|---|---|
| **Frontend** | Rendering, selection and highlight state, sending context, executing viewer actions | Calculate spatial relationships |
| **Planner / LLM** | Turning language into a validated plan from a fixed set of operations, explaining returned results | Invent IDs, counts, distances or relationships |
| **Spatial engine** | Loading annotations, executing plans, measuring, collecting evidence | Trust LLM output without validation |

LLM output is treated as untrusted input. Plans are validated with Pydantic models and a planner that allows only a finite set of operations and parameters. Nothing generated is ever evaluated as code. Questions with an unambiguous shape (seating, the composed table queries, "what is on that table", "how many X are near the Y") are planned by rule, so a slow or weak model cannot misread them.

### Geometry and coordinates

- Annotations use the source convention X right, Y back, Z up. They are converted once, at ingestion, to the viewer convention X right, Y up, Z forward with `(x, y, z) -> (x, z, -y)`. All backend calculations run in viewer-world coordinates, and units are metres.
- Oriented boxes are used where orientation matters. When the engine falls back to axis-aligned boxes, the evidence says so.
- `on_surface` is a support test, not proximity. `inside` needs real containment. `around` is not `near`.

## Quick start

You need Python 3.13, a current Node.js LTS, plus scene folders in `frontend/public/assets/` (see [DEPLOYMENT.md](DEPLOYMENT.md) for using B2 instead).

```powershell
# Terminal 1: backend
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env      # then add your LLM key (see Configuration)
uvicorn app.main:app --reload

# Terminal 2: frontend
cd frontend
npm ci
npm run dev
```

Open the URL Vite prints. The app opens scene `0001` directly, and the **Scenes** button in the top bar takes you to the library.

The geometry engine and rule-based planner run without an LLM. A key only adds the model-based planner for open-ended phrasing and the natural-language answer text.

### Configuration

| Variable | Where | Purpose |
|---|---|---|
| `VITE_API_BASE_URL` | frontend | URL of the backend API (the only frontend variable) |
| `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` | backend | Any OpenAI-compatible provider |
| `LLM_PLAN_TIMEOUT_SECONDS`, `LLM_ANSWER_TIMEOUT_SECONDS` | backend | Planner and answer timeouts (defaults 30 and 45) |
| `STORAGE_BACKEND` | backend | `local` for folders on disk, `b2` for Backblaze |
| `B2_KEY_ID`, `B2_APPLICATION_KEY`, `B2_BUCKET`, `B2_ENDPOINT_URL`, `B2_REGION` | backend | Backblaze B2 access |
| `CORS_ORIGINS` | backend | Allowed frontend origins |

The complete list, with defaults, lives in [`backend/.env.example`](backend/.env.example) and [`frontend/.env.example`](frontend/.env.example). Never commit a real `.env`.

## Repository layout

```text
.
├── frontend/              React + TypeScript + Vite viewer and chat
│   └── src/
│       ├── components/    PhantomChat, SceneExplorer, SceneLibrary, TopNav, evidence card
│       ├── viewer/        laser connectors, result colouring, highlight payload handling
│       ├── ground-truth/  annotation loading, bounding boxes and labels overlay
│       ├── engine/        pointer input, picking, Gaussian-level highlighting
│       └── api/           typed API client, retries, signed-URL asset loading
├── backend/               FastAPI service
│   └── app/
│       ├── main.py        routes, intent routing, context resolution
│       ├── planner.py     validated multi-step plans and execution
│       ├── spatial.py     geometry predicates and distances
│       ├── scene_graph.py in-memory graph of evidence-backed relations
│       ├── viewer_payload.py  groups, connectors and evidence for the viewer
│       ├── llm.py         provider layer, timeouts, answer guard
│       └── storage.py     local and Backblaze B2 scene storage
├── images/                logo and workflow diagram
├── render.yaml            Render service definition
└── DEPLOYMENT.md          Vercel + Render + Backblaze B2 guide
```

## Tests and checks

```powershell
cd backend;  .\.venv\Scripts\python.exe -m pytest -q     # geometry, planner, API, storage, config
cd frontend; npx tsc -b; npx vitest --run; npm run build  # types, unit tests, production build
```

The suites cover plan interpretation, reference resolution (plural references, explicit IDs, selected context, empty results, ambiguity, failed intermediate steps), deterministic execution, evidence, viewer-action IDs and grounded explanations. Tests that use real scene data skip when the files are not present.

## Deploying

PhantomSplat is set up for **Vercel** (frontend), **Render** (backend) and a private **Backblaze B2** bucket (scenes). [DEPLOYMENT.md](DEPLOYMENT.md) covers the bucket and key setup, CORS, how presigned URLs work, the Render and Vercel settings, post-deploy verification commands, troubleshooting, and the known limits.

## Honest limits

- Answers are only as good as the scene annotations: oriented object boxes with labels. The engine never fabricates geometry for missing or malformed annotations.
- Only the operations listed above are supported. Anything else is reported as unsupported rather than approximated.
- The backend assumes a single instance, because scene switching is guarded by an in-process lock.
- Hosted behaviour (B2 CORS rules, Render cold starts, your LLM provider's latency) depends on your own accounts. [DEPLOYMENT.md](DEPLOYMENT.md) lists what has and has not been verified.

## License

MIT. See [LICENSE](LICENSE).

---

<p align="center"><i>See Beyond the Scene.</i></p>