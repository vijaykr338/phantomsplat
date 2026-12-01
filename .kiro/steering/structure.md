# PhantomSplat — Repository and Architecture Structure

## Architecture
Three cooperating layers:
1. Frontend workspace and 3D viewer.
2. FastAPI conversational/query API.
3. Deterministic spatial intelligence engine.

The frontend visualises, the LLM plans and explains, and the geometry backend calculates.

## Frontend
The React/TypeScript application includes:
- `Viewer.tsx` as the main viewer/workspace state owner.
- Existing Three.js and Gaussian Splatting renderer integration.
- Scene Explorer for searching and selecting annotated objects.
- PhantomChat for conversational queries and follow-ups.
- Top navigation and scene controls.
- Viewer overlays for annotations, bounding boxes, highlights, and focus.
- API client for backend communication.

Inspect the current component tree before changing layout. The Object Inspector may be removed from the visible layout in favour of full-height PhantomChat, but selection state and callbacks must remain available to the viewer and chat.

## Backend
The FastAPI backend is responsible for:
- Loading scene catalog and structure.
- Resolving objects by ID and label.
- Parsing or receiving validated query plans.
- Applying conversational context.
- Routing intents.
- Executing geometry operations and compositional steps.
- Producing structured results and evidence.
- Generating grounded answers.
- Returning viewer actions.

## Spatial engine
Depending on the current implementation, spatial operations include:
- Object and category resolution.
- Bounding-box and distance calculations.
- Surface relationships.
- Directional and vertical relationships.
- Between-object relationships.
- Near / nearest queries.
- Around and seating analysis.
- Scene graph relationship caching.
- Composable query execution and aggregation.

Before adding an operation, inspect whether an equivalent function exists. Extend and test existing code rather than duplicating geometry implementations.

## Scene graph
The scene graph is lightweight and in-memory:
- Scene objects are nodes.
- Computed spatial relations are evidence-backed edges.
- Pairwise deterministic calculations may be cached.
- Set-level analyses and rankings are not pairwise cache entries.
- Do not introduce a graph database without an explicit architectural decision.

## Viewer actions
The backend may return actions such as `HIGHLIGHT`, `FOCUS`, and `CLEAR`. The frontend maps these to visual state and camera behavior. Validate IDs against the currently loaded scene before highlighting or focusing.

## Spatial Evidence
Spatial Evidence presents actual backend execution data, not a second reasoning engine. Where available, show:
- Interpreted query / intent.
- Executed plan steps.
- Target and reference IDs.
- Predicate names.
- Result counts and IDs.
- Distance values and metric.
- Geometry method and fallback.
- Ambiguities and execution status.

Do not invent evidence fields or show illustrative values as live calculations.

## Change discipline
- Keep modules focused and avoid circular imports.
- Avoid duplicating state between viewer, chat, and Scene Explorer.
- Keep selection/highlight state in a clear existing state owner.
- Do not move geometry logic into React components.
- Do not put query-planning logic into the viewer.
- Preserve the existing renderer and scene-loading path.
