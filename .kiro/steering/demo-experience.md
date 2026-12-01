# PhantomSplat — Demo and Visual Experience Steering

## Objective
Optimise for a reliable, polished Kiroween demonstration without compromising spatial correctness.

The application should feel like a spatial intelligence workspace, not a generic chatbot with a 3D canvas.

## Visual hierarchy
1. 3D Gaussian Splatting scene is the primary visual focus.
2. PhantomChat is the primary interaction surface.
3. Spatial Evidence provides technical transparency.
4. Scene Explorer supports discovery and selection.
5. Secondary controls remain visually quiet.

Intended desktop layout:
- Left: Scene Explorer.
- Centre: large 3DGS viewer.
- Right: full-height PhantomChat.
- Spatial Evidence: drawer, expandable panel, or compact secondary view.

The Object Inspector should not occupy a permanent separate right panel if the product decision is full-height PhantomChat. Preserve underlying selection functionality.

## Viewer controls
Provide discoverable controls for:
- Bounding boxes on/off.
- Object labels on/off.
- Selective visibility for selected/query-matched objects.
- Clear highlights.
- Return to scene overview.
- Camera focus on a selected object.
- Optional orbit or saved camera views.

Every control must perform its advertised action.

## Semantic highlighting
Support configurable highlighting for query results or object groups.

Suggested palette:
- Violet: selected object / primary reference.
- Cyan: query matches.
- Amber: ambiguous relationships.
- Red: invalid, conflicting, or failed state.
- Muted grey: non-matching objects.

Use consistent colours across viewer, chat result chips, and Spatial Evidence. Preserve the photorealistic splat as the default appearance.

## Relationship visualisation
Where valid relationship evidence exists, the viewer may draw temporary connectors:
- Table to associated chairs.
- Table to objects resting on its surface.
- Window to nearby chairs.
- Object to nearest reference.

Connection lines and distance labels must derive from actual returned IDs and measurements. Never draw a relationship merely because the LLM mentioned it.

## Spatial Query Playback
If implemented, playback visualises actual backend execution steps, not hidden LLM chain-of-thought.

A playback may show candidate objects, calculated ranking/filter results, selected reference, subsequent relation operation, and final matches. Keep it concise and skippable.

## Spatial Evidence
Show actual execution evidence where available:
- Query interpretation.
- Validated plan steps.
- Operation / predicate.
- Target and reference IDs.
- Result count.
- Distance and metric.
- Geometry method and fallback.
- Ambiguities.
- Execution status.

Clearly label missing evidence. Never populate the panel with hardcoded demo numbers.

## Motion and camera
- Use smooth, short camera transitions.
- Avoid sudden jumps or motion that obscures the scene.
- Provide a reliable reset/overview action.
- Never use camera orientation to calculate spatial direction.
- Respect reduced-motion preferences where supported.

## Demo Mode
A demo mode may reset the camera, clear stale highlights, hide development controls, restore a clean initial state, expose prepared example queries, and keep Spatial Evidence accessible.

Demo Mode must use the real backend and scene data. It must not silently replace results with mock data.

## Reliability over spectacle
Prefer a few polished, tested effects. Never let animation imply an uncalculated relationship. Ensure highlights match returned IDs, labels do not obscure the scene, and loading/empty/error/disconnected states are handled. Test at the intended recording resolution.
