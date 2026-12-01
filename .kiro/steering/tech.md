# PhantomSplat — Technical Steering

## Existing stack
Preserve the repository's existing stack:
- React and TypeScript frontend.
- Three.js viewer integration with the existing Gaussian Splatting renderer.
- Python backend using FastAPI.
- Pydantic models for structured plans and API contracts.
- Existing LLM provider/configuration layer.
- Deterministic geometry and query execution in the backend.

Do not replace the existing Gaussian Splatting renderer with a generic point cloud, mesh, or placeholder viewer.

## Architecture boundaries

### Frontend / viewer
- Loads and renders the existing 3DGS scene.
- Owns selection and visualisation state.
- Sends questions, history, scene, and selected-object context to the backend.
- Executes returned viewer actions such as highlight, focus, and clear.
- Does not calculate spatial relationships.

### Conversational layer
- Converts natural-language requests into structured query plans.
- Uses relevant conversation and selected-object context.
- Selects only supported operations and valid parameters.
- Generates answers from actual backend results and evidence.
- Must not invent IDs, counts, coordinates, dimensions, distances, or relationships.

### Spatial backend
- Loads and resolves scene annotations.
- Performs deterministic geometric calculations.
- Executes validated query plans.
- Returns structured results, object IDs, measurements, evidence, ambiguities, and viewer actions.
- Is the source of truth for spatial facts.

## Geometry and coordinates
- Inspect actual loaders and transforms before changing coordinate handling.
- Source dataset convention: X right, Y back, Z up.
- Viewer convention: X right, Y up, Z forward.
- Intended source-to-viewer transform: `(x, y, z) -> (x, z, -y)`.
- Apply the transform exactly once at the established ingestion boundary.
- Backend spatial calculations use viewer-world coordinates consistently.
- Viewer-world vertical axis is Y; horizontal plane is XZ.
- Units are metres where supplied by the dataset.

Do not introduce a second transform in individual predicates or routes. Add tests when changing coordinate handling.

## Geometry rules
- Use actual annotation geometry and object IDs.
- Prefer oriented bounding-box geometry when orientation matters and supported by the representation.
- Use axis-aligned bounding-box fallback only where appropriate, and disclose it in evidence.
- Distinguish centre-to-centre from surface-to-surface distance.
- `on_surface` is not generic proximity.
- `around` is not synonymous with `near`.
- `inside` requires geometric containment.
- Directional relations use world coordinates, not camera orientation.
- Preserve ambiguity rather than silently assigning uncertain relationships.
- Never fabricate geometry for missing or malformed annotations.

## Query planning and execution
- Treat LLM output as untrusted input.
- Validate plans with existing Pydantic models and planner validation.
- Use finite supported operations and predicates.
- Keep compositional plans bounded; inspect the existing planner limit before changing it.
- Pass typed intermediate results and real IDs between steps.
- Never evaluate arbitrary generated code or expressions.
- Stop or return a clear partial/failure status when an intermediate step fails.
- Record executed steps and evidence.

## Conversational context
- Explicit references in the current question take precedence over implicit selected-object context.
- Selected-object context resolves pronouns and implicit references such as "it", "this table", or "that object".
- A selected object must not override explicit plural references such as "all tables".
- Preserve previous result IDs only when a follow-up clearly refers to them.
- If a reference is ambiguous, clarify; if wording clearly requests a group, operate on that group.

## API and testing
- Keep TypeScript interfaces, Pydantic models, and API JSON aligned.
- Preserve existing response fields unless deliberately migrating.
- Return structured status, results, evidence, ambiguities, and viewer actions.
- Never return a successful-looking answer for a failed operation.
- Avoid unnecessary dependencies, databases, vector stores, or orchestration frameworks.
- Inspect before modifying; reuse working code.
- Add geometry, planner, API, and end-to-end regression tests.
- Test real Milano Living data where available.
- Report changed files and tests actually run. Do not claim completion without verification.
