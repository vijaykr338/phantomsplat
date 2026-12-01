# Implementation Plan: PhantomSplat

## Overview

Transform the existing 3DGS RAG prototype into the PhantomSplat spatial intelligence workspace across six phases: frontend redesign, spatial engine extension, conversational assistant, viewer integration, full wiring, and testing. Each phase builds on the previous. The existing SparkRenderer/SplatMesh must be preserved throughout — never replaced.

## Tasks

- [x] 1. Phase 1 — Frontend Redesign

  - [x] 1.1 Update CSS design system in `viewer.css`
    - Replace `--hud-accent: #86efac` with `--hud-accent: #a78bfa` (spectral violet)
    - Replace `--hud-accent-ink` with `#1e1030`
    - Add `--hud-glow: rgba(167, 139, 250, 0.18)` and `--hud-highlight: #c4b5fd`
    - Update all derived selectors: `.btn.primary`, `.query-button`, `.status-dot.ready`, `.object-row:hover`, `.object-row.selected` (replace `#20352b` with `#1e1a2e`), `.chip:hover`, `.count`, focus-visible outlines
    - Add `.splat-loading-overlay` class: `position: fixed`, `z-index: 50`, dark `#101218` background, centered flex column with `.phantom-wordmark` and pulsing ring animation using `--hud-accent`
    - _Requirements: 1.6, 1.7, 5.4_

  - [x] 1.2 Extend `TopNav.tsx` with PhantomSplat branding and backend probe display
    - Accept props: `sceneName: string`, `backendConnected: boolean | null`, `splatReady: boolean`, `onReset: () => void`
    - Display wordmark "PhantomSplat" and tagline "See Beyond the Scene"
    - Replace hardcoded "Milano Living" with `sceneName` prop
    - Add connection status indicator: "connected" / "disconnected" based on `backendConnected`
    - Add "Backend unavailable" warning pill that appears simultaneously with "disconnected" indicator when `backendConnected === false`
    - Add "Reset view" control that calls `onReset`
    - Update splat status indicator from pending to ready when `splatReady` becomes `true`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.8_

  - [x] 1.3 Create `SceneExplorer.tsx` by refactoring `GroundTruthPanel`
    - Accept props: `annotations: GroundTruthAnnotation[]`, `selectedId: string | null`, `loading: boolean`, `error: string | null`, `onSelect: (id: string) => void`, `onFocus: (annotation: GroundTruthAnnotation) => void`
    - Render all annotations as a scrollable list in the left dock
    - Add text search input filtering by `label` or `id` (case-insensitive substring)
    - Add category dropdown with unique sorted labels plus an "All" option
    - Display total object count badge next to panel title
    - Display per-category summary below the title (e.g., "chair × 8, table × 3")
    - Apply spectral violet accent to selected item border and background (replace orange)
    - Show empty state: "No objects loaded for this scene." when `annotations` is empty
    - Show skeleton loading state (3 animated shimmer rows) when `loading` is `true`
    - Show error state with HTTP status or message when `error` is non-null
    - Remove "Debug mode" label, "Show" toggle, "Export processed catalogue" button, and "Compare anchor" section from this component
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 5.6_

  - [x] 1.4 Create `ObjectInspector.tsx` for the right dock
    - Accept props: `annotations: GroundTruthAnnotation[]`, `selectedId: string | null`, `queryResponse: QueryResponse | null`, `onFocus: (annotation: GroundTruthAnnotation) => void`, `onClear: () => void`
    - Display selected annotation's label, `id`, bounding box dimensions (W × H × D in metres to 2 dp), centre coordinates (X, Y, Z to 2 dp), and room assignment
    - Show empty state: "Click an object in the scene to inspect it." when `selectedId` is null
    - Provide "Focus" button calling `onFocus` with the selected annotation
    - Provide "Clear" button calling `onClear`
    - When `queryResponse` is non-null and selected annotation's `id` appears in `queryResponse.results`, display its `distance` to 2 dp if non-null
    - Replace `RightSettingsSidebar` in the right dock (preserve the component file — it moves to DebugDrawer)
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

  - [x] 1.5 Create `PhantomChat.tsx` as the unified conversational component
    - Accept props: `selectedObjectId: string | null`, `selectedObjectLabel: string | null`, `annotations: GroundTruthAnnotation[]`, `onResults: (response: QueryResponse) => void`, `onFlyTo: (annotation: GroundTruthAnnotation) => void`
    - Internal state: `inputText`, `historyEntries: HistoryEntry[]` (with `role`, `content`, `timestamp`, optional `results` and `status`), `busy`, `inlineError`
    - Render scrollable conversation history with alternating user/assistant turns and timestamps
    - Display four suggested query chips: "Identify the seating arrangements", "How many objects are on this table?", "How many chairs are near the windows?", "Find the table with the most chairs" — clicking a chip populates and immediately submits the input
    - Render result chips for each `QueryResult`: label, `object_id`, distance if non-null; clicking chip calls `onFlyTo` with matching annotation
    - When `response.status === "ambiguous"`, render clarification option chips inline in history
    - Accept multi-line text via `<textarea>`; submit on Enter (without Shift) or button press
    - Show loading indicator in history and disable submit button while query is in-flight
    - On backend error (non-200 or unreachable), display inline error in history without clearing prior entries
    - Show context indicator `"Context: {selectedObjectLabel ?? selectedObjectId} · #{selectedObjectId}"` when `selectedObjectId` is non-null; hide entirely when null
    - Include `selectedObjectId` as `context.selected_object_id` in every `QueryRequest` when non-null
    - Maintain `history` array; append completed Q/A pairs after each successful query; trim to last 20 entries when length exceeds 20; send `history` in every `QueryRequest`
    - _Requirements: 13.4, 13.5, 13.6, 21.1, 21.2, 21.3, 21.4, 21.5, 21.6, 21.7, 21.8, 21.9, 21.10, 21.11, 24.3_

  - [x] 1.6 Create `DebugDrawer.tsx` with collapsible developer tools
    - Accept all required props (anchors, captures, rotationX, orientations, registeredObjects, etc.) and callback props from the existing `GroundTruthPanel` debug section
    - Closed by default; accessible via small labelled toggle in bottom-right corner of the HUD
    - Contain `RegistrationToolbar`, capture-views controls, orientation selector (rotation X), "Export processed catalogue" button, and "Compare anchor" section
    - Accept and render `RightSettingsSidebar` content
    - On screens narrower than 720px, render as a bottom-sheet overlay rather than a side panel
    - Viewer continues to render and accept pointer events when DebugDrawer is open
    - _Requirements: 4.1, 4.2, 4.3, 4.4_

  - [x] 1.7 Update `SceneGallery.tsx` with availability probe support
    - Accept new `availability: Map<string, boolean>` prop
    - Render unavailable scenes with `.scene-card.unavailable` CSS class (opacity 0.4), "unavailable" badge, and `aria-disabled="true"`; prevent `onSelect` for unavailable cards
    - Determine availability exclusively through actual asset availability checks; do not hardcode any scene ID as available or unavailable
    - Only allow scene selection when the required assets for that scene are confirmed available
    - Handle failed or incomplete availability checks gracefully
    - Preserve existing grid layout and toggle behaviour
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

  - [x] 1.8 Update `rebuildGroundTruthOverlay` with PhantomSplat colour scheme
    - Change default annotation wireframe colour from `#38bdf8` to `#a78bfa` (spectral violet)
    - Set highlighted annotation wireframe (IDs in `highlightedIds`) to `#c4b5fd` (light violet) at opacity `1.0`
    - Keep selected annotation wireframe at `#fef08a` (yellow) at opacity `1.0` — selected takes precedence over highlighted
    - Set unselected/unhighlighted annotations to opacity `0.65`
    - Match label Sprite text colour to wireframe: yellow for selected, light violet for highlighted, off-white `#e8eaf0` for default
    - _Requirements: 25.1, 25.2, 25.3, 25.4, 25.5_

  - [x] 1.9 Restructure `Viewer.tsx` layout and add new state
    - Add state variables: `backendConnected: boolean | null`, `highlightedIds: Set<string>`, `sceneAvailability: Map<string, boolean>`, `history: HistoryEntry[]`
    - Add backend health probe `useEffect` on mount: fetch `GET /api/scene/objects`, set `backendConnected` to `true` on HTTP 200 within 5 s, `false` otherwise or on network error
    - Add scene availability probe `useEffect` on mount: `HEAD` fetch each scene asset's `labelsUrl` using `Promise.allSettled`; populate `sceneAvailability` map
    - Implement three-column layout: left dock (220–280 px) → `SceneExplorer`, centre stage → Three.js canvas, right dock (220–260 px) → `ObjectInspector`
    - Replace `GroundTruthPanel` with `SceneExplorer` in left dock
    - Replace `RightSettingsSidebar` in right dock with `ObjectInspector`
    - Add `DebugDrawer` in bottom-right corner; pass moved debug props to it
    - Replace `SpatialRagChat` / `ChatPanel` with `PhantomChat` in bottom bar
    - Add `.splat-loading-overlay` with PhantomSplat wordmark shown while `splatReady === false`; add splat error overlay per Requirement 5.5 (HTTP status in message, specific 404 text)
    - Pass `sceneName` from active scene asset label to `TopNav`
    - Add responsive CSS: hide right dock below 960px, hide left dock below 720px
    - Add `ObjectExplorer` render guard: only render when `spatialIndex !== null`
    - Add comment in Gaussian highlight `useEffect`: `// True per-Gaussian highlighting requires viewer_metadata.json and gaussian_supports.bin under frontend/public/data/. Without them spatialIndex is null and this effect is a no-op.`
    - _Requirements: 1.3, 5.1, 5.2, 5.3, 5.4, 5.5, 6.3, 23.1, 23.2, 23.3, 24.1, 24.2, 26.1, 26.2, 26.3, 26.4, 26.5_

  - [x] 1.10 Delete `ChatPanel.tsx` and `SpatialRagChat.tsx` after `PhantomChat` is integrated
    - Confirm all imports of `ChatPanel` and `SpatialRagChat` have been replaced in `Viewer.tsx`
    - Delete `frontend/src/components/ChatPanel.tsx`
    - Delete `frontend/src/components/SpatialRagChat.tsx`
    - _Requirements: 31.1, 31.2, 31.3, 31.4, 31.5_

- [ ] 2. Checkpoint — Phase 1 complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 3. Phase 2 — Spatial Intelligence Engine

  > **Coordinate convention for every Phase 2 task** (design.md "Coordinate System"): `SceneObject.min/max/center/dimensions/obb` are **viewer-world** (X right, Y up, Z forward), produced by applying `source_to_viewer (x, y, z) → (x, z, −y)` exactly once in `load_catalog`. Vertical = Y; horizontal plane = XZ; front = +Z, behind = −Z; horizontal angles = `atan2(dz, dx)`. `source_corners` stays in source space for traceability and is never read by predicates. Camera direction is never an input.

  - [x] 3.1 Extend `models.py` with new types
    - Add `SeatingPattern` Literal type: `"one_sided"`, `"two_sided"`, `"three_sided"`, `"four_sided"`, `"surrounding"`, `"irregular"`, `"no_seating"`
    - Add `SeatingResult` Pydantic model with fields: `table_id`, `table_label`, `chair_ids`, `chair_count`, `pattern`, `distances`, `angular_coverage_deg`
    - Extend `Intent` Literal to include `"seating"` and `"on_surface"`
    - Add optional `history: list[dict[str, str]] | None = None` field to `QueryRequest`
    - Confirm `SeatingResult` is importable from `main.py` without circular dependencies
    - Note: the canonical `SeatingResult` additions (`sofa_ids`, `ambiguous_seat_ids`, `distance_metric`, `largest_gap_deg`, `side_counts`) are task 3.6; all other model extensions are task 3.18
    - _Requirements: 9.2, 9.11, 18.1_

  - [x] 3.2 Correct spatial constants and `on_surface` to viewer-world axes in `spatial.py`
    - Keep `ON_SURFACE_VERTICAL_TOLERANCE = 0.15`, `NEAR_DEFAULT_RADIUS = 2.0`, `AROUND_DEFAULT_RADIUS = 2.0`, `SEATING_CHAIR_TABLE_RADIUS = float(os.environ.get("SEATING_RADIUS", "1.5"))`
    - Add the remaining constants from design.md "Constants": `DIRECTION_DEAD_ZONE = 0.05`, `CONTACT_TOLERANCE = 0.02`, `PENETRATION_TOLERANCE = 0.05`, `VERTICAL_RELATION_TOLERANCE = 0.05`, `SUPPORT_GAP_MIN = -0.03`, `SUPPORT_GAP_MAX = 0.15`, `SUPPORT_FOOTPRINT_OVERLAP_MIN = 0.25`, `BETWEEN_LATERAL_TOLERANCE = 0.5`, `SEATING_AMBIGUITY_TOLERANCE = 0.05`, `OBB_VALIDATION_TOLERANCE = 1e-3`, `SEATING_SQUARE_ASPECT_MAX = 1.3`, `SEATING_CORNER_RATIO = 1.15`
    - Keep the `on_surface(subject, reference) -> bool` API and behaviour; correct only the axes:
      - Identity guard: `False` when `subject.object_id == reference.object_id`
      - Vertical (Y): `reference.max[1] <= subject.min[1] <= reference.max[1] + ON_SURFACE_VERTICAL_TOLERANCE` (closed)
      - Horizontal footprint (XZ): `subject.min[0] < reference.max[0] and subject.max[0] > reference.min[0]` AND `subject.min[2] < reference.max[2] and subject.max[2] > reference.min[2]`
    - Reason for reopening: the current implementation reads Z as vertical and XY as horizontal, although its inputs are viewer-world
    - _Requirements: 7.1, 7.2, 7.6, 7.7, 9.5, 9.10, 10.1_

  - [x] 3.3 Write property test for `on_surface`
    - **Property 4: `on_surface` identity exclusion**: `on_surface(obj, obj)` is always `False`
    - **Property 5: `on_surface` correct classification**: synthetic `SceneObject` fixtures with controlled **Y** (vertical) and **XZ** footprints:
      - `subject.min[1]` in `[reference.max[1], reference.max[1] + 0.15]` AND XZ footprints overlap AND objects distinct → `True`
      - `subject.min[1]` outside that Y range (even if XZ overlaps) → `False`
      - XZ footprints do not overlap (even if the Y range holds) → `False`
      - Boundary cases: gap exactly `0.0` and exactly `0.15` → `True`; `0.15 + 1e-6` → `False`
    - Regression case: two objects separated only along Z (viewer depth) must not be classified as stacked
    - Fixtures come from `make_box` (task 3.19), which goes through source corners → `source_to_viewer` once; no real dataset
    - File: `backend/tests/test_spatial.py`
    - **Validates: Requirements 7.1, 7.2, 7.7**

  - [x] 3.4 Correct `around` in `spatial.py` to XZ angles
    - Keep the signature `around(candidates, reference, radius=AROUND_DEFAULT_RADIUS, dead_zone=0.0) -> list[SceneObject]` and the existing radius filter: `dead_zone < bbox_surface_distance(c, reference) <= radius`, `c.object_id != reference.object_id`
    - Angles: `math.degrees(math.atan2(c.center[2] - reference.center[2], c.center[0] - reference.center[0])) % 360.0`
    - Sort angles; compute circular gaps (including the wrap-around gap); `angular_coverage = 360.0 - max(circular_gaps)`
    - Return `within` only when `angular_coverage >= 180.0`; return `[]` when `len(within) <= 1`
    - Never use Y for angles. Proximity alone never yields `around`.
    - Reason for reopening: the current implementation uses `atan2(dy, dx)` on XY
    - Depends on: 3.12 (`bbox_surface_distance` becomes OBB-preferred)
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5_

  - [x] 3.5 Write property tests for `around`
    - **Property 6: `around` radius filter invariant**: every returned object has `bbox_surface_distance <= radius`
    - **Property 7: `around` angular span gating**: a non-empty result has XZ angular coverage ≥ 180°; an empty result with ≥ 2 candidates in radius has coverage < 180°
    - Angles computed with `math.atan2(dz, dx)` on XZ
    - Cases: chairs on one side (coverage < 180° → `[]`); chairs on opposite sides (→ returned); a candidate stacked directly above the reference (same XZ, different Y) does not change coverage
    - Seeded `random` + `pytest.mark.parametrize`; synthetic fixtures only
    - File: `backend/tests/test_spatial.py`
    - **Validates: Requirements 8.1, 8.2**

  - [x] 3.6 Implement `analyse_seating` in `spatial.py` (OBB association, ambiguity, sofa exclusion, side classification)
    - `analyse_seating(objects: list[SceneObject]) -> list[SeatingResult]`, exactly as design.md "`analyse_seating`" steps 1–8
    - Categories: tables `label.startswith("table")`; chairs `label.startswith("chair")`; sofas `label == "multi person sofa"`; sofas are never chairs
    - Association distance: `surface_distance_with_method(seat, table)`, i.e. OBB with AABB fallback; candidate tables have `d <= SEATING_CHAIR_TABLE_RADIUS`
    - Assign to the nearest table unless another candidate is within `SEATING_AMBIGUITY_TOLERANCE` of `d_min`; ambiguous seats go in `ambiguous_seat_ids[seat_id] = [SeatCandidate(object_id=table_id, distance=d), …]` on every tied table and are never counted
    - `chair_ids` = confirmed chairs only; `sofa_ids` = confirmed sofas; `chair_count == len(chair_ids)`
    - `angular_coverage_deg` / `largest_gap_deg` on XZ over confirmed chairs (`0.0` / `360.0` when fewer than 2)
    - Side assignment in the table's OBB local frame (û long, v̂ short; AABB axes as a disclosed fallback) with `SEATING_CORNER_RATIO`; fill `side_counts`
    - Pattern rules 1–8 from the design table: `surrounding` only when aspect ≤ 1.3, ≥ 4 confirmed chairs and coverage ≥ 270°; rectangular tables use occupied sides (`one_sided`/`two_sided` opposite/`three_sided`/`four_sided`); otherwise `irregular`
    - Remove the quadrant helpers `_quadrants_occupied`, `_two_sided`, `_one_sided` from the plan; replace with `_assign_side` and `_classify_pattern`
    - Sort by `(-chair_count, table_id)`; emit `RelationEvidence(predicate="seated_at")` per seat–table pair
    - Use the field name `ambiguous_seat_ids` only (`ambiguous_chair_ids` is not used anywhere)
    - `models.py`: add `SeatCandidate` and the canonical `SeatingResult` fields (`sofa_ids`, `ambiguous_seat_ids`, `distance_metric`, `largest_gap_deg`, `side_counts`) as part of this task; 3.18 does the remaining model extensions
    - Depends on: 3.12
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.8, 32.4, 32.6_

  - [x] 3.7 Write tests for `analyse_seating`
    - **Property 8: table coverage**: exactly one `SeatingResult` per table, no duplicate `table_id`
    - **Property 9 / Property 17: count consistency**: `chair_count == len(chair_ids)`; no sofa or ambiguous ID in any `chair_ids`; each confirmed chair in exactly one table
    - Example cases (synthetic, known expected pattern):
      - rectangular table, chairs on one long side → `one_sided`
      - chairs on both long sides → `two_sided`; chairs on two adjacent sides → `irregular`
      - three sides → `three_sided`; four sides → `four_sided`
      - round/square table (aspect ≤ 1.3), 4+ chairs, coverage ≥ 270° → `surrounding`; square table with 4 chairs clustered on one half → not `surrounding`
      - rotated table (yaw 70°) with chairs along its long sides → `two_sided` (proves OBB local axes are used, not world axes)
      - majority corner chairs → `irregular`; no chairs → `no_seating`
      - sofa beside a table → in `sofa_ids`, not in `chair_ids`/`chair_count`
      - chair equidistant (within 0.05 m) from two tables → in both tables' `ambiguous_seat_ids`, counted by neither
      - two nearby tables with clearly nearer chairs → each chair confirmed to its nearest table
      - empty catalog / no tables → `[]`
    - Timing: ≤ 100 ms for a synthetic 2,000-object catalog (`time.perf_counter`)
    - File: `backend/tests/test_seating.py`
    - **Validates: Requirements 9.1, 9.2, 9.3, 27.1, 32.4**

  - [x] 3.8 Update `query.py` regex fallback for new intents
    - Add regex patterns matching "seating", "arrangement" → `intent = "seating"`
    - Add regex patterns matching "on this", "on the table", "on the shelf" → `intent = "on_surface"`
    - _Requirements: 18.2_

  - [x] 3.9 Update `llm.py` query plan schema for new intents
    - Add `"seating"` and `"on_surface"` to the `intent` enum array in `_QUERY_PLAN_SCHEMA`
    - Add these two values to the intent list in the `_prompt()` function string
    - _Requirements: 18.3_

  - [x] 3.10 Add CORS middleware and `GET /api/scene/seating` endpoint to `main.py`
    - Add `CORSMiddleware` from `fastapi.middleware.cors` before all routes
    - Parse `CORS_ORIGINS` env var as comma-separated list; fall back to `["http://localhost:5173", "http://127.0.0.1:5173"]`
    - Allow methods `["GET", "POST", "OPTIONS"]` and headers `["Content-Type", "Authorization"]`
    - Add `GET /api/scene/seating` → call `analyse_seating(OBJECTS)` and return `list[SeatingResult]`; return HTTP 200 with `[]` when no tables found
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5, 20.1, 20.2, 20.3, 20.4_

  - [x] 3.11 Add intent routing and context resolution to `main.py`
    - Implement `_resolve_context(plan, context, by_id)` helper: when `selected_object_id` is a non-empty string in `by_id` and `plan.reference_id is None`, set `reference_id` for intents `{"near", "nearest", "directional", "overlap", "on_surface"}`; for `seating` intent, only apply if selected object's label starts with "table"
    - Apply `_resolve_context` at the top of the `query()` route handler
    - Represent query radius as an optional value (`None` when not explicitly supplied by the user)
    - Apply `NEAR_DEFAULT_RADIUS` only when `intent == "near"` and the client did not supply an explicit radius (`plan.radius is None`)
    - Preserve explicitly supplied radius values, including 1.0; never use equality with a hardcoded default to determine whether radius was explicitly supplied
    - Implement multi-reference near: when `intent == "near"` and multiple reference objects match `reference_label`, compute minimum `bbox_surface_distance` from each candidate to any reference; include candidate if that minimum ≤ effective radius; record the nearest `reference_id` per result
    - Add `on_surface` routing: for each candidate (excluding reference), call `on_surface(candidate, reference)` and collect matches; return `not_found` when reference cannot be resolved
    - Add `seating` routing: call `analyse_seating(OBJECTS)`; filter to single table when `reference_id` or `target_label` is specified; return sorted by `chair_count` descending with ties broken by `table_id`; include HIGHLIGHT action per seating group
    - Add unknown-intent handler: return `QueryResponse(status="invalid", answer="Unsupported query intent.")` with HTTP 200
    - Routing for the new intents (`inside`, `touching`, `above_below`, `on_top_of`, `between`, `compare`, `around`, `composed`) is task 3.18; extend `_resolve_context` to those intents there
    - _Requirements: 9.7, 9.8, 9.9, 10.2, 10.3, 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 18.4, 18.5, 18.6_

  - [x] 3.12 Implement the geometric distance engine in `spatial.py`
    - `build_upright_box(viewer_corners) -> UprightBox | None`: split bottom/top rings by Y; validate vertical edges (matching XZ per bottom/top pair), rectangle orthogonality and equal opposite edges, and consistent positive height, all within `OBB_VALIDATION_TOLERANCE`; derive `center`, `half_extents (long/2, height/2, short/2)`, `yaw_rad` and the CCW XZ `footprint`; return `None` on any failure
    - In `load_catalog`: set `SceneObject.obb` from the already-transformed corners (no second transform); append a warning per object with `obb is None`
    - `center_distance` (unchanged), `aabb_surface_distance` (per-axis gap then Euclidean; the current `bbox_surface_distance` body moves here)
    - `obb_surface_distance`: XZ rectangle distance (SAT on the 4 edge normals → 0 if intersecting/touching; else minimum vertex-to-edge distance both ways), Y interval gap, `sqrt(h² + v²)`; raise `ValueError` if either `obb` is `None`
    - `bbox_surface_distance`: same name/signature; OBB when both valid, else AABB. `surface_distance_with_method` returns `(d, "obb_upright" | "aabb")`
    - `penetration_depth(a, b)`: minimum axis overlap over Y plus the XZ separating axes; 0 when separated
    - Do not claim or implement tilted 3D OBB support; no new dependencies (plain `math`)
    - Tests in `backend/tests/test_distance.py`:
      - identical centres → `center_distance == 0`
      - separated AABBs → known value (e.g. 3-4-5 gaps); overlapping → 0; face-touching → 0; edge/corner-touching → 0
      - rotated OBB pair (45° and 0°) with hand-computed separation; rotated pair whose AABBs overlap but OBBs do not → `aabb == 0 < obb`
      - OBB intersection → 0
      - **Property 16**: symmetry, non-negativity, invariance under common translation and common Y-rotation (seeded random), `aabb ≤ obb + 1e-9`, equal for axis-aligned boxes
      - `build_upright_box` rejects a tilted box, a non-rectangular quad and inconsistent heights, and accepts all axis-aligned and yaw-rotated fixtures
      - explicit metric selection: `center`, `bbox_surface`, `aabb_surface`, `obb_surface` give the expected different values on one rotated fixture; `obb_surface` on an object without `obb` → `ValueError`
    - Depends on: 3.1
    - _Requirements: 9.5, 10.1, 32.4, 32.6; design.md "Distance", "Geometry representation"_

  - [x] 3.13 Implement `inside`, `touching`, `above_below`, `on_top_of` in `spatial.py`
    - Exactly the tests in the design.md "Spatial predicates" table: identity exclusion, viewer-world axes, configured constants, `RelationEvidence` with the listed `measurements`
    - `inside`: all 8 subject corners inside the reference's local box (OBB frame or AABB) within `VERTICAL_RELATION_TOLERANCE`; `center_inside` reported but never sufficient
    - `touching` → `"touching" | "intersecting" | "separate"` using `CONTACT_TOLERANCE` and `PENETRATION_TOLERANCE`
    - `above_below` → `"above" | "below" | "vertically_overlapping"` from Y extents with `VERTICAL_RELATION_TOLERANCE`
    - `on_top_of`: gap in `[SUPPORT_GAP_MIN, SUPPORT_GAP_MAX]`, footprint overlap ratio ≥ `SUPPORT_FOOTPRINT_OVERLAP_MIN` (Sutherland–Hodgman + shoelace on XZ footprints), subject footprint centre inside the support footprint
    - Tests in `backend/tests/test_predicates.py`, each with positive, negative and tolerance-boundary cases:
      - inside: fully contained; centre inside but one corner outside → `False`; contained within tolerance; rotated reference containing a rotated subject
      - touching vs near: gap 0.01 → touching; gap 0.03 → separate (but `near` at radius 0.5 → `True`); penetration 0.04 → touching; 0.06 → intersecting
      - above/below: gap +0.10 → above; overlap −0.04 → above (noise); −0.06 → vertically_overlapping; mirrored below cases; thin coplanar boxes → vertically_overlapping
      - on_top_of: cup on table → `True`; cup floating 0.2 m above → `False`; cup sunk 0.02 m → `True`, 0.05 m → `False`; overlap ratio 0.3 with centre over the table → `True`; ratio 0.3 with centre off the edge → `False`; ratio 0.2 → `False`; object beside a table at the same height (`near` true) → `False`
    - Depends on: 3.12
    - _Requirements: 7.1, 7.7; design.md "Spatial predicates"_

  - [x] 3.14 Implement `between`, `compare` and object-relative `directional` in `spatial.py`
    - `between(target, a, b, use_extents=False)`: XZ projection `t = dot(P−A, B−A)/dot(B−A, B−A)`, require `0 ≤ t ≤ 1` and `d⊥ ≤ BETWEEN_LATERAL_TOLERANCE`; degenerate segment → no match with `fallback="degenerate_segment"`; extent refinement (`t_min`, `t_max`, `r_P⊥`) and `fallback="references_overlap"` exactly as in the design; reference-set any-pair matching with the 400-pair cap
    - `compare(subjects, spec: ComparisonSpec, by_id)`: attributes `volume`, `footprint_area`, `height`, `width`, `depth`, `distance`; OBB dimensions preferred, `fallback="aabb_dimensions"` otherwise; equality band 0.01 m / 1 %; `degenerate_dimension` flag for any dimension < 0.02 m
    - `directional(subject, reference, direction, frame="world", dead_zone=DIRECTION_DEAD_ZONE)`: world frame right +X, left −X, above +Y, below −Y, **front +Z, behind −Z** (the current code maps front to −Z; correct it); object frame uses only `SceneObject.facing`; missing facing → evaluate in world frame and record `fallback="no_facing→world_frame"`; never derive facing from OBB yaw; no camera input
    - Tests in `backend/tests/test_predicates.py`:
      - between valid (t=0.5, d⊥=0.1); t < 0 and t > 1 → `False`; d⊥ = 0.6 → `False`; degenerate A == B; extent refinement excludes a target overlapping A; any-pair matching across reference sets; **Property 18** symmetry in A/B
      - compare: larger/smaller by volume, taller by Y height, wider using OBB width on a rotated box (AABB would give a different answer), closer/farther by selected metric, ties inside the equality band → equal, planar object flagged
      - direction: world front/behind use +Z/−Z; values inside the 0.05 m dead zone → no direction; object frame with an explicit facing rotated 90° gives a different answer from world frame; missing facing → world result + fallback recorded
    - Depends on: 3.12
    - _Requirements: design.md "between", "compare", "Directional relationships"_

  - [x] 3.15 Improve `around` evidence and seating classification
    - `around_evidence(candidates, reference, radius, dead_zone)`: per-candidate `object_id`, `distance`, `angle_deg`; plus `angular_coverage`, `largest_gap_deg`, `circular_gaps`, and classification `not_near` / `near_one_side` / `around`
    - Seating: `_assign_side` (OBB local û/v̂ with `SEATING_CORNER_RATIO`; AABB fallback disclosed) and `_classify_pattern` (rules 1–8) as used by 3.6
    - Tests (`backend/tests/test_seating.py`, `backend/tests/test_spatial.py`): rectangular table one/two/three/four sides; square table and round-approximated table (aspect ≤ 1.3) surrounding vs not; rotated rectangular table; corner-heavy arrangement → irregular; `around_evidence` classification for near-only, one-side cluster and full ring
    - Depends on: 3.4, 3.6
    - _Requirements: 8.1, 8.2, 9.4, 9.6_

  - [x] 3.16 Implement composable query plans in new `backend/app/planner.py`
    - Models in `models.py`: `StepCondition`, `QueryStep` (`op ∈ {select, filter, relate, aggregate}`, `RelatePredicate` Literal), `QueryPlan.steps` (max 8), validator requiring `steps` iff `intent == "composed"`
    - `validate_steps(steps, by_id, vocabulary)`: unique ids; inputs refer only to earlier steps; required fields per op; type compatibility (`ObjectSet` / `RelationSet` / `Scalar` / `Ranking`) per the design table; labels in the vocabulary; IDs in `BY_ID`; numeric bounds; ≤ 20,000 pairs per `relate`. On failure return `status="invalid"` with the reason
    - `execute_steps(steps, objects, graph)`: sequential in-memory execution; `relate` dispatches to the spatial predicates (`seated_at` reuses the `analyse_seating` assignment, confirmed seats only); stop at the first empty intermediate result with `status="not_found"`; `evidence["steps"]` records per-step id/op/count; never evaluate generated code or expressions
    - Tests in `backend/tests/test_planner.py`: filter followed by relationship (chairs → near windows → distance filter → count); multiple reference objects; relationship followed by ranking (`seated_at` → `max_by_count`); 9 steps → invalid; unknown op/predicate → invalid; forward reference → invalid; incompatible input type → invalid; unknown label/ID → invalid; empty intermediate → `not_found` with the step recorded; **Property 19**; evidence consistency (every result ID appears in `evidence.relations` and in `BY_ID`)
    - Depends on: 3.13, 3.14, 3.17
    - _Requirements: 18.4, 18.5; design.md "Composable query execution"_

  - [x] 3.17 Implement the lightweight scene graph in new `backend/app/scene_graph.py`
    - `SceneGraph(scene_id, catalog_hash, nodes, edges, max_edges=50_000)` using dataclasses/dicts only; nodes = existing `SceneObject`s; edges keyed by `(predicate, subject_id, reference_id, reference_b_id, params_key)` → `RelationEvidence`
    - `relate(...)` computes on demand and caches pairwise deterministic predicates and distances; set-level results (`around`, seating, rankings) are not cached
    - `catalog_hash` = sha256 of `labels.json` + `structure.json` bytes; one graph per `(scene_id, catalog_hash)`; LRU of 4; clear edges at `max_edges`; reject (`status="invalid"`) a request whose `context.scene_id` differs from the loaded scene
    - No graph database, no precomputation of all pairs, no new dependency
    - Tests in `backend/tests/test_scene_graph.py`: second identical call is a cache hit; different params → different edge; a changed `catalog_hash` gives a fresh graph; edges never shared across `scene_id`; `max_edges` eviction
    - Depends on: 3.12, 3.13
    - _Requirements: 32.4; design.md "Lightweight scene graph"_

  - [x] 3.18 Integrate new operations and evidence across models, LLM schema, regex fallback and API
    - `models.py`: `UprightBox`, `SceneObject.obb`, `SceneObject.facing`, `DistanceMetric = Literal["center","bbox_surface","aabb_surface","obb_surface"]`, extended `Intent`, `QueryPlan` (`reference_b_label`, `direction_frame`, `comparison`, `tolerance`, `steps`), `ComparisonSpec`, `QueryResult` (`distance_metric`, `coordinate_space`, `reference_id`), `RelationEvidence` (`geometry_method`, `threshold`, `tolerance`, `fallback`, `confidence: None`)
    - `llm.py`: add the new intents, `distance_metric` values, `direction_frame`, `reference_b_label`, `comparison` and `steps` to `_QUERY_PLAN_SCHEMA` and `_prompt()`; the LLM selects only supported operations and parameters; plans are validated by Pydantic plus `validate_steps` before execution
    - `query.py`: regex fallback for "inside", "touching", "on top of", "above"/"below", "between … and …", "larger/smaller/taller/wider than", "around"; existing `seating`/`on_surface` patterns unchanged
    - `main.py`: routing rows from the design routing table; `_resolve_context` extended to the new single-reference intents; every distance-bearing `QueryResult` sets `distance_metric`, `reference_id`, `coordinate_space`; `QueryResponse.evidence` adds `coordinate_space`, `relations`, `fallbacks`, `ambiguities`, `steps` while keeping existing keys (`seating`); `answer_with_llm` receives the evidence unchanged
    - Contract parity: the field names in Pydantic, the design.md TypeScript interfaces (implemented in task 9.1) and the API JSON are identical; `ambiguous_seat_ids` is the only ambiguity field name
    - The four demo query flows (design.md "Demo Query Flows") keep their intents, actions and result shapes
    - Tests in `backend/tests/test_api.py`: each new intent returns evidence with `coordinate_space="viewer_world"` and a `geometry_method`; schema enum parity between `models.Intent` and `_QUERY_PLAN_SCHEMA`; demo queries 1–4 unchanged in status/actions shape
    - Depends on: 3.11, 3.15, 3.16
    - _Requirements: 12.1, 18.1, 18.3, 18.4, 20.1, 22.1, 29.4_

  - [x] 3.19 Add the comprehensive synthetic geometry test suite
    - `backend/tests/fixtures_geometry.py`: `make_box(object_id, label, center, size, yaw_deg=0.0)` builds 8 **source-space** corners and runs them through the same code path as `load_catalog` (single `source_to_viewer`); helpers `make_table_with_chairs(...)`, `make_catalog(...)`
    - Consolidated coverage (deduplicate against 3.3/3.5/3.7/3.12–3.17; this task fills the gaps): distance, containment, contact, support, direction, between, comparisons, composed queries and seating, each with positive, negative and boundary cases
    - Property tests with seeded `random` + `pytest.mark.parametrize` (no `hypothesis` dependency): Properties 4–9 and 15–19
    - Real-scene tests check only response structure and that IDs exist in `BY_ID`; they never require a real-scene query to return non-empty results
    - `pytest` from `backend/` exits 0
    - Depends on: 3.12–3.18
    - _Requirements: 27.1, 27.2, 27.3, 27.4, 29.4_

  - [x] 3.20 Make catalog loading scene-aware so the real scene loads at runtime
    - `load_catalog` / `catalog_paths` resolve `<root>/public/assets/<scene_id>/{labels.json,structure.json}` first, then fall back to the legacy flat `<root>/public/assets/` layout; auto-detect the scene folder when exactly one candidate exists; raise a clear `FileNotFoundError` listing every path tried
    - `config.SCENE_ID` / `CATALOG_HASH`, `main.py` and the `context.scene_id` mismatch check stay consistent with the resolved scene folder name; no change to `backend/.env` and no frontend changes
    - Verify against the real data (no temp copies): `import app.main` succeeds with the real `.env`, 514 objects load, `GET /api/scene/seating` and `POST /api/query` return 200 with every result ID in `BY_ID`; the 189 malformed-record warnings are handled without failing startup
    - Tests with `tmp_path` for flat layout, scene-folder layout, auto-detect, ambiguous folders and missing files; real-scene tests use the production loader and still skip gracefully when files are missing; `pytest` from `backend/` exits 0 with no network access
    - Depends on: 3.12, 3.19
    - _Requirements: 29.4, 20.1_

- [x] 4. Checkpoint — Phase 2 complete
  - Run `pytest` from `backend/`; all Phase 2 tests (3.3, 3.5, 3.7, 3.12–3.19) pass.
  - Confirm with `grep` that no file under `backend/app/` uses `min[2]`/`max[2]` as vertical or `atan2(dy, dx)` for horizontal angles, and that `ambiguous_chair_ids` appears nowhere under `backend/` or `frontend/src/`.
  - Confirm demo queries 1–4 still return their documented intents and action shapes.
  - Ask the user if questions arise.

- [x] 5. Phase 3 — Conversational Assistant

  - [x] 5.1 Implement `answer_with_llm` in `llm.py`
    - Implement `answer_with_llm(question, query_response_dict, context=None, history=None) -> str | None`
    - Return `None` immediately when `LLM_API_KEY` is not set
    - Construct system prompt instructing grounded 1–3 sentence answer using only IDs/labels/distances from JSON
    - Build messages list: system prompt, then up to last 10 entries from `history`, then user message with question + JSON result + optional context
    - Use `urllib.request` with 6-second timeout; retry once on network failure
    - Return `None` on exception after second attempt, on empty string response, or on JSON/key error
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.6_

  - [x] 5.2 Update `parse_with_llm` to thread conversation history
    - Accept optional `history: list[dict[str, str]] | None = None` parameter
    - Prepend up to last 10 entries of `history` as prior messages in the LLM chat completion request, before the system+user prompt pair
    - _Requirements: 13.2_

  - [x] 5.3 Integrate `answer_with_llm` into `POST /api/query` in `main.py`
    - After intent routing produces `QueryResponse`, call `answer_with_llm(question, response.model_dump(), context, history)` (capped at 10 history entries)
    - If result is a non-empty string, replace `QueryResponse.answer` with it; otherwise keep the template answer
    - _Requirements: 12.5, 12.6, 13.3_

  - [x] 5.4 Wire four demo query flows end-to-end
    - Verify Demo Query 1 ("Identify the seating arrangements"): `intent = "seating"`, response includes one `QueryResult` per table, `evidence` contains full `SeatingResult` list, `actions` contains HIGHLIGHT with all chair+table IDs
    - Verify Demo Query 2 ("How many objects are on this table?" with selected table): `intent = "on_surface"` resolved via `selected_object_id` context, response includes HIGHLIGHT of on-surface objects + FOCUS on the reference table
    - Verify Demo Query 3 ("How many chairs are near the windows?"): `intent = "near"`, multi-reference window set, results list chairs with distance to nearest window ≤ radius
    - Verify Demo Query 4 ("Find the table with the most chairs around it"): `intent = "seating"`, winning table (highest `chair_count`, ties by `table_id`) in results, response includes FOCUS on winning table + HIGHLIGHT of winning table + its chairs
    - All result `object_id` values must be present in the loaded catalog (`BY_ID`)
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.6, 15.3, 15.4, 15.5, 15.6, 16.1, 16.2, 16.3, 16.4, 16.5, 17.1, 17.2, 17.3, 17.6, 29.4_

- [x] 6. Checkpoint — Phase 3 complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Phase 4 — Interactive Viewer Integration

  - [x] 7.1 Implement annotation click → context flow in `Viewer.tsx`
    - Confirm `useViewerEngine` calls `onGroundTruthSelect(id)` when a hitbox is clicked via raycaster
    - Ensure `Viewer.tsx` updates `selectedGroundTruthId` and passes it as `selectedObjectId` to `PhantomChat`
    - Resolve `selectedObjectLabel` from `groundTruth` array and pass to `PhantomChat`
    - Immediately display annotation details in `ObjectInspector` when `selectedGroundTruthId` is set
    - _Requirements: 15.1, 24.1, 24.2, 24.5_

  - [x] 7.2 Implement action dispatch in `Viewer.tsx`
    - Implement `applyQueryResults(response: QueryResponse)` function
    - Processing order: CLEAR first (set `selectedGroundTruthId` to null, `queryResponse` to null), then HIGHLIGHT (collect all `object_ids` into `Set<string>`, store in `highlightedIds` state), then FOCUS (execute only the first FOCUS action found — call `flyToAnnotation` with matching annotation)
    - Skip unknown IDs in HIGHLIGHT and FOCUS silently without throwing
    - Pass `highlightedIds` to `rebuildGroundTruthOverlay` via the existing `useEffect` dependency array
    - Wire `PhantomChat.onResults` to call `applyQueryResults`
    - When response includes CLEAR action, set `selectedGroundTruthId` to null
    - _Requirements: 23.1, 23.2, 23.3, 23.4, 23.5, 23.6, 24.6_

- [x] 8. Checkpoint — Phase 4 complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 9. Phase 5 — Frontend/Backend Integration

  - [x] 9.1 Rewrite `ragApi.ts` with updated contract
    - Add `HistoryEntry` interface: `{ role: 'user' | 'assistant'; content: string; scene_id: string }`
    - Add `DistanceMetric`, `RelationEvidence`, the extended `QueryResult` (`distance_metric`, `coordinate_space`, `reference_id`) and the canonical `SeatingResult` (`sofa_ids`, `ambiguous_seat_ids`, `distance_metric`, `largest_gap_deg`, `side_counts`) exactly as in design.md "Frontend TypeScript Interfaces"; field names must match the Pydantic models from 3.6/3.18
    - Depends on: 3.18
    - Add optional `history?: HistoryEntry[]` field to `QueryRequest` interface
    - Update `QueryAction` type to discriminated union: `{ type: 'HIGHLIGHT'; object_ids: string[] } | { type: 'FOCUS'; object_id: string } | { type: 'CLEAR' }`
    - Update `QueryResponse.actions` type to `QueryAction[]`
    - Update `querySpatialApi` to accept `history: HistoryEntry[] = []` and include it in request body
    - Throw `Error` with message including HTTP status code on non-200 response (e.g., "Spatial query failed (HTTP 503)")
    - Throw `Error` with underlying message or "Network error" string on network-level failure
    - Export `fetchSeating` function calling `GET /api/scene/seating`, returning `SeatingResult[]`; throw on non-200
    - Export `SeatingResult` interface matching backend model
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.5_

  - [x] 9.2 Write property test for `querySpatialApi` error propagation
    - **Property 11: `querySpatialApi` error propagation** — for any HTTP status in [400, 599], `querySpatialApi` must throw an `Error` whose `message` contains the status code as a decimal string
    - **Validates: Requirements 22.5**

  - [x] 9.3 Wire PhantomChat ↔ Viewer.tsx integration
    - Confirm `PhantomChat` receives `selectedObjectId` and `selectedObjectLabel` from Viewer state
    - Confirm `PhantomChat.onResults` callback triggers `applyQueryResults` in Viewer
    - Confirm `PhantomChat.onFlyTo` callback triggers `flyToAnnotation` in Viewer
    - Confirm `PhantomChat` sends `history` in every `QueryRequest` via updated `querySpatialApi`
    - Confirm `PhantomChat` sends `context.selected_object_id` when `selectedObjectId` is non-null
    - _Requirements: 13.5, 15.2, 21.10, 21.11, 24.3_

  - [x] 9.4 Wire SceneExplorer and ObjectInspector to Viewer state
    - Pass `annotations`, `selectedId`, `loading`, `error` to `SceneExplorer`; wire `onSelect` to set `selectedGroundTruthId` and call `flyToAnnotation`; wire `onFocus` to call `flyToAnnotation`
    - Pass `annotations`, `selectedId`, `queryResponse` to `ObjectInspector`; wire `onFocus` to `flyToAnnotation`; wire `onClear` to clear `selectedGroundTruthId` and `queryResponse`
    - _Requirements: 2.4, 3.3, 3.4, 15.1, 17.4_

  - [x] 9.5 Wire TopNav backend probe to `backendConnected` state
    - Confirm health probe `useEffect` in `Viewer.tsx` sets `backendConnected` correctly
    - Pass `backendConnected`, `splatReady`, `sceneName`, `onReset` props to `TopNav`
    - _Requirements: 1.3, 1.4_

- [x] 10. Checkpoint — Phase 5 complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 11. Phase 6 — Testing

  - [ ] 11.1 Add vitest and fast-check to the frontend project
    - Add `"vitest": "^2.0.0"`, `"fast-check": "^3.21.0"`, `"@vitest/coverage-v8": "^2.0.0"` to `devDependencies` in `package.json`
    - Add `"test": "vitest --run"` script to `package.json`
    - Add `test` configuration block to `vite.config.ts` (or a `vitest.config.ts`): `environment: 'jsdom'`, `globals: true`, `setupFiles: ['./src/test-setup.ts']`
    - Create `src/test-setup.ts` with any required global setup (e.g., Three.js mocks if needed)
    - _Requirements: 28.1, 28.6_

  - [ ] 11.2 Write frontend property-based tests
    - **Property 12: `annotationFromRecord` bounding box invariant** — for all valid `GroundTruthRecord` inputs with 8 finite-coordinate corners, `annotation.min[i] <= annotation.center[i] <= annotation.max[i]` for all `i ∈ {0,1,2}`; run 200 times
    - **Property 13: `sourcePointToViewer` round-trip identity** — `sourcePointToViewer(point, -Math.PI/2)` followed by inverse (`Euler(Math.PI/2, 0, 0)`) recovers original coordinates within `1e-6`; run 500 times
    - **Property 14: `parseSpatialIndex` count invariants** — `objects.length === metadata.object_count` and `totalGaussianSupports === sum of gaussian_count`; run 100 times
    - **Validates: Requirements 28.2, 28.3, 28.4**

  - [ ] 11.3 Write frontend unit/example tests
    - `annotationFromRecord` with fewer than 8 corners → throws
    - `loadGroundTruth` with mock HTTP 404 → throws with HTTP status in message
    - `PhantomChat` history trim: after 11 Q/A rounds (22 entries) the history length is 20
    - `SceneExplorer` search filter with known label substring → only matching items returned
    - _Requirements: 28.2_

  - [ ] 11.4 Write backend unit tests for new spatial functions
    - `test_on_surface`: hand-crafted objects; assert `True` for valid configuration, `False` for identity, `False` when outside vertical tolerance
    - `test_around_radius_filter`: assert no returned candidate exceeds radius
    - `test_around_angular_gate`: construct one-sided and surrounding configurations using synthetic XZ (viewer-world) positions; verify gating
    - `test_seating_analysis`: use synthetic catalog fixtures; verify table detection, chair detection, chair assignment, and deterministic results without assuming the real catalog produces non-empty results
    - `test_sofas_excluded_from_chair_count`: verify sofas are not included in `chair_ids` or `chair_count`
    - `test_ambiguous_chair_assignment`: verify chairs with multiple plausible table associations are preserved as ambiguous and are not counted toward any table
    - `test_seating_pattern_precedence`: square table (aspect ≤ 1.3), 4 chairs, one per side, coverage ≥ 270° → `"surrounding"`; the same chairs around a rectangular table (aspect > 1.3) → `"four_sided"`
    - Reuse the 3.19 fixtures; do not duplicate cases already covered by 3.3/3.5/3.7/3.12–3.19
    - `test_answer_with_llm_no_key`: monkeypatch `LLM_API_KEY = None`; assert `answer_with_llm(...)` returns `None`
    - All tests use existing `pytest` + `httpx` pattern from `backend/tests/`
    - _Requirements: 27.1, 27.2, 27.4, 27.7_

  - [ ] 11.5 Write property tests for backend spatial functions
    - **Property 4: `on_surface` identity exclusion**
    - **Property 5: `on_surface` correct classification**
    - **Property 6: `around` radius filter invariant**
    - **Property 7: `around` angular span gating**
    - **Property 8: `analyse_seating` table coverage**
    - **Property 9: `analyse_seating` chair count consistency**
    - **Properties 15–19**: transform agreement, surface distance laws, seating confirmed-count consistency, `between` projection bounds, composed plan safety
    - Use seeded `random` + `pytest.mark.parametrize` (no `hypothesis` dependency); implemented in 3.19, so this task only confirms they run in the full suite
    - **Validates: Requirements 7.1, 7.2, 7.7, 8.1, 8.2, 9.1, 9.2, 9.3**

  - [ ] 11.6 Write backend integration tests
    - `test_seating_endpoint`: `GET /api/scene/seating` → HTTP 200, JSON array
    - `test_cors_header`: OPTIONS `/api/query` with `Origin: http://localhost:5173` → `Access-Control-Allow-Origin` header present
    - `test_on_surface_endpoint`: `POST /api/query` with `intent="on_surface"`, valid `reference_id` → response results do not include the reference table itself
    - `test_context_passthrough`: `POST /api/query` with `plan.intent="on_surface"`, `context.selected_object_id=table_id` → reference resolved to that table
    - `test_near_windows_chairs`: use a controlled fixture or mocked catalog containing windows and chairs; verify all returned results have `label="chair"` and distances within the requested radius
    - `test_no_fabricated_ids`: for each demo query, assert all result `object_id` values are present in `BY_ID`
    - `test_seating_top_result`: use a controlled fixture with known table-chair associations; verify the first result has the highest unambiguous `chair_count` and evidence contains the corresponding `chair_ids`
    - Real-scene integration tests must validate response structure and ID consistency without assuming that a particular query necessarily returns non-empty results
    - _Requirements: 27.3, 27.5, 27.6, 29.1, 29.2, 29.3, 29.4_

  - [ ] 11.7 Write `README.md` at workspace root
    - Document required environment variables: `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `CORS_ORIGINS`, `SEATING_RADIUS`
    - Document how to start backend: `uvicorn app.main:app --reload` from `backend/`
    - Document how to start frontend: `npm run dev` from `frontend/`
    - Document that scene availability is determined dynamically by checking the actual required scene assets; do not hardcode a single available scene
    - Document `GET /api/scene/seating`, `POST /api/query` request format including `history` and `context.selected_object_id`, and extended `actions` format
    - State that Gaussian splat highlighting is inactive unless `viewer_metadata.json` and `gaussian_supports.bin` are placed under `frontend/public/data/`
    - Include "Demo script" section with the exact four Demo_Query strings and expected response properties
    - _Requirements: 30.1, 30.2, 30.3, 30.4, 30.5_

- [ ] 12. Final checkpoint — Ensure all tests pass
  - Run `pytest` from `backend/` and `npm run test` from `frontend/`; both must exit with code 0.
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- The existing SparkRenderer/SplatMesh must be preserved throughout all phases — never replaced
- `spatialIndex` is always `null` in the current repo (binary Gaussian index files do not exist); `ObjectExplorer` will never render until those files are added
- Scene availability must be determined dynamically through actual asset availability checks; do not hardcode scene IDs as available or unavailable
- Phase 5 wiring tasks (9.3–9.5) depend on both the component implementations (Phase 1) and the API updates (9.1) being complete
- Each task references specific requirements for traceability
- The backend `_resolve_context` logic in task 3.11 covers all context-aware intents defined in Requirement 11

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "3.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "1.4", "1.8", "3.2", "3.8", "3.9", "3.12"] },
    { "id": 2, "tasks": ["1.5", "1.6", "1.7", "3.3", "3.4", "3.6", "3.13", "3.14"] },
    { "id": 3, "tasks": ["1.9", "3.5", "3.7", "3.10", "3.15", "3.17", "5.1", "5.2"] },
    { "id": 4, "tasks": ["1.10", "3.11", "3.16"] },
    { "id": 5, "tasks": ["3.18", "5.3", "7.1"] },
    { "id": 6, "tasks": ["3.19", "5.4", "7.2", "9.1"] },
    { "id": 7, "tasks": ["3.20", "9.2", "9.3", "9.4", "9.5"] },
    { "id": 8, "tasks": ["11.1", "11.4", "11.6", "11.7"] },
    { "id": 9, "tasks": ["11.2", "11.3", "11.5"] }
  ]
}
