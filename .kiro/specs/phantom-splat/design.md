# Design Document — PhantomSplat

## Overview

PhantomSplat is a conversational spatial intelligence workspace that layers a premium UI, an extended spatial reasoning engine, and a multi-turn conversational assistant on top of the existing 3D Gaussian Splatting RAG prototype. The design is structured in six implementation phases that map directly to the requirements: frontend redesign, spatial engine extension, conversational assistant, interactive viewer integration, frontend/backend integration wiring, and testing.

The core separation of concerns is:

- **LLM interprets** — natural language in, structured `QueryPlan` out; natural language answer generation from structured results.
- **Geometry calculates** — all spatial predicates (`on_surface`, `around`, `analyse_seating`, `bbox_surface_distance`) live exclusively in `backend/app/spatial.py`.
- **Viewer visualises** — Three.js renders splat meshes, bounding-box wireframes, and label sprites; it dispatches actions received in `QueryResponse.actions` but contains no spatial logic of its own.

---

## Architecture

```mermaid
graph TD
    subgraph Browser
        V[Viewer.tsx\nRoot state owner]
        UVE[useViewerEngine\nThree.js / SparkRenderer]
        GTO[GroundTruthOverlay\nrebuildGroundTruthOverlay]
        SE[SceneExplorer\nleft dock]
        OI[ObjectInspector\nright dock]
        PC[PhantomChat\nbottom bar]
        TN[TopNav\nheader]
        DD[DebugDrawer\nbottom-right toggle]
        SG[SceneGallery\nscene switcher]
        RA[ragApi.ts\nHTTP client]
    end

    subgraph Backend["FastAPI Backend (port 8000)"]
        MA[main.py\nrouter + context handler]
        SP[spatial.py\non_surface / around / analyse_seating]
        LM[llm.py\nparse_with_llm / answer_with_llm]
        QP[query.py\nregex fallback parser]
        MD[models.py\nPydantic models]
    end

    V -->|sceneUrl, rotationX| UVE
    UVE -->|onGroundTruthSelect| V
    V -->|groundTruth, selectedId, highlightedIds| GTO
    V -->|groundTruth, selectedId| SE
    V -->|selectedId, queryResponse| OI
    V -->|selectedGroundTruthId| PC
    PC -->|question + history + context| RA
    RA -->|POST /api/query| MA
    MA -->|parse_with_llm → QueryPlan| LM
    MA -->|on_surface / around / analyse_seating| SP
    MA -->|answer_with_llm| LM
    MA -->|QueryResponse| RA
    RA -->|QueryResponse| PC
    PC -->|actions: HIGHLIGHT/FOCUS/CLEAR| V
    TN -->|GET /api/scene/objects status probe| MA
```

---

## Components and Interfaces

### Component Tree

```
Viewer.tsx (root — owns all state)
├── useViewerEngine (hook — Three.js canvas, camera, raycaster)
├── <TopNav>
├── <SceneGallery>
├── .hud-main
│   ├── .left-dock
│   │   └── <SceneExplorer>
│   ├── .center-stage (Three.js canvas mount)
│   └── .right-dock
│       └── <ObjectInspector>
├── .bottom-bar
│   ├── <ControlsGuide>
│   └── <PhantomChat>
├── <DebugDrawer> (bottom-right corner toggle)
│   ├── <RegistrationToolbar>
│   ├── <RightSettingsSidebar> (moved in from right dock)
│   └── export catalog button
└── .toast-stack (error / placement-hint toasts)
```

### State Ownership in Viewer.tsx

All mutable UI state lives in `Viewer.tsx` as the single source of truth. Child components receive data and callbacks via props; they own no cross-cutting state.

| State variable | Type | Purpose |
|---|---|---|
| `groundTruth` | `GroundTruthAnnotation[]` | All annotation objects for the loaded scene |
| `selectedGroundTruthId` | `string \| null` | Currently selected annotation id (viewer click or list select) |
| `queryResponse` | `QueryResponse \| null` | Most recent backend response |
| `sceneCatalog` | `SceneCatalog \| null` | Processed catalog for the active scene |
| `splatReady` | `boolean` | Whether the SplatMesh has fired `onLoad` |
| `selectedSceneId` | `string` | Active scene from sceneAssets |
| `backendConnected` | `boolean \| null` | `null` = probe in-flight, `true`/`false` = result |
| `history` | `HistoryEntry[]` | Conversation history passed to / returned from PhantomChat |
| `highlightedIds` | `Set<string>` | Explicit viewer state set by action dispatch; cleared/replaced for each query response |
| `spatialIndex` | `LoadedSpatialIndex \| null` | Always `null` until binary files are present |
| `sceneAvailability` | `Map<string, boolean>` | Per-scene probe results for SceneGallery |

`highlightedIds` is explicit state owned by `Viewer.tsx`. `applyQueryResults` replaces it with the IDs from the incoming response's `HIGHLIGHT` actions, and the overlay effect consumes it. This avoids deriving highlight state from stale or separately mutated query results.

### Props Interfaces for New Components

```typescript
// TopNav
interface TopNavProps {
  sceneName: string          // from selectedScene.label
  backendConnected: boolean | null
  splatReady: boolean
  onReset: () => void
}

// SceneExplorer  (replaces GroundTruthPanel in left dock)
interface SceneExplorerProps {
  annotations: GroundTruthAnnotation[]
  selectedId: string | null
  loading: boolean
  error: string | null
  onSelect: (id: string) => void
  onFocus: (annotation: GroundTruthAnnotation) => void
}

// ObjectInspector  (new, right dock)
interface ObjectInspectorProps {
  annotations: GroundTruthAnnotation[]
  selectedId: string | null
  queryResponse: QueryResponse | null
  onFocus: (annotation: GroundTruthAnnotation) => void
  onClear: () => void
}

// PhantomChat  (replaces SpatialRagChat + ChatPanel)
interface PhantomChatProps {
  sceneId: string
  selectedObjectId: string | null
  selectedObjectLabel: string | null  // resolved by Viewer for display
  annotations: GroundTruthAnnotation[]
  onResults: (response: QueryResponse) => void
  onFlyTo: (annotation: GroundTruthAnnotation) => void
  onClearSelection: () => void
}

// DebugDrawer
interface DebugDrawerProps {
  anchors: Anchor[]
  open: boolean
  captures: CameraSnapshot[]
  captureBusy: boolean
  rotationX: number
  orientations: { label: string; value: number }[]
  registeredObjects: SpatialObject[]
  selectedRegisteredObjectId: string | null
  sceneCatalog: SceneCatalog | null
  onToggle: () => void
  onFlyTo: (anchor: Anchor) => void
  onLogView: () => void
  onRotationChange: (value: number) => void
  onCaptureCurrent: () => void
  onCaptureSaved: () => void
  onRestore: (snapshot: CameraSnapshot) => void
  onExportCatalog: () => void
  onBeginPlacement: (label: string) => void
  onFocusRegistered: (object: SpatialObject) => void
  onExportRegistered: () => void
}

// SceneGallery  (extended from current)
interface SceneGalleryProps {
  assets: SceneAsset[]
  selectedId: string
  availability: Map<string, boolean>  // new — from probe results
  open: boolean
  onToggle: () => void
  onSelect: (asset: SceneAsset) => void
}
```

### CSS Design System Changes

The existing `viewer.css` custom property set is extended with two new variables and one changed variable:

```css
:root {
  /* Changed */
  --hud-accent:     #a78bfa;      /* spectral violet — was #86efac green */
  --hud-accent-ink: #1e1030;      /* dark violet for text on accent bg — was #0b1f12 */

  /* New */
  --hud-glow:       rgba(167, 139, 250, 0.18);  /* hover / selection glow */
  --hud-highlight:  #c4b5fd;      /* query-result highlight wireframe */
  --hud-selected:   #fef08a;      /* selected annotation (unchanged — maximum contrast) */
}
```

All other variables (`--hud-bg`, `--hud-bg-solid`, `--hud-border`, `--hud-border-strong`, `--hud-text`, `--hud-muted`, `--hud-radius`, `--hud-gap`, `--hud-font`) are retained unchanged.

**Cascading changes from the accent variable swap:**

- `.btn.primary` background → automatically inherits `--hud-accent` (violet)
- `.query-button` background → same
- `.status-dot.ready` background → violet; glow shadow → `--hud-glow`
- `.object-row:hover`, `.object-row.selected` border-color → `--hud-accent`; background replaces `#20352b` with a violet-tinted dark (`#1e1a2e`)
- `.chip:hover` border-color → `--hud-accent`
- `.count` color → `--hud-accent`
- `.btn:focus-visible`, `.chip:focus-visible` outline-color → `--hud-accent`

**Loading overlay** (new CSS class `.splat-loading-overlay`): full-screen `position: fixed`, `z-index: 50`, dark background `#101218`, centered flex column with `.phantom-wordmark` and a pulsing ring animation using `--hud-accent` colour. Removed by toggling visibility once `splatReady` becomes `true`.

**Responsive breakpoints** (unchanged from existing rules, confirmed correct):
- `≤ 960px` — right dock hidden, bottom-bar single column
- `≤ 720px` — left dock hidden, only canvas + chat; DebugDrawer renders as bottom sheet

---

## Data Models

### Backend Pydantic Models (`models.py`)

**`SceneObject`** (existing fields unchanged; coordinate space of each field now documented; one derived field added)
```python
class SceneObject(BaseModel):
    object_id: str
    label: str                         # lower-cased, stripped
    source_corners: list[dict[str, float]]  # SOURCE space (X right, Y back, Z up), untouched, for traceability
    min: Vec3                          # VIEWER-WORLD (X right, Y up, Z forward) — AABB of transformed corners
    max: Vec3                          # VIEWER-WORLD
    center: Vec3                       # VIEWER-WORLD — AABB centre
    dimensions: Vec3                   # VIEWER-WORLD extents: [0]=X width, [1]=Y height, [2]=Z depth
    volume: float                      # AABB volume (m³); over-estimates rotated objects, see "Known limitations"
    room_id: str | None                # centre point-in-polygon against room profiles (XZ)
    obb: UprightBox | None = None      # NEW, VIEWER-WORLD; None when corners do not form an upright box
    facing: tuple[float, float] | None = None  # NEW, VIEWER-WORLD unit XZ vector; only from an explicit source, never from yaw

class UprightBox(BaseModel):
    """Yaw-only oriented box in viewer-world space, derived once from source_corners."""
    center: Vec3                       # viewer-world
    half_extents: Vec3                 # (half along local u, half height along Y, half along local v)
    yaw_rad: float                     # rotation of local u axis from +X toward +Z, in [0, π/2)
    footprint: list[tuple[float, float]]  # 4 XZ corners, counter-clockwise
```

Rule: `source_to_viewer` is applied **exactly once**, inside `load_catalog`. `source_corners` is the only field in source space and no spatial predicate may read it directly; predicates read `min/max/center/dimensions/obb` only.

**`QueryPlan`** (extended — new intents, OBB metric, optional composed `steps`)
```python
Intent = Literal[
    "search", "count", "nearest", "near", "directional", "overlap",
    "room_query", "wall_query", "opening_query", "seating", "on_surface",
    # new
    "inside", "touching", "above_below", "on_top_of", "between", "compare", "around",
    "composed",
]
DistanceMetric = Literal["center", "bbox_surface", "aabb_surface", "obb_surface"]
# bbox_surface = OBB when both objects have valid upright OBBs, else AABB (actual method recorded in evidence)

class QueryPlan(BaseModel):
    intent: Intent
    reference_label: str | None = None
    reference_id: str | None = None
    reference_b_label: str | None = None      # NEW — second reference set for "between"
    target_label: str | None = None
    target_category: str | None = None
    direction: Literal["left","right","above","below","front","behind"] | None = None
    direction_frame: Literal["world", "object"] = "world"   # NEW
    comparison: ComparisonSpec | None = None  # NEW — for "compare"
    # None means the user did not provide a radius; handlers apply the
    # intent-specific configured default only in that case.
    radius: float | None = Field(default=None, gt=0)
    tolerance: float | None = Field(default=None, ge=0, le=1.0)  # NEW — predicate tolerance override (m)
    limit: int = Field(default=10, ge=1, le=100)
    distance_metric: DistanceMetric = "bbox_surface"   # default preserved for compatibility
    steps: list[QueryStep] | None = Field(default=None, max_length=8)  # NEW — required iff intent == "composed"
```

`QueryStep` and `ComparisonSpec` are defined in "Spatial Engine Design" ("Composable query execution" and "`compare`"). A model validator rejects: `intent == "composed"` without `steps`; `steps` with any other intent; `tolerance`/`radius` outside the bounds above.

**`QueryResult`** (extended — every distance names its metric and space)
```python
class QueryResult(BaseModel):
    object_id: str
    label: str
    distance: float | None = None
    distance_metric: DistanceMetric | None = None      # NEW — required whenever distance is not None
    coordinate_space: Literal["viewer_world"] = "viewer_world"  # NEW
    reference_id: str | None = None                    # NEW — the reference the distance was measured to
    room_id: str | None = None
```

**`QueryRequest`** (extended — adds `history`)
```python
class QueryRequest(BaseModel):
    question: str | None = None
    plan: QueryPlan | None = None
    context: dict[str, str | None] = Field(default_factory=dict)
    history: list[dict[str, str]] | None = None  # each entry: {"role": "user"|"assistant", "content": str, "scene_id": str}
```

**`SeatingResult`** (canonical — field names identical in Pydantic, TypeScript, API JSON, design and tasks)
```python
SeatingPattern = Literal[
    "one_sided", "two_sided", "three_sided", "four_sided",
    "surrounding", "irregular", "no_seating"
]
class SeatCandidate(BaseModel):
    object_id: str                   # the TABLE the seat could belong to
    distance: float                  # seat→table surface distance (m)

class SeatingResult(BaseModel):
    table_id: str
    table_label: str
    chair_ids: list[str]             # CONFIRMED chairs only, sorted
    sofa_ids: list[str]              # confirmed sofas — never counted as chairs
    ambiguous_seat_ids: dict[str, list[SeatCandidate]]  # seat_id → every tied table incl. this one
    chair_count: int                 # == len(chair_ids); sofas and ambiguous seats excluded
    pattern: SeatingPattern
    distances: dict[str, float]      # confirmed chair/sofa id → surface distance to this table
    distance_metric: DistanceMetric  # NEW — "obb_surface" if every confirmed distance used OBB, else "bbox_surface"
    angular_coverage_deg: float      # 360 − largest_gap_deg over confirmed chairs; 0.0 when < 2 chairs
    largest_gap_deg: float           # NEW — 360.0 when < 2 chairs
    side_counts: dict[str, int]      # NEW — confirmed chairs per table side: keys "+u","-u","+v","-v","corner"
```

`ambiguous_chair_ids` is **not** a valid field name anywhere; the canonical name is `ambiguous_seat_ids` because it covers chairs and sofas.

**Evidence models** (new — see "Evidence Model")
```python
class RelationEvidence(BaseModel):
    subject_id: str
    predicate: str                   # e.g. "near", "on_top_of", "between"
    reference_id: str | None         # None for unary steps (select/compare-by-attribute)
    reference_b_id: str | None = None   # second reference for "between"
    matched: bool
    distance: float | None = None
    distance_metric: DistanceMetric | None = None
    threshold: float | None = None   # radius actually applied
    tolerance: float | None = None   # predicate tolerance actually applied
    coordinate_space: Literal["viewer_world"] = "viewer_world"
    geometry_method: str             # "obb_upright" | "aabb" | "center" | "segment_projection_xz" | "angular_xz" | "polygon_clip_xz"
    fallback: str | None = None      # e.g. "obb_unavailable→aabb", "no_facing→world_frame", "ambiguous"
    measurements: dict[str, float] = Field(default_factory=dict)  # angles, gaps, t, overlap ratios…
    confidence: None = None          # always null in this version; no scoring method is defined
```

**`QueryResponse`** (extended — `actions` format changes to named union)
```python
class HighlightAction(BaseModel):
    type: Literal["HIGHLIGHT"] = "HIGHLIGHT"
    object_ids: list[str]

class FocusAction(BaseModel):
    type: Literal["FOCUS"] = "FOCUS"
    object_id: str

class ClearAction(BaseModel):
    type: Literal["CLEAR"] = "CLEAR"

QueryAction = Annotated[HighlightAction | FocusAction | ClearAction, Field(discriminator="type")]

class QueryResponse(BaseModel):
    status: Literal["success", "not_found", "ambiguous", "invalid"]
    answer: str
    results: list[QueryResult] = Field(default_factory=list)
    actions: list[QueryAction] = Field(default_factory=list)
    clarification: dict[str, object] | None = None
    plan: QueryPlan | None = None
    evidence: dict[str, object] = Field(default_factory=dict)
```

### Frontend TypeScript Interfaces (`ragApi.ts`)

```typescript
export type DistanceMetric = 'center' | 'bbox_surface' | 'aabb_surface' | 'obb_surface'
export interface QueryResult {
  object_id: string; label: string; distance: number | null; room_id: string | null
  distance_metric: DistanceMetric | null; coordinate_space: 'viewer_world'; reference_id: string | null
}
export interface RelationEvidence {
  subject_id: string; predicate: string; reference_id: string | null; reference_b_id: string | null
  matched: boolean; distance: number | null; distance_metric: DistanceMetric | null
  threshold: number | null; tolerance: number | null; coordinate_space: 'viewer_world'; geometry_method: string
  fallback: string | null; measurements: Record<string, number>; confidence: null
}
export interface HistoryEntry {
  role: 'user' | 'assistant'; content: string; scene_id: string
}
export type QueryAction =
  | { type: 'HIGHLIGHT'; object_ids: string[] }
  | { type: 'FOCUS'; object_id: string }
  | { type: 'CLEAR' }
export interface QueryResponse {
  status: 'success' | 'not_found' | 'ambiguous' | 'invalid'
  answer: string; results: QueryResult[]; actions: QueryAction[]
  clarification: { question: string; options: { object_id: string; label?: string }[] } | null
  evidence: Record<string, unknown>; plan?: unknown
}
export interface SeatingResult {
  table_id: string; table_label: string; chair_ids: string[]; sofa_ids: string[]
  ambiguous_seat_ids: Record<string, { object_id: string; distance: number }[]>
  chair_count: number
  pattern: 'no_seating'|'one_sided'|'two_sided'|'three_sided'|'four_sided'|'surrounding'|'irregular'
  distances: Record<string, number>; distance_metric: DistanceMetric
  angular_coverage_deg: number; largest_gap_deg: number
  side_counts: Record<'+u' | '-u' | '+v' | '-v' | 'corner', number>
}
```

### Frontend Annotation Type (`ground-truth/types.ts` — unchanged)

```typescript
export interface GroundTruthAnnotation {
  id: string; label: string
  sourceCorners: GroundTruthSourcePoint[]
  min: Vec3; max: Vec3; center: Vec3; bottomCenter: Vec3; dimensions: Vec3
}
```

---

## Backend Architecture

### Module Responsibilities

| Module | Responsibility |
|---|---|
| `main.py` | FastAPI app, CORS middleware, route handlers, context resolution (`selected_object_id` → `reference_id`), action construction |
| `spatial.py` | All geometry and predicates (viewer-world only): `source_to_viewer`, `build_upright_box`, `load_catalog`, `center_distance`, `aabb_surface_distance`, `obb_surface_distance`, `bbox_surface_distance`, `surface_distance_with_method`, `overlaps`, `inside`, `touching`, `above_below`, `on_surface`, `on_top_of`, `between`, `compare`, `directional`, `around`, `around_evidence`, `analyse_seating` |
| `planner.py` (new) | `validate_steps`, `execute_steps` for `intent="composed"`; no I/O, no code evaluation |
| `scene_graph.py` (new) | In-memory `SceneGraph`: on-demand pairwise relation cache keyed by `(scene_id, catalog_hash)` |
| `llm.py` | LLM I/O only: `parse_with_llm`, `answer_with_llm`; no spatial logic |
| `query.py` | Regex fallback parser; no I/O |
| `models.py` | Pydantic models only; no logic |
| `config.py` | Environment variable loading; no logic |

### New Function Signatures

**`spatial.py`**

Constants are listed in "Spatial Engine Design → Constants".

```python
def build_upright_box(viewer_corners: list[Vec3]) -> UprightBox | None: ...
def center_distance(a: SceneObject, b: SceneObject) -> float: ...
def aabb_surface_distance(a: SceneObject, b: SceneObject) -> float: ...
def obb_surface_distance(a: SceneObject, b: SceneObject) -> float: ...
def bbox_surface_distance(a: SceneObject, b: SceneObject) -> float: ...   # OBB-preferred, AABB fallback
def surface_distance_with_method(a: SceneObject, b: SceneObject) -> tuple[float, Literal["obb_upright", "aabb"]]: ...

def overlaps(a: SceneObject, b: SceneObject) -> bool: ...
def inside(subject: SceneObject, reference: SceneObject, tolerance: float = VERTICAL_RELATION_TOLERANCE) -> bool: ...
def touching(subject: SceneObject, reference: SceneObject) -> Literal["touching", "intersecting", "separate"]: ...
def above_below(subject: SceneObject, reference: SceneObject) -> Literal["above", "below", "vertically_overlapping"]: ...
def on_surface(subject: SceneObject, reference: SceneObject) -> bool: ...   # existing API preserved
def on_top_of(subject: SceneObject, support: SceneObject) -> bool: ...
def between(target: SceneObject, a: SceneObject, b: SceneObject, use_extents: bool = False) -> bool: ...
def compare(subjects: list[SceneObject], spec: ComparisonSpec, by_id: dict[str, SceneObject]) -> list[tuple[SceneObject, float]]: ...
def directional(subject: SceneObject, reference: SceneObject, direction: str,
                frame: Literal["world", "object"] = "world", dead_zone: float = DIRECTION_DEAD_ZONE) -> bool: ...

def around(
    candidates: list[SceneObject],
    reference: SceneObject,
    radius: float = AROUND_DEFAULT_RADIUS,
    dead_zone: float = 0.0,
) -> list[SceneObject]: ...
def around_evidence(candidates: list[SceneObject], reference: SceneObject,
                    radius: float = AROUND_DEFAULT_RADIUS, dead_zone: float = 0.0) -> dict: ...

def analyse_seating(objects: list[SceneObject]) -> list[SeatingResult]: ...
```

Each predicate has an `*_evidence` variant (or an `evidence: list[RelationEvidence] | None` out-parameter) that returns its `RelationEvidence`; the boolean signatures above stay unchanged for existing callers.

**`llm.py`**

```python
def answer_with_llm(
    question: str,
    query_response_dict: dict,
    context: dict | None = None,
    history: list[dict[str, str]] | None = None,
) -> str | None: ...
```

**`models.py`** (additions)

```python
from typing import Annotated, Literal
from pydantic import BaseModel, Field

SeatingPattern = Literal[
    "one_sided", "two_sided", "three_sided", "four_sided",
    "surrounding", "irregular", "no_seating"
]

# SeatingResult, SeatCandidate, RelationEvidence, UprightBox, DistanceMetric,
# Intent and QueryPlan: see "Data Models" — single canonical definition.

# QueryRequest gets optional history
class QueryRequest(BaseModel):
    question: str | None = None
    plan: QueryPlan | None = None
    context: dict[str, str | None] = Field(default_factory=dict)
    history: list[dict[str, str]] | None = None
```

### Routing Table (POST /api/query)

| Intent | Handler logic |
|---|---|
| `count` | `resolve(target_label)` → count |
| `search` | `resolve(target_label)` → all matches |
| `near` | `bbox_surface_distance ≤ NEAR_DEFAULT_RADIUS` (or explicit radius) for each candidate from reference set |
| `nearest` | sort by `bbox_surface_distance`, return top `limit` |
| `directional` | `directional(candidate, reference, direction)` filter |
| `overlap` | `overlaps(candidate, reference)` filter |
| `on_surface` | `on_surface(candidate, reference)` for every candidate; exclude reference itself |
| `seating` | `analyse_seating(OBJECTS)`, optionally filtered to one table |
| `inside` / `touching` / `above_below` / `on_top_of` | predicate per candidate against resolved reference; exclude reference |
| `between` | resolve `reference_label` set A and `reference_b_label` set B; any-pair match per target |
| `compare` | `compare(candidates, plan.comparison, BY_ID)` |
| `around` | `around(candidates, reference, radius)` + `around_evidence` |
| `composed` | `planner.validate_steps` → `planner.execute_steps` |
| `room_query` | existing pass-through (unchanged) |
| `wall_query` | existing pass-through (unchanged) |
| `opening_query` | existing pass-through (unchanged) |
| unknown | `QueryResponse(status="invalid", answer="Unsupported query intent.")` |

---

## API Contract

### Existing Endpoints (unchanged surface, extended behaviour)

**`GET /api/scene/objects`** — unchanged signature; called by TopNav for health probe.

**`POST /api/query`**

Request (extended):
```json
{
  "question": "string | null",
  "plan": "QueryPlan | null",
  "context": {
    "selected_object_id": "string | null"
  },
  "history": [
    { "role": "user | assistant", "content": "string" }
  ]
}
```

Response (extended actions union):
```json
{
  "status": "success | not_found | ambiguous | invalid",
  "answer": "string",
  "results": [
    { "object_id": "string", "label": "string", "distance": "number | null", "room_id": "string | null",
      "distance_metric": "center | bbox_surface | aabb_surface | obb_surface | null",
      "coordinate_space": "viewer_world", "reference_id": "string | null" }
  ],
  "actions": [
    { "type": "HIGHLIGHT", "object_ids": ["string"] },
    { "type": "FOCUS", "object_id": "string" },
    { "type": "CLEAR" }
  ],
  "clarification": { "question": "string", "options": [{"object_id": "string", "label": "string"}] } ,
  "plan": "QueryPlan",
  "evidence": {
    "coordinate_space": "viewer_world",
    "relations": ["RelationEvidence"],
    "fallbacks": ["string"],
    "ambiguities": {},
    "steps": [{ "id": "string", "op": "string", "count": 0 }]
  }
}
```

**Breaking change note:** The existing `actions` format used `type: "highlight" | "fly_to"` with a single `object_id`. The new format uses `type: "HIGHLIGHT" | "FOCUS" | "CLEAR"` where HIGHLIGHT carries an `object_ids` array. The frontend `ragApi.ts` types must be updated. The backend must emit the new format.

### New Endpoints

**`GET /api/scene/seating`**

Response:
```json
[
  {
    "table_id": "string",
    "table_label": "string",
    "chair_ids": ["string"],
    "sofa_ids": ["string"],
    "ambiguous_seat_ids": {
      "seat_id": [{"object_id": "table_id", "distance": 0.0}]
    },
    "chair_count": 0,
    "pattern": "no_seating | one_sided | two_sided | three_sided | four_sided | surrounding | irregular",
    "distances": { "chair_id": 0.0 },
    "distance_metric": "bbox_surface | obb_surface",
    "angular_coverage_deg": 0.0,
    "largest_gap_deg": 360.0,
    "side_counts": { "+u": 0, "-u": 0, "+v": 0, "-v": 0, "corner": 0 }
  }
]
```

Returns HTTP 200 with empty array when no tables found. Must complete within 2 s for ≤ 2,000 objects.

### CORS Configuration

```python
# main.py — applied before all routes
from fastapi.middleware.cors import CORSMiddleware
import os

_default_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
cors_origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()] \
               or _default_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)
```

---

## Coordinate System

### Convention

| Space | X | Y | Z | Used by |
|---|---|---|---|---|
| **Source** (`labels.json`, `structure.json`) | Right | Back | Up | `SceneObject.source_corners` only (kept for traceability) |
| **Viewer-world** | Right | **Up** | **Forward** | every spatial function, every stored geometric field, Three.js scene |

Transform: `source_to_viewer((x, y, z)) = (x, z, -y)`.

Rules:

1. The transform is applied **exactly once**, inside `load_catalog`, when each backend `SceneObject` is built. `min`, `max`, `center`, `dimensions`, `volume` and `obb` are derived from the transformed corners and are in viewer-world space.
2. No spatial function reads `source_corners` and none applies the transform again.
3. Vertical axis = **Y** (`min[1]`, `max[1]`, `center[1]`, `dimensions[1]`).
4. Horizontal plane = **XZ** (index 0 and index 2). Footprints, horizontal overlap, angles and the `between` projection all use XZ.
5. World directions: right = +X, left = −X, above = +Y, below = −Y, **front = +Z**, **behind = −Z**.
6. Angles on the horizontal plane: `math.degrees(math.atan2(dz, dx)) % 360.0`, with `dx` taken on X and `dz` on Z.
7. Camera direction is **never** an input to a spatial relationship. Camera-relative wording ("to my left") is out of scope for the geometry engine; see "Directional relationships".

### Frontend / backend equivalence

| Location | Function | Transform |
|---|---|---|
| `backend/app/spatial.py` | `source_to_viewer(point)` | `(x, y, z) → (x, z, −y)` applied to each of the 8 corners in `load_catalog` |
| `frontend/src/ground-truth/coordinateTransform.ts` | `sourcePointToViewer(point, rotationX)` | `Vector3.applyEuler(Euler(−π/2, 0, 0))`; for rotation −π/2 this is algebraically `(x, z, −y)` |
| `frontend/src/sceneTransform.ts` | `SPLAT_ROTATION_X = −Math.PI/2` | applied to `SplatMesh.rotation.x` and the object-points group so the mesh matches |

Both transforms must stay equivalent; Property 13 (round trip) and Property 15 (backend/frontend agreement) guard this.

**Current-code note:** `on_surface` and `around` in `spatial.py` currently read Z as vertical and XY as horizontal, which is wrong because their inputs are already in viewer-world space. `directional` currently maps `front` to −Z, which contradicts rule 5. Tasks 3.2, 3.4 and 3.14 correct these.

---

## Spatial Engine Design

All functions live in `backend/app/spatial.py`, take `SceneObject` instances in viewer-world space and are pure (no I/O). Every function that measures something can also return a `RelationEvidence` (see "Evidence").

### Constants

All are module-level and configurable. Tests pass explicit values instead of depending on defaults.

```python
NEAR_DEFAULT_RADIUS = 2.0
AROUND_DEFAULT_RADIUS = 2.0
SEATING_CHAIR_TABLE_RADIUS = float(os.environ.get("SEATING_RADIUS", "1.5"))

DIRECTION_DEAD_ZONE = 0.05            # m; world/object-relative direction dead zone
CONTACT_TOLERANCE = 0.02              # m; max surface gap for "touching"
PENETRATION_TOLERANCE = 0.05          # m; max penetration still called "touching"
VERTICAL_RELATION_TOLERANCE = 0.05    # m; above/below and inside tolerance

SUPPORT_GAP_MIN = -0.03               # m; on_top_of vertical gap lower bound (annotation noise)
SUPPORT_GAP_MAX = 0.15                # m; on_top_of vertical gap upper bound
SUPPORT_FOOTPRINT_OVERLAP_MIN = 0.25  # fraction of the subject footprint over the support

BETWEEN_LATERAL_TOLERANCE = 0.5       # m; max perpendicular distance to the A–B segment (XZ)
SEATING_AMBIGUITY_TOLERANCE = 0.05    # m; seats within this of the best table distance are ambiguous

ON_SURFACE_VERTICAL_TOLERANCE = 0.15  # existing; on_surface behaviour preserved
OBB_VALIDATION_TOLERANCE = 1e-3       # m / radians-equivalent; corner-geometry checks
SEATING_SQUARE_ASPECT_MAX = 1.3       # long/short half-extent ratio treated as round/near-square
SEATING_CORNER_RATIO = 1.15           # side-assignment margin; below it a chair is "corner"
```

### Geometry representation

`load_catalog` derives, once per object:

- **AABB**: `min`, `max`, `center`, `dimensions` from the 8 transformed corners (existing behaviour).
- **Upright OBB** (`SceneObject.obb: UprightBox | None`), built by `build_upright_box(viewer_corners)`:
  1. Split the 8 corners into a bottom ring and a top ring by Y. Each ring must contain 4 corners whose Y values agree within `OBB_VALIDATION_TOLERANCE`.
  2. **Vertical edges:** every bottom corner has a top corner with the same X and Z (within tolerance). Otherwise the box is tilted, so `obb = None`.
  3. **Rectangle:** order the 4 bottom corners counter-clockwise in XZ. Adjacent edges must be orthogonal: `|dot(e_i, e_{i+1})| ≤ tol · |e_i| · |e_{i+1}|`. Opposite edges must have equal length within tolerance.
  4. **Consistent height:** top Y − bottom Y must be the same for all 4 vertical edges and greater than 0.
  5. If any check fails, `obb = None` and the AABB is used. `load_catalog` records a warning with the object ID.
  6. `yaw_rad` = angle of the longer footprint edge from +X toward +Z, normalised to `[0, π)`. `half_extents = (long/2, height/2, short/2)`, giving local axes û (long), Y, v̂ (short).

Only **upright** (yaw-only) prisms are supported. Arbitrarily tilted 3D OBBs are not supported. Such objects fall back to the AABB, and the fallback is recorded. The current scene has 27 of 704 boxes rotated about Y and none tilted.

Known limitations, which must be reported rather than hidden: annotation boxes approximate physical surfaces. Concave objects (L-shaped sofas, chairs with open space under the seat) appear solid. The AABB of a rotated object over-states its footprint and volume.

### Distance

```python
def center_distance(a: SceneObject, b: SceneObject) -> float
def aabb_surface_distance(a: SceneObject, b: SceneObject) -> float
def obb_surface_distance(a: SceneObject, b: SceneObject) -> float      # requires a.obb and b.obb
def bbox_surface_distance(a: SceneObject, b: SceneObject) -> float      # OBB when both valid, else AABB
def surface_distance_with_method(a, b) -> tuple[float, Literal["obb_upright", "aabb"]]
```

**`center_distance`**: `sqrt(dx² + dy² + dz²)` between centres. The result is 0 for identical centres.

**`aabb_surface_distance`**: computed per axis `i ∈ {0,1,2}`:
```
gap_i = max(0, a.min[i] − b.max[i], b.min[i] − a.max[i])
d     = sqrt(gap_0² + gap_1² + gap_2²)
```
The result is 0 when the boxes intersect or touch, and is symmetric.

**`obb_surface_distance`** is exact for two upright prisms. Each prism is a horizontal rectangle (XZ) × a vertical interval (Y), so the distance between the two convex products separates into horizontal and vertical parts:
```
vertical_gap      = max(0, a.ymin − b.ymax, b.ymin − a.ymax)
horizontal_dist   = 0                              if rectangles intersect or touch in XZ
                  = min over (vertex of one, edge of other), both directions,
                    of point-to-segment distance   otherwise
d = sqrt(horizontal_dist² + vertical_gap²)
```
The XZ intersection test uses the separating axis theorem on the 4 edge normals (2 per rectangle). An overlap of 0 counts as touching, which gives distance 0. Point-to-segment distance uses the standard clamped projection. No external geometry library is needed; the implementation is plain `math`.

**`bbox_surface_distance`** keeps its existing name and signature, so existing callers and the `distance_metric="bbox_surface"` default are unchanged. It now returns the OBB distance when both objects have a valid `obb` and the AABB distance otherwise. `surface_distance_with_method` returns the method that was actually used. The method goes into evidence as `geometry_method`.

`QueryPlan.distance_metric` values:

| Value | Function | Notes |
|---|---|---|
| `center` | `center_distance` | |
| `bbox_surface` (default) | `bbox_surface_distance` | OBB-preferred; fallback disclosed |
| `aabb_surface` | `aabb_surface_distance` | forces AABB, for comparison/debug |
| `obb_surface` | `obb_surface_distance` | `invalid` response if either object lacks `obb` |

**Penetration depth** (used by `touching`):
- For intersecting boxes, penetration is the minimum overlap length over the separating axes: Y, plus the XZ edge normals for OBB or the X and Z axes for AABB.
- For separated boxes, penetration is 0.

### Spatial predicates

Every predicate below:
- excludes `subject.object_id == reference.object_id`, which returns `False` / no match;
- operates in viewer-world space;
- returns its evidence `measurements` with the keys listed.

| Predicate | Inputs | Output | Test | Tolerances | Evidence `measurements` |
|---|---|---|---|---|---|
| `near` | subject, reference(s), radius, metric | bool | `distance(subject, ref) ≤ radius`. With several references, use the minimum over references and record the nearest `reference_id` | radius (`NEAR_DEFAULT_RADIUS` only when `plan.radius is None`) | `distance` |
| `nearest` | candidates, reference, limit, metric | ordered list | sort by `(distance, object_id)`, take `limit` | — | `distance`, `rank` |
| `overlap` | subject, reference | bool | OBB intersection (SAT, XZ) **and** Y-interval overlap when both have `obb`; otherwise AABB overlap on all 3 axes | — | `penetration` |
| `inside` | subject, reference | bool | **every one** of the subject's 8 viewer-world corners lies in the reference's local box: for OBB, transform each corner into the reference frame (û, Y, v̂) and require `|u| ≤ hu + tol`, `|y − cy| ≤ hy + tol`, `|v| ≤ hv + tol`; for AABB, `ref.min[i] − tol ≤ corner[i] ≤ ref.max[i] + tol` | tol = `VERTICAL_RELATION_TOLERANCE` | `corners_inside` (0–8), `center_inside` (0/1, informational only) |
| `touching` | subject, reference | `"touching" \| "intersecting" \| "separate"` | d = `bbox_surface_distance`; `d > CONTACT_TOLERANCE` → separate; else penetration `> PENETRATION_TOLERANCE` → intersecting; else touching | `CONTACT_TOLERANCE`, `PENETRATION_TOLERANCE` | `distance`, `penetration` |
| `above_below` | subject, reference | `"above" \| "below" \| "vertically_overlapping"` | above if `subject.min[1] ≥ reference.max[1] − VERTICAL_RELATION_TOLERANCE`; below if `subject.max[1] ≤ reference.min[1] + VERTICAL_RELATION_TOLERANCE`; if both hold (thin, coplanar boxes) or neither holds → vertically_overlapping | `VERTICAL_RELATION_TOLERANCE` | `vertical_gap = subject.min[1] − reference.max[1]` (above) or `reference.min[1] − subject.max[1]` (below), `xz_overlap_ratio` |
| `on_surface` | subject, reference | bool | **existing behaviour and API preserved**, axes corrected: `reference.max[1] ≤ subject.min[1] ≤ reference.max[1] + ON_SURFACE_VERTICAL_TOLERANCE` and AABB X-overlap and Z-overlap (strict `<`/`>`) | `ON_SURFACE_VERTICAL_TOLERANCE` | `vertical_gap` |
| `on_top_of` | subject, support | bool | `gap = subject.min[1] − support.max[1]` in `[SUPPORT_GAP_MIN, SUPPORT_GAP_MAX]` **and** `area(footprint_s ∩ footprint_r) / area(footprint_s) ≥ SUPPORT_FOOTPRINT_OVERLAP_MIN` **and** subject footprint centre (XZ) inside the support footprint. Footprints are the OBB rectangles (AABB XZ rectangles as fallback). The intersection area uses convex-polygon clipping (Sutherland–Hodgman) plus the shoelace formula | the three support constants | `vertical_gap`, `footprint_overlap_ratio`, `center_supported` (0/1) |
| `between` | target, reference A, reference B | bool | see below | `BETWEEN_LATERAL_TOLERANCE` | `t`, `perpendicular_distance`, `t_min`, `t_max` |
| `compare` | subjects, attribute, op, optional reference | ordered list / bool | see below | equality band | `value`, `reference_value` |

`on_surface` and `on_top_of` are different predicates. `on_surface` is the lenient, existing demo predicate ("objects on this table"): it accepts any footprint overlap and no penetration. `on_top_of` is support: it allows small penetration from annotation noise, requires a meaningful overlap fraction, and requires the subject's centre to be over the support. Neither predicate is the same as `near` or as `overlap`.

#### `between(target, a, b, use_extents=False)`

The test is computed in XZ only, because "between" is treated as a floor-plan relation.
```
A = (a.cx, a.cz), B = (b.cx, b.cz), P = (target.cx, target.cz)
u  = B − A;  L² = dot(u, u)
if L² < 1e-6: no match, fallback = "degenerate_segment"
t  = dot(P − A, u) / L²
d⊥ = |P − (A + t·u)|
match  ⇔  0 ≤ t ≤ 1  and  d⊥ ≤ BETWEEN_LATERAL_TOLERANCE
```
Extent refinement (`use_extents=True`):
- `r_A`, `r_B` = half-extent of each reference footprint projected onto `û = u/|u|`, i.e. `max over footprint corners of dot(corner − centre, û)`.
- `t_min = r_A/|u|`, `t_max = 1 − r_B/|u|`. The test requires `t_min ≤ t ≤ t_max`, so a target overlapping A or B is not "between".
- `r_P⊥` = the target's footprint half-extent perpendicular to `û`. The lateral test becomes `d⊥ − r_P⊥ ≤ BETWEEN_LATERAL_TOLERANCE`.
- If `t_min > t_max` (the references overlap), the result is no match with `fallback = "references_overlap"`.

With reference **sets** (e.g. "chairs between the tables and windows"), a target matches if **any** pair (a ∈ A, b ∈ B) matches. Evidence records the matching pair with the smallest `d⊥`. The pair count is capped at 400 per target; beyond the cap the response is `invalid`.

Limitation: the centre-based test ignores the target's size and the references' sizes. The refinement accounts for extents only along and across the segment, not for occlusion or height.

#### `compare`

`ComparisonSpec`:
```python
class ComparisonSpec(BaseModel):
    attribute: Literal["volume", "footprint_area", "height", "width", "depth", "distance"]
    op: Literal["greater", "less", "max", "min"]
    reference_id: str | None = None          # for greater/less against one object
    distance_to_id: str | None = None        # required when attribute == "distance"
    distance_metric: DistanceMetric = "bbox_surface"
```
Attribute values:
- `height` = `dimensions[1]` (Y).
- When `obb` is present: `width` = long footprint edge, `depth` = short footprint edge, `footprint_area` = width·depth, `volume` = footprint_area·height. These are OBB dimensions and the oriented frame is reported.
- Without `obb`: AABB X/Z extents are used, with `fallback = "aabb_dimensions"`.
- `distance` = the selected metric to `distance_to_id`.

Equality band: values within 0.01 m (lengths) or 1 % (areas, volumes) compare as equal and are reported as `equal` rather than greater/less.

Limitation: volume is the box volume, not the object volume. When any dimension < 0.02 m (rugs, paintings, windows), evidence sets `degenerate_dimension = 1` and volume comparisons for that object are flagged in `fallback`.

### Directional relationships

Three frames, never mixed:

| Frame | Basis | Status |
|---|---|---|
| **world** | right = +X, left = −X, above = +Y, below = −Y, front = +Z, behind = −Z | supported |
| **object** | reference's explicit facing vector `f` (unit XZ), up = +Y, right `r = (f_z, 0, −f_x)` | supported only when facing exists |
| **camera** | viewer camera pose | **not** part of the geometry engine |

`directional(subject, reference, direction, frame="world", dead_zone=DIRECTION_DEAD_ZONE)`:
```
δ = subject.center − reference.center
world:  right δx > dz0, left δx < −dz0, above δy > dz0, below δy < −dz0, front δz > dz0, behind δz < −dz0
object: δr = dot(δ, r), δf = dot(δ, f); right δr > dz0, left δr < −dz0, front δf > dz0, behind δf < −dz0;
        above/below identical to world (Y)
```
Facing comes **only** from an explicit field (`facing: tuple[float, float] | None`, read from an optional annotation attribute or a curated override file). It is **never** inferred from OBB yaw, because box yaw is ambiguous by 90°/180° and says nothing about which side is the front. The current dataset has no facing field. When `frame="object"` is requested without facing, the function evaluates in the world frame and records `fallback = "no_facing→world_frame"` in the evidence.

### `around(candidates, reference, radius=AROUND_DEFAULT_RADIUS, dead_zone=0.0)`

The existing radius filter and 180° gate are preserved. The angles are corrected to XZ.
```python
within = [c for c in candidates
          if c.object_id != reference.object_id
          and dead_zone < bbox_surface_distance(c, reference) <= radius]
if len(within) <= 1:
    return []
angles = sorted(
    math.degrees(math.atan2(c.center[2] - reference.center[2],
                            c.center[0] - reference.center[0])) % 360.0
    for c in within
)
circular_gaps = [angles[i + 1] - angles[i] for i in range(len(angles) - 1)]
circular_gaps.append(360.0 - angles[-1] + angles[0])
angular_coverage = 360.0 - max(circular_gaps)
return within if angular_coverage >= 180.0 else []
```
Companion `around_evidence(...)` returns, per candidate, `object_id`, `distance`, `angle_deg`, plus `angular_coverage`, `largest_gap_deg` and the classification:

| Classification | Condition |
|---|---|
| `not_near` | outside radius |
| `near_one_side` | within radius, coverage < 180° |
| `around` | within radius, coverage ≥ 180° |

Proximity alone never yields `around`.

### `analyse_seating(objects) → list[SeatingResult]`

1. **Categories** (labels are lower-cased by `load_catalog`):
   - tables: `label.startswith("table")`
   - chairs: `label.startswith("chair")` (so `high chair` is excluded unless added to the chair labels)
   - sofas: `label == "multi person sofa"`
   - Sofas are never chairs.
2. **Candidate distances:** for each seat s (chair or sofa) and table t, `(d, method) = surface_distance_with_method(s, t)`. The method is OBB when both are valid, otherwise AABB. Tables with `d ≤ SEATING_CHAIR_TABLE_RADIUS` are candidates.
3. **Assignment:** let `d_min` be the smallest candidate distance. Let `tied` be the candidates with `d − d_min ≤ SEATING_AMBIGUITY_TOLERANCE`.
   - `len(tied) == 1`: the seat is **confirmed** for that table.
   - Otherwise the seat is **ambiguous**. It goes in `ambiguous_seat_ids[seat_id] = [SeatCandidate(object_id=t, distance=d) for t in tied]` on **every** tied table's result, and it is **never** counted.
4. **Per table:**
   - `chair_ids` = confirmed chairs (sorted), `sofa_ids` = confirmed sofas (sorted), `chair_count = len(chair_ids)`.
   - `distances` covers confirmed chairs and sofas.
   - `distance_metric` is `"obb_surface"` if every confirmed distance used OBB, else `"bbox_surface"`.
5. **Angular coverage** (confirmed chairs only): XZ angles from the table centre (`atan2(dz, dx)`), sorted, circular gaps. `angular_coverage_deg = 360 − largest_gap_deg`. With fewer than 2 chairs, `angular_coverage_deg = 0.0` and `largest_gap_deg = 360.0`.
6. **Side assignment** uses the table's OBB local horizontal axes (û long, v̂ short, half-extents `hu ≥ hv`); without `obb`, the AABB X/Z axes are used with the longer axis as û and `fallback` recorded. For each confirmed chair, with `δ = chair.center − table.center` in XZ:
   ```
   a = dot(δ, û) / hu,   b = dot(δ, v̂) / hv
   |a| > SEATING_CORNER_RATIO·|b|  → side "+u" or "−u" (sign of a)   (the table's short ends)
   |b| > SEATING_CORNER_RATIO·|a|  → side "+v" or "−v" (sign of b)   (the table's long sides)
   otherwise                        → "corner"
   ```
   `side_counts` holds the counts for `+u, −u, +v, −v, corner`.
7. **Pattern** (first matching rule wins; `aspect = hu / hv`; `occupied` = non-corner sides with ≥ 1 chair; `k = len(occupied)`):

   | # | Rule | Pattern |
   |---|---|---|
   | 1 | `chair_count == 0` | `no_seating` |
   | 2 | `aspect ≤ SEATING_SQUARE_ASPECT_MAX` and `chair_count ≥ 4` and `angular_coverage_deg ≥ 270` | `surrounding` |
   | 3 | `side_counts["corner"] > chair_count / 2` | `irregular` |
   | 4 | `k == 1` | `one_sided` |
   | 5 | `k == 2` and occupied sides are opposite (`{+u,−u}` or `{+v,−v}`) | `two_sided` |
   | 6 | `k == 3` | `three_sided` |
   | 7 | `k == 4` | `four_sided` |
   | 8 | anything else (e.g. two adjacent sides) | `irregular` |

   `surrounding` is reserved for round or near-square tables (rule 2), and requires both chair count and coverage. Coverage alone never sets a pattern.
8. **Order:** results are sorted by `(-chair_count, table_id)`.

Evidence: `evidence["seating"]` = the list of `SeatingResult`. `evidence["relations"]` holds one `RelationEvidence(predicate="seated_at")` per confirmed or ambiguous seat–table pair, with `distance`, `geometry_method`, `threshold = SEATING_CHAIR_TABLE_RADIUS`, `tolerance = SEATING_AMBIGUITY_TOLERANCE`, `measurements = {angle_deg, a, b}`, and `fallback` set to `"ambiguous"` where applicable.

### Composable query execution

`QueryPlan(intent="composed", steps=[...])` adds multi-step queries. The single-intent handlers, and therefore the four demo flows, are unchanged.

```python
StepOp = Literal["select", "filter", "relate", "aggregate"]
RelatePredicate = Literal["near", "nearest", "overlap", "inside", "touching", "above", "below",
                          "on_surface", "on_top_of", "between", "around", "directional", "seated_at"]

class StepCondition(BaseModel):
    field: Literal["distance", "matched", "label", "height", "width", "depth", "volume", "footprint_area"]
    op: Literal["<=", "<", ">=", ">", "=="]
    value: float | str | bool

class QueryStep(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    op: StepOp
    input: str | None = None          # earlier step id (filter, relate subject, aggregate)
    reference: str | None = None      # earlier step id (relate)
    reference_b: str | None = None    # earlier step id (relate "between" only)
    label: str | None = None          # select: must exist in the catalog vocabulary
    object_ids: list[str] | None = None   # select: every id must exist in BY_ID
    predicate: RelatePredicate | None = None
    direction: Literal["left","right","above","below","front","behind"] | None = None
    direction_frame: Literal["world", "object"] = "world"
    radius: float | None = Field(default=None, gt=0, le=20)
    tolerance: float | None = Field(default=None, ge=0, le=1.0)
    distance_metric: DistanceMetric = "bbox_surface"
    condition: StepCondition | None = None
    agg: Literal["count", "count_by_reference", "max_by_count", "list"] | None = None
    limit: int = Field(default=100, ge=1, le=100)
```

Step types:

| op | input type | output type |
|---|---|---|
| `select` | — | `ObjectSet` |
| `filter` | `ObjectSet` (attribute/label condition) or `RelationSet` (`distance`/`matched` condition) | same as input |
| `relate` | `input: ObjectSet`, `reference: ObjectSet`, `reference_b: ObjectSet` (between) | `RelationSet` (edges with `RelationEvidence`) |
| `aggregate` | `count`: `ObjectSet`/`RelationSet` → `Scalar`; `count_by_reference`, `max_by_count`: `RelationSet` → `Ranking`; `list`: any → same | as listed |

Validation runs before execution. Any failure returns `status="invalid"` with the reason in evidence. The plan is rejected for:
- more than 8 steps;
- duplicate step ids;
- a reference to a non-earlier step id;
- an unknown `op` or `predicate` (enforced by Pydantic Literal);
- missing required fields for the op (e.g. `relate` without `predicate`/`reference`, `reference_b` outside `between`);
- type-incompatible inputs per the table;
- a `label` not in the vocabulary or an `object_id` not in `BY_ID`;
- out-of-range numbers;
- more than 20,000 subject×reference pairs for one `relate`.

Execution:
- Steps run sequentially over in-memory sets. The final step's output becomes `results`.
- If a step produces an empty set, execution stops with `status="not_found"`, and `evidence["steps"]` records each step's id, op and output count, including the step that emptied.
- `seated_at` reuses the `analyse_seating` assignment, so it counts only confirmed seats.
- The LLM may only emit this JSON. The backend never evaluates generated Python, expressions or code.

Examples:
```json
{"intent": "composed", "steps": [
  {"id": "chairs",  "op": "select", "label": "chair"},
  {"id": "windows", "op": "select", "label": "window"},
  {"id": "rel",     "op": "relate", "input": "chairs", "reference": "windows", "predicate": "near", "radius": 2.0},
  {"id": "close",   "op": "filter", "input": "rel", "condition": {"field": "distance", "op": "<=", "value": 2.0}},
  {"id": "n",       "op": "aggregate", "input": "close", "agg": "count"}
]}
```
```json
{"intent": "composed", "steps": [
  {"id": "tables", "op": "select", "label": "table"},
  {"id": "chairs", "op": "select", "label": "chair"},
  {"id": "seats",  "op": "relate", "input": "chairs", "reference": "tables", "predicate": "seated_at"},
  {"id": "best",   "op": "aggregate", "input": "seats", "agg": "max_by_count"}
]}
```

### Lightweight scene graph

`backend/app/scene_graph.py` uses plain Python structures and no graph database.

```python
@dataclass
class SceneGraph:
    scene_id: str
    catalog_hash: str                         # sha256 of labels.json + structure.json bytes
    nodes: dict[str, SceneObject]             # existing annotated objects, keyed by object_id
    edges: dict[EdgeKey, RelationEvidence]    # computed relationships
    max_edges: int = 50_000

EdgeKey = tuple[str, str, str, str | None, str]   # (predicate, subject_id, reference_id, reference_b_id, params_key)
```

- **Nodes** are the annotated objects; there is no new perception pipeline.
- **Edges** store subject ID, predicate, reference ID(s), distance, `geometry_method`, threshold/tolerance and the full `RelationEvidence`. Example: `chair_114 --near--> window_7`, `chair_114 --seated_at--> table_113`, `cup_40 --on_top_of--> table_113`.
- **On demand:** `graph.relate(predicate, subject, reference, **params)` returns the cached edge or computes it, stores it and returns it. Nothing is precomputed for all pairs.
- **Cached:** pairwise, deterministic predicates (`near`, `overlap`, `inside`, `touching`, `above_below`, `on_surface`, `on_top_of`, `directional`, `between` per pair) and pairwise surface distances. `params_key` is a canonical JSON of the parameters that affect the result: radius, tolerance, metric, frame and direction.
- **Not cached:** set-level results (`around` membership, `seating` assignment, rankings). They are recomputed from cached pairwise distances on every request because they depend on the whole candidate set.
- **Invalidation:** one graph per `(scene_id, catalog_hash)`. Reloading the catalog or changing a file changes `catalog_hash` and discards the old graph. At most 4 graphs are kept (LRU). Hitting `max_edges` clears that graph's edge cache.
- **Cross-scene isolation:** keys never omit `scene_id`. If a request's `context.scene_id` is present and differs from the loaded scene, the response is `status="invalid"` and no edges are reused.

### Evidence

Every geometric result is backed by `RelationEvidence` (model in "Data Models"). `RelationEvidence.geometry_method` takes one of `"obb_upright"`, `"aabb"`, `"center"`, `"segment_projection_xz"`, `"angular_xz"`, `"polygon_clip_xz"`. `QueryResponse.evidence` keeps its existing keys (e.g. `seating`) and adds:

| Key | Content |
|---|---|
| `coordinate_space` | `"viewer_world"` |
| `relations` | `list[RelationEvidence]`: subject/reference IDs, predicate, distance, `distance_metric`, `geometry_method`, `threshold`, `tolerance`, `measurements`, `fallback` |
| `fallbacks` | distinct fallback strings used in this response (e.g. `"obb_unavailable→aabb"`, `"no_facing→world_frame"`) |
| `ambiguities` | e.g. the seating `ambiguous_seat_ids`, multi-reference ties |
| `steps` | composed plans only: per-step id, op, output count |

Every `QueryResult` with a non-null `distance` sets `distance_metric`, `reference_id` and `coordinate_space`. `confidence` is always `null`: no scoring method is defined, and no confidence value may be invented. `answer_with_llm` receives this evidence and may only restate IDs, counts, distances and relations present in it.

---

## LLM Pipeline Design

### `parse_with_llm` (existing — extended)

History threading: when `history` is provided in `QueryRequest`, `parse_with_llm` prepends up to 10 prior turns as chat messages before the system+user prompt pair. This gives the LLM contextual awareness to resolve references like "that one" or "the same table".

```python
def parse_with_llm(
    question: str,
    labels: list[str],
    history: list[dict[str, str]] | None = None,
) -> QueryPlan | None:
    ...
    messages = [{"role": "system", "content": "You are a spatial query planner. Return only valid JSON."}]
    if history:
        messages.extend(history[-10:])   # cap at last 10 turns
    messages.append({"role": "user", "content": _prompt(question, labels)})
    ...
```

The `_QUERY_PLAN_SCHEMA.intent.enum` array must be extended to include `"seating"` and `"on_surface"`. The `_prompt()` function's intent list must also include these two values.

### `answer_with_llm` (new)

**Purpose:** Takes the structured query result and produces a grounded natural-language prose answer.

```python
def answer_with_llm(
    question: str,
    query_response_dict: dict,
    context: dict | None = None,
    history: list[dict[str, str]] | None = None,
) -> str | None:
    api_key = LLM_API_KEY
    if not api_key:
        return None

    system_prompt = (
        "You are a spatial assistant. Given a JSON query result, write a concise "
        "prose answer (1-3 sentences). Use only object IDs, labels, and distances "
        "present in the JSON. Do not invent data."
    )
    user_content = (
        f"Question: {question}\n"
        f"Result: {json.dumps(query_response_dict, default=str)}"
    )
    if context:
        user_content += f"\nContext: {json.dumps(context)}"

    messages = [{"role": "system", "content": system_prompt}]
    if history:
        messages.extend(history[-10:])
    messages.append({"role": "user", "content": user_content})

    endpoint = f"{LLM_BASE_URL}/chat/completions"
    payload = json.dumps({
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 200,
    }).encode()

    for attempt in range(2):
        try:
            response = request.urlopen(
                request.Request(endpoint, data=payload,
                                headers={"Authorization": f"Bearer {api_key}",
                                         "Content-Type": "application/json"}),
                timeout=6,
            )
            body = json.loads(response.read().decode())
            text = body["choices"][0]["message"]["content"].strip()
            return text if text else None
        except (error.URLError, TimeoutError, KeyError, ValueError, json.JSONDecodeError):
            if attempt == 1:
                return None
    return None
```

**Fallback chain in `main.py`:**
1. Call `answer_with_llm(question, response.model_dump(), context, history)`.
2. If result is a non-empty string → replace `QueryResponse.answer` with it.
3. If result is `None` or empty → keep the template answer string.

### Context Handling in `main.py`

Executed once per request, before intent routing:

```python
def _resolve_context(plan: QueryPlan, context: dict, by_id: dict) -> QueryPlan:
    selected_id = context.get("selected_object_id")
    if not selected_id:
        return plan
    if selected_id not in by_id:
        return plan                      # unknown ID — ignore silently
    context_intents = {"near", "nearest", "directional", "overlap", "on_surface"}
    if plan.intent in context_intents and plan.reference_id is None:
        return plan.model_copy(update={"reference_id": selected_id})
    if plan.intent == "seating":
        obj = by_id[selected_id]
        if obj.label.lower().startswith("table"):
            return plan.model_copy(update={"reference_id": selected_id})
        # non-table selected object → ignore for seating
    return plan
```

---

## Viewer Integration Design

### Action Dispatch

`Viewer.tsx` extracts actions from `QueryResponse.actions` and dispatches them in a fixed order:

```
Processing order: CLEAR → HIGHLIGHT → FOCUS

1. CLEAR actions:
   - setSelectedGroundTruthId(null)
   - setHighlightedIds(new Set())
   - preserve the incoming `QueryResponse` and its answer/results

2. HIGHLIGHT actions:
   - Collect all object_ids from all HIGHLIGHT actions into a Set<string>
   - Store in component state (or pass directly to rebuildGroundTruthOverlay)
   - Unknown IDs are silently skipped — no lookup error thrown

3. FOCUS actions:
   - Execute only the FIRST FOCUS action found
   - Find annotation: groundTruth.find(a => a.id === action.object_id)
   - If found: call flyToAnnotation(annotation)
   - If not found: skip silently
```

Action dispatch fires inside `applyQueryResults(response: QueryResponse)`:

```typescript
const applyQueryResults = (response: QueryResponse) => {
  setQueryResponse(response)
  const allIds = new Set<string>()
  let focusId: string | null = null

  // Process in order
  for (const action of response.actions) {
    if (action.type === 'CLEAR') {
      setSelectedGroundTruthId(null)
      allIds.clear()
    } else if (action.type === 'HIGHLIGHT') {
      for (const id of action.object_ids) allIds.add(id)
    } else if (action.type === 'FOCUS' && focusId === null) {
      focusId = action.object_id
    }
  }

  setHighlightedIds(allIds)

  if (focusId) {
    const annotation = groundTruth.find((a) => a.id === focusId)
    if (annotation) flyToAnnotation(annotation)
  }
}
```

Note: `highlightedIds` is an explicit state variable:
`useState<Set<string>>(new Set())` in `Viewer.tsx`. `applyQueryResults` replaces it
with the collected IDs after processing the response. A `CLEAR` action clears
selection and highlights but does not erase the response being displayed.

### Annotation Overlay Colour Scheme

The updated `rebuildGroundTruthOverlay` applies three distinct colour states using the following decision tree per annotation:

```
selectedId match  │ highlightedIds match │ wireframe colour │ opacity │ label colour
──────────────────┼──────────────────────┼──────────────────┼─────────┼─────────────
       yes        │       any            │   #fef08a yellow │   1.0   │ #fef08a
        no        │       yes            │   #c4b5fd light  │   1.0   │ #c4b5fd
        no        │       no             │   #a78bfa violet │  0.65   │ #e8eaf0 (off-white)
```

Selected state takes precedence over highlighted state.

The `rebuildGroundTruthOverlay` function signature remains unchanged. Only the colour constants inside it change:

```typescript
// Old:  '#38bdf8'  → New: '#a78bfa'  (default wireframe)
// Old:  '#38bdf8'  → New: '#c4b5fd'  (highlighted wireframe — was same as default before)
// Keep: '#fef08a'                     (selected wireframe — unchanged)
// New opacity 0.65 for unselected/unhighlighted annotations
```

### Gaussian Splat Highlighting — Fallback Strategy

The binary Gaussian index (`viewer_metadata.json` + `gaussian_supports.bin`) does not exist in the current repository. The `spatialIndex` state remains `null` permanently until those files are added.

Design constraints:
1. `Viewer.tsx` MUST contain a code comment at the top of the splat-highlight `useEffect` block stating: `// True per-Gaussian highlighting requires viewer_metadata.json and gaussian_supports.bin under frontend/public/data/. Without them spatialIndex is null and this effect is a no-op.`
2. The entire `useEffect` block that depends on `spatialIndex` and `selectedObjectId` for Gaussian modification remains in the code but becomes a no-op when `spatialIndex === null` (which is the current state).
3. `ObjectExplorer` renders only when `spatialIndex !== null`. Since it is currently always null, `ObjectExplorer` never renders. No UI should claim Gaussian highlighting is active.
4. When the annotation bounding box overlay IS active (i.e., `groundTruthVisible` is true or the query drove a highlight), that is the sole visual selection mechanism and is accurate for the demo.

---

## PhantomChat Component Design

`PhantomChat` is a self-contained conversational panel that replaces both `SpatialRagChat.tsx` and `ChatPanel.tsx`.

### Internal State

```typescript
interface HistoryEntry {
  role: 'user' | 'assistant'
  content: string
  scene_id: string
  timestamp: Date
  results?: QueryResult[]        // from QueryResponse when role === 'assistant'
  status?: QueryResponse['status']
}

// Internal to PhantomChat:
const [inputText, setInputText] = useState('')
const [historyEntries, setHistoryEntries] = useState<HistoryEntry[]>([])
const [busy, setBusy] = useState(false)
const [inlineError, setInlineError] = useState<string | null>(null)
```

### History Management

- Each successful query appends two `HistoryEntry` items: one with `role: 'user'` (the question text) and one with `role: 'assistant'` (the answer, with `results` and `status` attached).
- Every history entry carries the active `scene_id`. The `history` payload sent to the backend is derived from entries for the current scene, mapped to `{ role, content, scene_id }` — the `timestamp` and `results` fields are stripped before sending.
- When `historyEntries` length exceeds 20, trim by slicing: `historyEntries.slice(-20)`. Since each Q/A round adds 2 entries, this preserves the last 10 turns.
- When the active scene changes, clear the local history (or retain it separately per scene); never send turns from another scene.

### Suggested Query Chips

Four fixed chips corresponding to the four demo queries:
1. "Identify the seating arrangements"
2. "How many objects are on this table?"
3. "How many chairs are near the windows?"
4. "Find the table with the most chairs"

Clicking a chip sets `inputText` to the chip text and immediately calls `submit()`.

### Context Indicator

```tsx
{selectedObjectId && (
  <div className="context-indicator">
    <span className="eyebrow">Context</span>
    <span>{selectedObjectLabel ?? selectedObjectId} · #{selectedObjectId}</span>
    <button type="button" onClick={onClearSelection} aria-label="Clear selected object">×</button>
  </div>
)}
```

Hidden entirely (`null` render) when `selectedObjectId` is `null`.

The button calls the explicit `onClearSelection` prop. `Viewer.tsx` wires this
to clearing `selectedGroundTruthId`, `queryResponse`, and `highlightedIds`;
clearing context is local UI state and does not require a backend `CLEAR`
request.

### Result Chips

For each `QueryResult` in the response:
```tsx
<button
  type="button"
  className="chip"
  onClick={() => {
    const annotation = annotations.find((a) => a.id === item.object_id)
    if (annotation) {
      onFlyTo(annotation)
    }
  }}
>
  {item.label} #{item.object_id}
  {item.distance !== null && ` · ${item.distance.toFixed(2)} m`}
</button>
```

### Submit Behaviour

The `<textarea>` submits on Enter without Shift (for multi-line composition). No `form` submit event — the `onKeyDown` handler fires `submit()` directly. A button also triggers `submit()` on click.

---

## Scene Gallery — Availability Probe

On component mount (or when `Viewer.tsx` triggers a probe), each scene is
probed for every required asset. A scene is available only when all required
assets (`plyUrl`, `labelsUrl`, and `structureUrl`) respond successfully. Do
not infer availability from a scene ID or from the labels file alone:

```typescript
// In Viewer.tsx, useEffect on mount:
useEffect(() => {
  const probeAll = async () => {
    const entries = await Promise.allSettled(
      sceneAssets.map(async (asset) => {
        try {
          const checks = await Promise.all(
            [asset.plyUrl, asset.labelsUrl, asset.structureUrl].map(async (url) => {
              const response = await fetch(url, { method: 'HEAD' })
              return response.ok
            }),
          )
          return [asset.id, checks.every(Boolean)] as const
        } catch {
          return [asset.id, false] as const
        }
      })
    )
    const map = new Map<string, boolean>()
    for (const result of entries) {
      if (result.status === 'fulfilled') {
        map.set(result.value[0], result.value[1])
      }
    }
    setSceneAvailability(map)
  }
  void probeAll()
}, [])
```

`SceneGallery` receives the `availability` map as a prop and:
- Renders available scenes normally.
- Renders unavailable scenes with `.scene-card.unavailable` CSS class (dimmed appearance via `opacity: 0.4`) and an "unavailable" badge.
- Prevents clicking on unavailable cards (no `onSelect` call; `aria-disabled="true"`).

---

## Updated `ragApi.ts` Contract

```typescript
// History entry type
export interface HistoryEntry {
  role: 'user' | 'assistant'
  content: string
  scene_id: string
}

// Extended request
export interface QueryRequest {
  question?: string
  plan?: unknown
  context?: { selected_object_id?: string | null }
  history?: HistoryEntry[] // entries must belong to the active scene
}

// Updated action union
export type QueryAction =
  | { type: 'HIGHLIGHT'; object_ids: string[] }
  | { type: 'FOCUS'; object_id: string }
  | { type: 'CLEAR' }

// Extended response
export interface QueryResponse {
  status: 'success' | 'not_found' | 'ambiguous' | 'invalid'
  answer: string
  results: QueryResult[]
  actions: QueryAction[]
  clarification: {
    question: string
    options: { object_id: string; label?: string }[]
  } | null
  evidence: Record<string, unknown>
  plan?: unknown
}

// Updated querySpatialApi
export async function querySpatialApi(
  question: string,
  context: { selected_object_id?: string | null } = {},
  history: HistoryEntry[] = [],
): Promise<QueryResponse> {
  const response = await fetch('/api/query', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, context, history }),
  })
  if (!response.ok) {
    throw new Error(`Spatial query failed (HTTP ${response.status})`)
  }
  return response.json() as Promise<QueryResponse>
}

// New fetchSeating — SeatingResult, QueryResult, RelationEvidence and DistanceMetric
// are exactly the interfaces in "Data Models → Frontend TypeScript Interfaces".

export async function fetchSeating(): Promise<SeatingResult[]> {
  const response = await fetch('/api/scene/seating')
  if (!response.ok) {
    throw new Error(`Seating fetch failed (HTTP ${response.status})`)
  }
  return response.json() as Promise<SeatingResult[]>
}
```

**Network error handling:** Both `querySpatialApi` and `fetchSeating` let the native `fetch` rejection propagate. The `catch` block in `PhantomChat.submit()` catches both `TypeError` (network error) and `Error` (non-200 status). The error message is displayed inline in the conversation history without clearing prior entries.

---

## Demo Query Flows (End-to-End)

### Demo Query 1: "Identify the seating arrangements"

```
PhantomChat input → querySpatialApi({ question, context: {}, history })
  → POST /api/query
  → parse_with_llm → QueryPlan { intent: "seating" }
  → _resolve_context: no selected_object_id → no change
  → analyse_seating(OBJECTS) → list[SeatingResult]
  → Construct QueryResponse:
      results: [QueryResult per table]
      evidence: { seating: list[SeatingResult] }
      actions: [
        { type: "HIGHLIGHT", object_ids: [all chair_ids + table_id for each result] }
      ]
      answer: template or answer_with_llm prose
  → ragApi returns QueryResponse
  → PhantomChat calls onResults(response)
  → Viewer.applyQueryResults:
      HIGHLIGHT → setHighlightedIds(Set of all table+chair IDs)
      rebuildGroundTruthOverlay → all seating objects rendered in #c4b5fd
  → PhantomChat renders answer + result chips (one per table)
```

### Demo Query 2: "How many objects are on this table?" (with selected table)

```
User clicks table annotation in viewer
  → useViewerEngine onPointerDown raycaster hit → onGroundTruthSelect("table_42")
  → Viewer setSelectedGroundTruthId("table_42")
  → PhantomChat receives selectedObjectId="table_42"
  → Context indicator shows: "table · #table_42"

PhantomChat submit → querySpatialApi({ question, context: { selected_object_id: "table_42" }, history })
  → POST /api/query
  → parse_with_llm → QueryPlan { intent: "on_surface", reference_id: null }
  → _resolve_context: selected_object_id="table_42", intent in {"on_surface"} → reference_id = "table_42"
  → resolve("table_42") → [table object]
  → on_surface(candidate, table) for every candidate → matching objects
  → Construct QueryResponse:
      results: [matching objects]
      actions: [
        { type: "HIGHLIGHT", object_ids: [matching object ids] },
        { type: "FOCUS", object_id: "table_42" }
      ]
  → Viewer: highlight matching objects, fly to table
```

### Demo Query 3: "How many chairs are near the windows?"

```
POST /api/query
  → QueryPlan { intent: "near", reference_label: "window", target_label: "chair", radius: ≥2.0 }
  → resolve("window") → list of all window objects (multi-reference)
  → For each chair in candidates:
      nearest_window, min_dist = min(
        ((window, bbox_surface_distance(chair, window)) for window in references),
        key=lambda pair: pair[1],
      )
      if min_dist <= radius: include with distance = min_dist
  → QueryResponse:
      results: [chairs sorted by distance]
      actions: [{ type: "HIGHLIGHT", object_ids: [chair ids] }]
      evidence: { nearest_reference_id: { chair_id: nearest_window.object_id } }
  → Viewer highlights all matching chair annotations
  → SceneExplorer scrolls to first result
```

**Multi-reference near query implementation note:** The current `main.py` takes a single `reference` object. For the "near windows" query, the reference_label resolves to multiple window objects. The routing logic must be extended: when `references` has more than one item and `intent == "near"`, compute distance from each candidate to its nearest reference rather than returning `ambiguous`.

```python
# in main.py, near-intent multi-reference handling:
if plan.intent == "near" and len(references) > 1:
    effective_radius = plan.radius if plan.radius is not None else NEAR_DEFAULT_RADIUS
    matches = []
    for candidate in candidates:
        min_dist = min(bbox_surface_distance(candidate, ref) for ref in references)
        if min_dist <= effective_radius:
            matches.append((candidate, min_dist))
    matches.sort(key=lambda pair: pair[1])
```

### Demo Query 4: "Find the table with the most chairs around it"

```
POST /api/query
  → QueryPlan { intent: "seating" }
  → analyse_seating(OBJECTS) → sorted by chair_count descending, ties by table_id
  → Best table = results[0]
  → QueryResponse:
      results: [QueryResult for winning table only]
      evidence: { seating: [winning SeatingResult] }
      actions: [
        { type: "FOCUS", object_id: winning_table_id },
        { type: "HIGHLIGHT", object_ids: [winning_table_id] + winning_chair_ids }
      ]
  → Viewer: flyToAnnotation(winning table), highlight winning table + chairs
  → Annotation overlay: winning table in #fef08a (selected via FOCUS → setSelectedGroundTruthId), chairs in #c4b5fd
```

**Note:** Since FOCUS triggers `flyToAnnotation` which calls `setSelectedGroundTruthId`, the winning table's annotation will be in selected state (#fef08a yellow). The chairs remain in highlighted state (#c4b5fd light violet). This provides the visual distinction between winner table and associated chairs described in Requirement 17.5.

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Scene label propagation

*For any* `SceneAsset` passed to `TopNav`, the displayed title text must equal `asset.label`.

**Validates: Requirements 1.2**

---

### Property 2: Search filter correctness

*For any* array of `GroundTruthAnnotation` objects and any non-empty search query string `q`, every annotation in the filtered output must satisfy `annotation.label.toLowerCase().includes(q.toLowerCase()) || annotation.id.toLowerCase().includes(q.toLowerCase())`, and no annotation satisfying neither condition must appear in the output.

**Validates: Requirements 2.2**

---

### Property 3: Category dropdown completeness

*For any* array of `GroundTruthAnnotation` objects, the set of category options (excluding "All") must equal the set of distinct labels across all annotations, and they must appear in ascending alphabetical order.

**Validates: Requirements 2.3**

---

### Property 4: `on_surface` identity exclusion

*For any* `SceneObject`, `on_surface(obj, obj)` must return `False`.

**Validates: Requirements 7.2**

---

### Property 5: `on_surface` correct classification

*For any* pair of `SceneObject` instances where `subject.min[1]` is in the closed interval `[reference.max[1], reference.max[1] + 0.15]` and their XZ footprints overlap (`subject.min[0] < reference.max[0]` and `subject.max[0] > reference.min[0]` and `subject.min[2] < reference.max[2]` and `subject.max[2] > reference.min[2]`), `on_surface(subject, reference)` must return `True`. Conversely, when any one of these conditions is not satisfied and the objects are distinct, `on_surface` must return `False`.

**Validates: Requirements 7.1, 7.7**

---

### Property 6: `around` radius filter invariant

*For any* list of candidate `SceneObject` instances, reference object, and `radius`, every object in the returned list must have `bbox_surface_distance(candidate, reference) <= radius`. No object outside the radius may appear in the result.

**Validates: Requirements 8.1**

---

### Property 7: `around` angular span gating

*For any* set of candidates around a reference, if the returned list is non-empty, the angular span of those candidates' XZ angles must be ≥ 180°. If the returned list is empty (and candidates within radius exist), the angular span must be < 180°.

**Validates: Requirements 8.2**

---

### Property 8: `analyse_seating` table coverage

*For any* list of `SceneObject` instances, `analyse_seating` must return exactly one `SeatingResult` per distinct table object (objects whose label starts with "table", case-insensitive), with no duplicate `table_id` values.

**Validates: Requirements 9.1, 9.3**

---

### Property 9: `analyse_seating` chair count consistency

*For any* list of `SceneObject` instances, the `chair_count` field in each `SeatingResult` must equal the length of the `chair_ids` list in that same result.

**Validates: Requirements 9.2**

---

### Property 10: History trim invariant

*For any* `HistoryEntry` array in `PhantomChat`, after a query that would push the length past 20 entries, the resulting array length must be ≤ 20, and the content must equal the last min(20, original_length + 2) entries of the pre-trim array plus the two new entries.

**Validates: Requirements 13.6**

---

### Property 11: `querySpatialApi` error propagation

*For any* HTTP status code in the integer range [400, 599], when the `/api/query` endpoint responds with that status code, `querySpatialApi` must throw an `Error` whose `message` property contains the status code as a decimal string.

**Validates: Requirements 22.5**

---

### Property 12: `annotationFromRecord` bounding box invariant

*For any* valid `GroundTruthRecord` with eight corners containing finite coordinates, the annotation produced by `annotationFromRecord(record, rotationX)` must satisfy `annotation.min[i] <= annotation.center[i]` and `annotation.center[i] <= annotation.max[i]` for every axis `i ∈ {0, 1, 2}`.

**Validates: Requirements 28.2**

---

### Property 13: `sourcePointToViewer` round-trip identity

*For any* finite `GroundTruthSourcePoint`, applying `sourcePointToViewer(point, -Math.PI/2)` followed by the inverse transform (applying `Euler(Math.PI/2, 0, 0)`) must recover the original coordinates to within `1e-6` on each axis.

**Validates: Requirements 28.3**

---

### Property 14: `parseSpatialIndex` count invariants

*For any* valid `SpatialMetadata` and matching `ArrayBuffer`, the `LoadedSpatialIndex` returned by `parseSpatialIndex` must satisfy: `objects.length === metadata.object_count` and `totalGaussianSupports === metadata.objects.reduce((sum, o) => sum + o.gaussian_count, 0)`.

**Validates: Requirements 28.4**

---

### Property 15: Backend/frontend transform agreement

*For any* finite source point, `source_to_viewer(p)` (backend) and `sourcePointToViewer(p, -Math.PI/2)` (frontend) agree within `1e-6` on every axis, and both equal `(x, z, −y)`.

**Validates: Design "Coordinate System"**

---

### Property 16: Surface distance metric laws

*For any* two synthetic boxes A, B (axis-aligned or upright-rotated): `d(A,B) == d(B,A)`; `d ≥ 0`; `d == 0` whenever the boxes intersect or touch; `d` is unchanged by translating both boxes by the same vector and by rotating both about the Y axis by the same angle (OBB metric); `aabb_surface_distance(A,B) ≤ obb_surface_distance(A,B) + 1e-9` (each AABB contains its OBB); for axis-aligned boxes the two are equal within `1e-9`.

**Validates: Design "Distance"**

---

### Property 17: Seating confirmed-count consistency

*For any* synthetic catalog, every `SeatingResult` has `chair_count == len(chair_ids)`; no ID in `sofa_ids` or in `ambiguous_seat_ids` appears in any `chair_ids`; each confirmed chair appears in exactly one table's `chair_ids`.

**Validates: Requirements 9.2, 9.3; Design "analyse_seating"**

---

### Property 18: `between` projection bounds

*For any* target and distinct references A, B, if `between(target, A, B)` is `True` then the reported `t ∈ [0, 1]` and `perpendicular_distance ≤ BETWEEN_LATERAL_TOLERANCE`; the result is symmetric in A and B.

**Validates: Design "between"**

---

### Property 19: Composed plan safety

*For any* `steps` list that references a later or unknown step id, uses an unsupported `op`/`predicate`, or exceeds 8 steps, the response is `status="invalid"` and no predicate is evaluated.

**Validates: Design "Composable query execution"**

---

## Error Handling

### Backend Error Hierarchy

| Scenario | HTTP status | `QueryResponse.status` | `answer` |
|---|---|---|---|
| Reference not found | 200 | `not_found` | "No reference object found..." |
| Multiple references without ID | 200 | `ambiguous` | "Multiple X objects matched." |
| Unknown intent | 200 | `invalid` | "Unsupported query intent." |
| LLM parse failure | 200 | (falls back to regex parser) | normal |
| LLM answer failure | 200 | (falls back to template) | template answer |
| `GET /api/scene/seating` → no tables | 200 | (n/a — returns `[]`) | — |
| Catalog not loaded | 500 | (FastAPI default) | — |

### Frontend Error Handling

| Scenario | UI response |
|---|---|
| Splat file non-2xx | Full-screen error overlay: "Failed to load scene data (HTTP {status})" |
| Splat file 404 | Same overlay but: "Scene data not found for this scene ID." |
| `loadGroundTruth` fails | `SceneExplorer` shows error state with HTTP status or message |
| Backend unreachable | `PhantomChat` renders inline error in conversation history; prior history preserved |
| Backend non-200 on health probe | TopNav shows "disconnected" + "Backend unavailable" pill simultaneously |
| Scene probe non-2xx | `SceneGallery` marks scene card as "unavailable" |
| `fetchSeating` failure | Silently swallowed; feature degrades gracefully |

**Loading states:**
- Splat mesh loading: `.splat-loading-overlay` shows PhantomSplat wordmark + pulsing ring.
- Annotation loading: `SceneExplorer` shows skeleton rows (3 placeholder `<div>` elements with animated shimmer) while `loadGroundTruth` is in-flight.

---

## Testing Strategy

### Backend — pytest + httpx

The existing pattern in `backend/tests/` uses `pytest` with `httpx` for endpoint tests and direct function calls for unit tests. All new tests follow this pattern.

**Unit tests (new):**
- `test_on_surface` — calls `on_surface` with hand-crafted `SceneObject` instances; asserts True for valid configuration, False for identity, False when outside tolerance
- `test_on_surface_property` — generates random bounding boxes satisfying the predicate conditions; asserts `on_surface` returns True (seeded `random` + `pytest.mark.parametrize`; Y vertical, XZ footprint)
- `test_around_radius_filter` — asserts no returned candidate exceeds radius
- `test_around_angular_gate` — constructs one-sided and surrounding configurations; verifies gating
- `test_analyse_seating` — synthetic catalog fixtures; asserts table coverage, confirmed counts, no duplicate `table_id`. The real catalog is used only for structure/ID-consistency checks, never for asserting non-empty results
- Synthetic geometry suite (task 3.19): `backend/tests/fixtures_geometry.py` provides `make_box(id, label, center, size, yaw_deg=0.0)` returning a `SceneObject` built through the same corner→`load_catalog` path (source corners → `source_to_viewer` once) so tests exercise the real transform. Property tests use seeded `random` + `pytest.mark.parametrize` (no new dependency); cases cover distance, containment, contact, support, direction, between, compare, composed plans and seating
- `test_seating_pattern_precedence` — square table (aspect ≤ 1.3) with one chair per side and coverage ≥ 270° → `surrounding`; same chairs around a rectangular table → `four_sided`
- `test_answer_with_llm_no_key` — monkeypatches `LLM_API_KEY = None`; asserts `answer_with_llm(...)` returns `None`

**Integration tests (new):**
- `test_seating_endpoint` — `GET /api/scene/seating` → HTTP 200, JSON array
- `test_cors_header` — OPTIONS `/api/query` with `Origin: http://localhost:5173` → `Access-Control-Allow-Origin` present
- `test_on_surface_endpoint` — `POST /api/query` with `intent="on_surface"`, valid `reference_id` → reference not in results
- `test_context_passthrough` — `POST /api/query` with `plan.intent="on_surface"`, `context.selected_object_id=table_id` → reference resolved correctly
- `test_near_windows_chairs` — `POST /api/query` with `intent="near"`, `reference_label="window"`, `target_label="chair"`, `radius=2.0` → all results have `label="chair"`
- `test_no_fabricated_ids` — for each demo query, assert all result `object_id` values are present in `BY_ID`

### Frontend — Vitest + fast-check

**Setup additions to `package.json`:**
```json
"devDependencies": {
  "vitest": "^2.0.0",
  "fast-check": "^3.21.0",
  "@vitest/coverage-v8": "^2.0.0"
},
"scripts": {
  "test": "vitest --run"
}
```

**Property-based tests (fast-check):**

Property 12 — `annotationFromRecord` bounding box invariant:
```typescript
// Tag: Feature: phantom-splat, Property 12: annotationFromRecord bounding box invariant
fc.assert(fc.property(
  fc.record({
    ins_id: fc.string(),
    label: fc.string(),
    bounding_box: fc.array(
      fc.record({ x: fc.float({ noNaN: true }), y: fc.float({ noNaN: true }), z: fc.float({ noNaN: true }) }),
      { minLength: 8, maxLength: 8 }
    ),
  }),
  (record) => {
    const annotation = annotationFromRecord(record, -Math.PI / 2)
    for (let i = 0; i < 3; i++) {
      expect(annotation.min[i]).toBeLessThanOrEqual(annotation.center[i])
      expect(annotation.center[i]).toBeLessThanOrEqual(annotation.max[i])
    }
  }
), { numRuns: 200 })
```

Property 13 — `sourcePointToViewer` round-trip:
```typescript
// Tag: Feature: phantom-splat, Property 13: sourcePointToViewer round-trip identity
fc.assert(fc.property(
  fc.record({
    x: fc.float({ noNaN: true, noDefaultInfinity: true }),
    y: fc.float({ noNaN: true, noDefaultInfinity: true }),
    z: fc.float({ noNaN: true, noDefaultInfinity: true }),
  }),
  (point) => {
    const rotationX = -Math.PI / 2
    const forward = sourcePointToViewer(point, rotationX)
    const v = new THREE.Vector3(...forward).applyEuler(new THREE.Euler(-rotationX, 0, 0))
    expect(v.x).toBeCloseTo(point.x, 5)
    expect(v.y).toBeCloseTo(point.y, 5)
    expect(v.z).toBeCloseTo(point.z, 5)
  }
), { numRuns: 500 })
```

Property 14 — `parseSpatialIndex` count invariants:
```typescript
// Tag: Feature: phantom-splat, Property 14: parseSpatialIndex count invariants
fc.assert(fc.property(
  fc.array(fc.record({
    object_id: fc.uuid(),
    label: fc.string(),
    centroid: fc.tuple(fc.float(), fc.float(), fc.float()),
    bbox_min: fc.tuple(fc.float(), fc.float(), fc.float()),
    bbox_max: fc.tuple(fc.float(), fc.float(), fc.float()),
    bbox_extent: fc.tuple(fc.float(), fc.float(), fc.float()),
    gaussian_count: fc.nat({ max: 50 }),
    observed_views: fc.array(fc.string()),
    mean_detection_confidence: fc.float({ min: 0, max: 1 }),
    requires_duplicate_review: fc.boolean(),
  }), { minLength: 1, maxLength: 20 }),
  (objectDefs) => {
    // Build a consistent binary buffer
    const totalGaussians = objectDefs.reduce((s, o) => s + o.gaussian_count, 0)
    const binary = new Uint32Array(totalGaussians).buffer
    const metadata: SpatialMetadata = {
      scene: 'test', coordinate_system: 'viewer_world_v1',
      object_count: objectDefs.length, relationship_count: 0,
      objects: objectDefs, relationships: [],
    }
    const result = parseSpatialIndex(metadata, binary)
    expect(result.objects.length).toBe(metadata.object_count)
    expect(result.totalGaussianSupports).toBe(totalGaussians)
  }
), { numRuns: 100 })
```

Property 11 — `querySpatialApi` error propagation:
```typescript
// Tag: Feature: phantom-splat, Property 11: querySpatialApi error propagation
fc.assert(fc.property(
  fc.integer({ min: 400, max: 599 }),
  async (statusCode) => {
    global.fetch = vi.fn().mockResolvedValue({ ok: false, status: statusCode })
    await expect(querySpatialApi('test')).rejects.toThrow(statusCode.toString())
  }
), { numRuns: 200 })
```

**Unit/example tests (Vitest):**
- `annotationFromRecord` with malformed (< 8 corners) record → throws
- `loadGroundTruth` with mock HTTP 404 response → throws with HTTP status
- `PhantomChat` history trim → after 11 Q/A rounds (22 entries), length is 20
- `SceneExplorer` search filter with known label substring → only matching items returned

**Test configuration (`vitest.config.ts` or inline in `vite.config.ts`):**
```typescript
test: {
  environment: 'jsdom',
  globals: true,
  setupFiles: ['./src/test-setup.ts'],
}
```

---

## Technical Risks and Mitigations

### Risk 1 — Gaussian Support Index Absent

**Risk:** `viewer_metadata.json` and `gaussian_supports.bin` do not exist. `spatialIndex` is always `null`. `ObjectExplorer` never renders. Gaussian-level highlighting is permanently a no-op.

**Mitigation:**
- Design annotation bounding-box overlay as the primary visual selection mechanism for the demo (Requirement 25, 26).
- Document clearly in `Viewer.tsx` with a comment.
- Never show UI elements that claim Gaussian highlighting is active.
- The design is complete and demonstrable without the binary files.

### Risk 2 — LLM Provider Unavailability

**Risk:** `LLM_API_KEY` not set, or the LLM endpoint is unreachable.

**Mitigation:**
- `parse_with_llm` already returns `None` → falls through to `parse_question` regex parser.
- `answer_with_llm` returns `None` → `main.py` keeps template answer.
- All four demo queries have regex patterns in `query.py` as backstop.
- No UI element exposes whether the LLM is active.

### Risk 3 — Coordinate System Consistency

**Risk:** Backend spatial predicates and frontend annotation rendering compute positions in different coordinate spaces, causing visual misalignment between annotation boxes and the splat mesh.

**Mitigation:**
- Both transforms (`source_to_viewer` backend, `sourcePointToViewer` frontend) produce the same viewer world coordinates by design — verified by the round-trip property test (Property 13).
- `SPLAT_ROTATION_X = -Math.PI/2` in `sceneTransform.ts` applies the same rotation to the mesh.
- Property 12 (bounding box invariant) catches coordinate sign errors.
- Do not add any additional coordinate transformation in `GroundTruthOverlay.ts` or `main.py`.
- `SceneObject.min/max` and `GroundTruthAnnotation` bounds are AABBs. Backend
  surface distance, overlap, support and side assignment use the upright OBB
  (`SceneObject.obb`) when the corners validate, which is exact for yaw-only
  boxes; otherwise they fall back to AABB and record the fallback. Tilted 3D
  OBBs are not supported. Annotation boxes remain approximations of physical
  surfaces.

### Risk 4 — Multi-Reference "near windows" Query

**Risk:** The current `main.py` logic treats multiple reference matches as `ambiguous` for all intents. The "chairs near windows" query requires a multi-reference near computation.

**Mitigation:**
- Special-case `intent == "near"` with `len(references) > 1`: compute minimum distance from each candidate to any reference, rather than returning `ambiguous`.
- Keep the `ambiguous` path for other intents where multi-reference is genuinely ambiguous (e.g., `nearest` without a specified table).

### Risk 5 — `analyse_seating` Performance on Large Catalogs

**Risk:** Requirement 32.4 requires `analyse_seating` to complete within 100 ms for ≤ 2,000 objects without numpy.

**Mitigation:**
- The algorithm is O(T × C) where T = table count and C = chair count. For the Milano dataset (~10 tables, ~50 chairs), this is a few hundred `bbox_surface_distance` calls.
- `bbox_surface_distance` is pure arithmetic — no I/O, no recursion. For 2,000 objects with ~100 chairs and ~20 tables, worst case is 2,000 operations.
- No numpy required. Pure Python math is sufficient at this scale.
- Add a timing assertion in `test_analyse_seating` using `time.perf_counter`.

### Risk 6 — History Array Growth

**Risk:** Long sessions accumulate a history that grows the LLM request payload unboundedly.

**Mitigation:**
- Cap at 20 entries (10 Q/A turns) in `PhantomChat` before each request.
- Cap at 10 entries passed to `parse_with_llm` and `answer_with_llm` on the backend.
- Property 10 validates the frontend trim invariant.

### Risk 7 — Scene Gallery Probe Latency

**Risk:** Probing all 15 scenes in parallel on mount may produce 14 failed network requests (non-data scenes) which appear as console errors and slow initial load.

**Mitigation:**
- Use `HEAD` requests (smaller, no body) for every required asset (`plyUrl`,
  `labelsUrl`, and `structureUrl`), and mark a scene available only when all
  checks succeed.
- Use `Promise.allSettled` so a single failure does not block the rest.
- Mark failed probes as `unavailable: true` gracefully.
- The requests are parallelised per scene and across scenes; total latency is
  bounded by the slowest response, not the sum.

---

## Implementation Order

### Phase 1 — Frontend Redesign

Dependencies: none (pure UI changes on existing code)

1. Update `viewer.css`: swap `--hud-accent`, add `--hud-glow` and `--hud-highlight`, update derived selectors.
2. Extend `TopNav.tsx`: accept `sceneName`, `backendConnected`, `splatReady` props; add backend probe effect in `Viewer.tsx`; add "Backend unavailable" pill.
3. Create `SceneExplorer.tsx`: port `GroundTruthPanel` logic, remove debug controls, add skeleton loading state, violet selection style.
4. Create `ObjectInspector.tsx`: selected annotation details, focus/clear actions, distance display from queryResponse.
5. Create `DebugDrawer.tsx`: collapsible toggle, host RegistrationToolbar + RightSettingsSidebar content + export catalog; bottom-sheet on ≤ 720px.
6. Update `Viewer.tsx` layout: add `ObjectInspector` to right dock, `SceneExplorer` replaces `GroundTruthPanel` in left dock, `DebugDrawer` replaces inline toolbar debug elements.
7. Add `.splat-loading-overlay` and error overlay states to `Viewer.tsx` and CSS.
8. Add scene availability probe in `Viewer.tsx`; pass `availability` map to `SceneGallery`; update `SceneGallery.tsx`.

### Phase 2 — Spatial Intelligence Engine

Dependencies: Phase 1 (models.py changes touch backend only)

1. Add `SeatingResult` to `models.py`; extend `Intent` Literal; add `history` field to `QueryRequest`.
2. Add `ON_SURFACE_VERTICAL_TOLERANCE`, `NEAR_DEFAULT_RADIUS`, `AROUND_DEFAULT_RADIUS`, `SEATING_CHAIR_TABLE_RADIUS` constants to `spatial.py`.
3. Implement `on_surface` in `spatial.py`.
4. Implement `around` in `spatial.py`.
5. Implement `analyse_seating` in `spatial.py` with helper predicates.
6. Update `query.py` regex fallback to handle `seating` / `on_surface` patterns.
7. Update `llm.py` `_QUERY_PLAN_SCHEMA` and `_prompt` for new intents.
8. Add CORS middleware to `main.py`.
9. Add `GET /api/scene/seating` endpoint.
10. Add `on_surface` and `seating` routing to `POST /api/query`.
11. Add `_resolve_context` helper and call it at the start of `query()`.
12. Fix multi-reference `near` handling.
13. Distance engine: upright OBB derivation, `aabb_surface_distance`, `obb_surface_distance`, OBB-preferred `bbox_surface_distance` (tasks.md 3.12).
14. Predicates `inside`, `touching`, `above_below`, `on_top_of` (3.13); `between`, `compare`, object-relative `directional` (3.14).
15. `around` evidence and seating side classification (3.15); composed plans (3.16); scene graph (3.17); model/schema/routing/evidence integration (3.18); synthetic geometry suite (3.19).

### Phase 3 — Conversational Assistant

Dependencies: Phase 2 (needs `answer_with_llm` integration with new intents)

1. Implement `answer_with_llm` in `llm.py`.
2. Update `parse_with_llm` to accept and thread `history`.
3. Update `query()` in `main.py` to call `answer_with_llm` and substitute the answer.
4. Create `PhantomChat.tsx` with internal history state, suggested chips, context indicator, result chips, error handling.
5. Update `Viewer.tsx` to pass `selectedObjectLabel` to `PhantomChat` and wire `onResults` callback.

### Phase 4 — Interactive Viewer Integration

Dependencies: Phase 3 (action types must match new backend format)

1. Update `rebuildGroundTruthOverlay` with new colour scheme.
2. Add `highlightedIds` state to `Viewer.tsx`.
3. Update `applyQueryResults` with CLEAR → HIGHLIGHT → FOCUS dispatch logic.
4. Add Gaussian highlighting fallback comment to `Viewer.tsx`.
5. Ensure `ObjectExplorer` only renders when `spatialIndex !== null` (no change needed — existing condition already gates it).

### Phase 5 — Frontend/Backend Integration

Dependencies: Phases 1–4

1. Rewrite `ragApi.ts` with updated types (QueryAction union, history field, `fetchSeating`).
2. Wire `PhantomChat` to pass `history` in every `QueryRequest`.
3. Delete `SpatialRagChat.tsx` and `ChatPanel.tsx` after `PhantomChat` is verified.
4. Update `Viewer.tsx` imports.

### Phase 6 — Testing

Dependencies: Phases 1–5

1. Add `vitest` and `fast-check` to `package.json`; add `vite.config.ts` test section.
2. Write frontend property tests (Properties 11–14).
3. Write frontend unit/example tests.
4. Write backend unit tests for `on_surface`, `around`, `analyse_seating`.
5. Write backend integration tests for endpoints, CORS, context passthrough, demo queries.
6. Write README.md at workspace root covering all Requirement 30 items.
