# Requirements Document

## Introduction

PhantomSplat is a conversational spatial intelligence workspace built on top of an existing 3D Gaussian Splatting (3DGS) RAG application. The product transforms a research prototype into a polished, premium experience that lets users explore photorealistic 3D indoor scenes captured as Gaussian splat point clouds and interrogate their spatial contents through natural language. The existing application already has a working FastAPI backend with spatial query primitives, a React/Three.js viewer using `@sparkjsdev/spark`, and annotation overlay infrastructure. PhantomSplat rebrands and extends all of this across six phases: a full UI redesign, a spatial intelligence engine extension, a conversational assistant with multi-turn history, interactive Gaussian viewer integration, full frontend/backend wiring, and a testing and deployment phase. The result must demonstrably answer four targeted demo queries against the real Milano Living dataset (scene `0001_839920`, 1,402 labelled objects across 2 rooms).

---

## Glossary

- **3DGS**: 3D Gaussian Splatting — a technique for representing a scene as a set of 3D Gaussian primitives that can be rendered in real time.
- **Annotation**: A labelled, axis-aligned bounding box loaded from `labels.json` that describes the spatial extent and label of a scene object in viewer world space.
- **Annotation_Overlay**: The Three.js group of `LineSegments` and `Sprites` rendered over the splat mesh that visually represents bounding boxes for `Annotation` objects.
- **Backend**: The FastAPI Python application located in `backend/app/`. Exposes spatial query endpoints and the LLM query pipeline.
- **Bbox_Surface_Distance**: The shortest Euclidean distance between the outer surfaces of two axis-aligned bounding boxes; zero when boxes overlap.
- **Bottom_Center**: The XZ midpoint of an object's bounding box base, at Y = `min[1]`.
- **Catalog**: The `SceneCatalog` data structure built client-side from `labels.json` and `structure.json`. Contains objects, rooms, and openings in viewer world space.
- **Chat_Panel**: The UI component that hosts the conversational assistant: input, history, results, and suggested queries.
- **Coordinate_Space**: The viewer world coordinate system — X right, Y up, Z forward (towards viewer) in metres. All positions in the backend and frontend are in this space after the source-to-viewer transform is applied.
- **Debug_Drawer**: A collapsible UI section that exposes developer-only tools (registration toolbar, capture views, orientation selector) hidden from the default PhantomSplat workspace.
- **Demo_Query**: One of four specific natural-language queries used to validate the system against real scene data: seating arrangements, objects on a selected table, chairs near windows, and table with the most chairs.
- **Gaussian_Support_Index**: The optional binary index (`viewer_metadata.json` + `gaussian_supports.bin`) that maps object IDs to per-splat Gaussian indices for true Gaussian-level highlighting. Currently absent from the repository.
- **Ground_Truth**: The set of `GroundTruthAnnotation` objects loaded from `labels.json` for the active scene. Serves as the primary object data source throughout the application.
- **Intent**: The semantic category of a spatial query as captured in `QueryPlan.intent`. Valid values: `search`, `count`, `nearest`, `near`, `directional`, `overlap`, `room_query`, `wall_query`, `opening_query`, `seating`, `on_surface`.
- **LLM**: A large language model accessed via an OpenAI-compatible chat-completion API. Configured through `LLM_API_KEY`, `LLM_BASE_URL`, and `LLM_MODEL` environment variables. Used for query planning (`parse_with_llm`) and natural-language answer generation (`answer_with_llm`). The system MUST degrade gracefully when no API key is configured.
- **On_Surface**: A spatial relationship: object A is on the surface of object B when A's `Bottom_Center` Y coordinate is in the range `[B.max[1], B.max[1] + 0.15]` and A's XZ footprint overlaps B's XZ footprint.
- **PhantomSplat**: The product name for the redesigned application. Tagline: "See Beyond the Scene."
- **QueryPlan**: The Pydantic model (`backend/app/models.py`) that encodes the parsed intent and parameters of a user question before execution.
- **QueryResponse**: The Pydantic model returned by `POST /api/query`. Contains `status`, `answer`, `results`, `actions`, `clarification`, `plan`, and `evidence`.
- **Raycaster**: A Three.js utility that tests a pointer or ray against scene geometry. Used in `useViewerEngine` for annotation selection via invisible hitbox meshes.
- **Scene_Explorer**: The refactored left-panel component in PhantomSplat that replaces the existing `GroundTruthPanel` debug UI. Presents a searchable, filterable object list styled for the PhantomSplat brand.
- **Seating_Analysis**: The backend algorithm that identifies tables, associates chairs with each table, computes chair counts, and classifies the seating arrangement pattern for each table.
- **Seating_Pattern**: A classification of how chairs are distributed around a table. Valid values: `one_sided`, `two_sided`, `three_sided`, `four_sided`, `surrounding`, `irregular`, `no_seating`.
- **Selected_Object_Id**: The `ins_id` of the annotation the user has clicked in the 3D viewer. Sent as `context.selected_object_id` in `QueryRequest` and used by the backend to resolve a reference object for context-aware queries.
- **Source_Space**: The dataset's native coordinate system: X right, Y back, Z up. Points are stored in `labels.json` in this space.
- **Splat_Mesh**: The `SplatMesh` instance from `@sparkjsdev/spark` that renders the compressed `.ply` Gaussian splat file.
- **Viewer**: The React component and associated Three.js canvas that renders the 3DGS scene and all overlays.
- **Viewer_Engine**: The `useViewerEngine` React hook that owns the Three.js scene, renderer, camera, keyboard/pointer controls, and `flyTo` animation.
- **Viewer_World**: See `Coordinate_Space`.

---

## Requirements

### Requirement 1: PhantomSplat Branding and Top Navigation

**User Story:** As a user, I want to see a polished PhantomSplat workspace when I open the app, so that the product feels premium and coherent rather than a development prototype.

#### Acceptance Criteria

1. THE TopNav_Component SHALL display the wordmark "PhantomSplat" and the tagline "See Beyond the Scene" in the header area.
2. THE TopNav_Component SHALL replace the hardcoded "Milano Living" title with the active scene's label derived from the loaded scene asset.
3. THE TopNav_Component SHALL display a backend connection status indicator that shows "connected" when `GET /api/scene/objects` returns HTTP 200 within 5 seconds of page load, and "disconnected" otherwise.
4. WHEN the splat mesh finishes loading, THE TopNav_Component SHALL update the scene status indicator from a pending state to a ready state.
5. THE TopNav_Component SHALL provide a "Reset view" control that calls `resetViewRef` to restore the camera to the default position and orientation.
6. THE Application_CSS SHALL replace the green accent variable (`--hud-accent: #86efac`) with spectral violet (`--hud-accent: #a78bfa`) and define a complementary glow variable (`--hud-glow: rgba(167, 139, 250, 0.18)`) used for hover and selection states.
7. THE Application_CSS SHALL retain all existing dark charcoal background variables (`--hud-bg: #171b24`, `--hud-bg-solid: #161922`) and border variables.
8. WHEN the backend returns HTTP 4xx or 5xx on initial connection check, or when the fetch itself throws a network error, THE TopNav_Component SHALL simultaneously display both: the connection status indicator showing "disconnected" AND a "Backend unavailable" warning pill in the header area. These two indicators SHALL appear together and are not mutually exclusive.

---

### Requirement 2: Scene Explorer Panel

**User Story:** As a user, I want a searchable panel listing all objects in the loaded scene, so that I can browse, filter, and select objects for inspection or as chat context.

#### Acceptance Criteria

1. THE Scene_Explorer_Component SHALL render all `GroundTruthAnnotation` objects from the active scene as a scrollable list in the left dock.
2. THE Scene_Explorer_Component SHALL provide a text search input that filters list items by matching the annotation's `label` or `id` as a case-insensitive substring.
3. THE Scene_Explorer_Component SHALL provide a category dropdown populated with the unique sorted labels from the loaded annotations, including an "All" option.
4. WHEN the user selects an item in the list, THE Scene_Explorer_Component SHALL emit the annotation's `id` as the `selectedGroundTruthId` state and trigger `flyToAnnotation` to focus the camera on that object.
5. THE Scene_Explorer_Component SHALL display the total object count as a badge next to the panel title.
6. THE Scene_Explorer_Component SHALL group object counts by label category and display a summary (e.g., "chair × 8, table × 3") below the panel title.
7. WHEN the `groundTruth` array is empty, THE Scene_Explorer_Component SHALL display an empty state message: "No objects loaded for this scene."
8. THE Scene_Explorer_Component SHALL apply the spectral violet accent colour to the selected item's border and background, replacing the existing orange selection style.
9. THE Scene_Explorer_Component SHALL remove the "Debug mode" eyebrow label, the "Show" visibility toggle, the "Export processed catalogue" button, and the "Compare anchor" section from the user-facing panel; these SHALL be moved to the Debug_Drawer.
10. WHEN annotations are loading, THE Scene_Explorer_Component SHALL display a skeleton loading state.

---

### Requirement 3: Selected Object Inspector Panel

**User Story:** As a user, I want to see detailed information about the annotation I have selected in the viewport, so that I can understand an object's spatial properties before asking questions about it.

#### Acceptance Criteria

1. THE Object_Inspector_Component SHALL render in the right dock and display the selected annotation's label, `id`, bounding box dimensions (W × H × D in metres to two decimal places), centre coordinates (X, Y, Z to two decimal places), and room assignment.
2. WHEN no annotation is selected, THE Object_Inspector_Component SHALL display an empty state: "Click an object in the scene to inspect it."
3. THE Object_Inspector_Component SHALL provide a "Focus" button that calls `flyToAnnotation` for the currently selected annotation.
4. THE Object_Inspector_Component SHALL provide a "Clear" button that sets `selectedGroundTruthId` to `null` and clears `queryResponse`.
5. WHEN `queryResponse` is non-null and the selected annotation's `id` appears in `queryResponse.results`, THE Object_Inspector_Component SHALL display the annotation's distance (metres, two decimal places) from the query reference if `distance` is non-null.
6. THE Object_Inspector_Component SHALL replace the existing `RightSettingsSidebar` component, which SHALL be preserved but accessible only through the Debug_Drawer.

---

### Requirement 4: Debug Drawer

**User Story:** As a developer, I want access to calibration and development tools without cluttering the main workspace, so that the demo UI is clean while tooling remains accessible.

#### Acceptance Criteria

1. THE Debug_Drawer_Component SHALL be a collapsible panel, closed by default, accessible via a small labelled toggle in the bottom-right corner of the HUD.
2. THE Debug_Drawer_Component SHALL contain the `RegistrationToolbar` (manual object placement), the capture-views controls, the orientation selector (rotation X), the "Export processed catalogue" button, and the "Compare anchor" debug section from the original `GroundTruthPanel`.
3. WHEN the Debug_Drawer_Component is open, THE Viewer SHALL continue to render and accept pointer events normally.
4. IF the Debug_Drawer_Component is opened on a screen narrower than 720px, THEN THE Debug_Drawer_Component SHALL render as a bottom sheet overlay rather than a side panel.

---

### Requirement 5: Responsive Layout and States

**User Story:** As a user on any device, I want the workspace to remain usable and legible, so that the demo works on a laptop, an external monitor, or a tablet in landscape mode.

#### Acceptance Criteria

1. THE Application_Layout SHALL use a desktop-first three-column grid: left dock (220–280 px), centre stage (flex), right dock (220–260 px).
2. WHEN the viewport width is below 960px, THE Application_Layout SHALL hide the right dock and collapse the bottom bar to a single column.
3. WHEN the viewport width is below 720px, THE Application_Layout SHALL hide the left dock and show only the splat canvas and the Chat_Panel.
4. THE Application_Layout SHALL define a loading state: whilst the splat mesh is loading, THE Viewer SHALL display a full-screen overlay with the PhantomSplat wordmark and a loading indicator.
5. WHEN the splat file URL returns a non-2xx HTTP status, THE Viewer SHALL display an error state: "Failed to load scene data (HTTP {status})". As a specific case, WHEN the status is 404, THE Viewer SHALL display: "Scene data not found for this scene ID."
6. WHEN annotations fail to load, THE Scene_Explorer_Component SHALL display an error state with the HTTP status or error message.

---

### Requirement 6: Scene Gallery

**User Story:** As a user, I want to switch between available scenes from a gallery, so that I can explore different environments.

#### Acceptance Criteria

1. THE Scene_Gallery_Component SHALL display all 15 scene assets defined in `sceneAssets.ts`.
2. WHEN a scene asset's `labels.json` returns a non-2xx HTTP status or the fetch throws a network error, THE Scene_Gallery_Component SHALL mark that scene card with an "unavailable" badge and prevent selection.
3. WHEN the user selects an available scene, THE Viewer SHALL unload the current splat and begin loading the new scene's `.ply` file.
4. THE Scene_Gallery_Component SHALL show scene `0001_839920` as "Scene 0001 · Available" and all other scenes that lack data files as visually dimmed with the "unavailable" badge.
5. THE Scene_Gallery_Component SHALL preserve the existing grid layout and toggle behaviour.

---

### Requirement 7: ON Surface Spatial Relationship

**User Story:** As a user, I want to ask what objects are on a specific piece of furniture, so that I can understand what is placed on a table or shelf.

#### Acceptance Criteria

1. THE Spatial_Engine SHALL define an `on_surface` function in `spatial.py` that accepts a subject `SceneObject` and a reference `SceneObject` and returns `True` when: the subject's `Bottom_Center` Y coordinate is in the closed range `[reference.max[1], reference.max[1] + 0.15]`, AND the subject's X extents overlap the reference's X extents (i.e., `subject.min[0] < reference.max[0]` and `subject.max[0] > reference.min[0]`), AND the subject's Z extents overlap the reference's Z extents.
2. THE `on_surface` function SHALL return `False` for the reference object itself.
3. THE Spatial_Engine SHALL expose an `on_surface` intent in `QueryPlan` with no additional parameters beyond `reference_id` or `reference_label`.
4. WHEN the `on_surface` intent is routed in `main.py` and a reference object is resolved, THE Backend SHALL return all `SceneObject` instances for which `on_surface(candidate, reference)` is `True`.
5. WHEN the `on_surface` intent is routed in `main.py` and no reference object can be resolved (reference_id not in catalog and reference_label matches no objects), THE Backend SHALL return `QueryResponse(status="not_found", answer="No reference object found for this query.", results=[])`.
6. THE `on_surface` vertical tolerance of 0.15 m SHALL be a named constant `ON_SURFACE_VERTICAL_TOLERANCE` in `spatial.py`.
7. FOR ALL pairs of scene objects where the vertical tolerance is 0.0 m (object resting exactly on the surface), the `on_surface` function SHALL return `True` given matching XZ footprint overlap.

---

### Requirement 8: AROUND Spatial Relationship

**User Story:** As a user, I want to ask which objects are surrounding a reference object, so that I can understand spatial groupings like chairs around a table.

#### Acceptance Criteria

1. THE Spatial_Engine SHALL define an `around` function in `spatial.py` that accepts a list of candidate `SceneObject` instances, a reference `SceneObject`, and a configurable `radius` parameter (default 2.0 m), and returns the subset of candidates whose `Bbox_Surface_Distance` to the reference is ≤ `radius`.
2. THE `around` function SHALL compute the angular span: for each candidate returned by step 1, compute the angle (in degrees) from the reference centre to the candidate's XZ centre. The function SHALL return the full candidate list when the angular span of those candidates around the reference is ≥ 180 degrees, and an empty list otherwise.
3. THE angular span computation SHALL use `math.atan2` on the XZ plane and SHALL normalise angles to [0°, 360°).
4. THE `around` function SHALL accept `dead_zone: float = 0.0` to exclude candidates within that distance from the reference centre.
5. THE AROUND_DEFAULT_RADIUS constant SHALL be defined as `2.0` in `spatial.py`.

---

### Requirement 9: Seating Analysis

**User Story:** As a user, I want to ask about seating arrangements in the scene, so that I can understand how dining areas, work areas, or living areas are configured.

#### Acceptance Criteria

1. THE Seating_Engine SHALL define a `analyse_seating` function in `spatial.py` that accepts the full object list and returns a list of `SeatingResult` records, one per table object found in the scene.
2. THE `SeatingResult` model SHALL contain: `table_id` (str), `table_label` (str), `chair_ids` (list[str]), `chair_count` (int), `pattern` (`Seating_Pattern` literal), `distances` (dict mapping chair_id to float), `angular_coverage_deg` (float).
3. THE Seating_Engine SHALL identify table objects as any `SceneObject` whose `label` starts with `"table"` (case-insensitive).
4. THE Seating_Engine SHALL identify chair objects as any `SceneObject` whose `label` starts with `"chair"` (case-insensitive) or equals `"multi person sofa"` (case-insensitive).
5. WHEN associating chairs with tables, THE Seating_Engine SHALL assign each chair to the table with the minimum `Bbox_Surface_Distance`, provided that distance is ≤ the constant `SEATING_CHAIR_TABLE_RADIUS` (default 1.5 m) defined in `spatial.py`.
6. THE Seating_Engine SHALL classify the `Seating_Pattern` for each table using the following ordered precedence — the first matching condition wins: (1) `no_seating` when `chair_count` is 0; (2) `surrounding` when `chair_count` ≥ 4 and angular span ≥ 270°; (3) `four_sided` when chair centres span four arcs around the table (one per quadrant with at least one chair); (4) `three_sided` when three quadrants are occupied; (5) `two_sided` when chair centres cluster into two arcs each ≤ 90° and separated by ≥ 90°; (6) `one_sided` when all chair centres fall within a 90° arc around the table; (7) `irregular` for all other distributions. `surrounding` takes precedence over `four_sided` when both conditions are met.
7. THE Backend SHALL expose `GET /api/scene/seating` that returns a list of `SeatingResult` records for all tables in the loaded catalog.
8. WHEN the `seating` intent is routed in `main.py` and no reference object is specified, THE Backend SHALL return all `SeatingResult` records sorted by `chair_count` descending.
9. WHEN the `seating` intent is routed and `target_label` is set to a specific table label or `reference_id` refers to a table, THE Backend SHALL return only the `SeatingResult` for that table.
10. THE `SEATING_CHAIR_TABLE_RADIUS` constant SHALL be configurable via the `SEATING_RADIUS` environment variable, falling back to `1.5` if unset.
11. THE `SeatingResult` model SHALL be defined in `models.py` and SHALL be importable in `main.py` without circular dependencies.

---

### Requirement 10: Improved NEAR Query Threshold

**User Story:** As a user, I want "near" queries to use a sensible default distance that fits a living-room scale scene, so that results match my intuition.

#### Acceptance Criteria

1. THE Backend SHALL define a constant `NEAR_DEFAULT_RADIUS` equal to `2.0` m in `spatial.py`.
2. THE `QueryPlan.radius` field default SHALL remain `1.0` m in `models.py` for backward compatibility with existing clients, but THE Backend `main.py` SHALL apply `NEAR_DEFAULT_RADIUS` when `intent == "near"` and the client did not explicitly supply a `radius`.
3. WHEN the LLM parser produces a `near` plan without an explicit radius, THE Backend SHALL apply `NEAR_DEFAULT_RADIUS`.
4. THE `bbox_surface_distance` function SHALL continue to be the distance metric used for all `near` and `nearest` queries.

---

### Requirement 11: Backend Context Handling

**User Story:** As a user, I want queries I make after clicking an object to automatically use that object as context, so that I can ask "what's on this?" without typing the object name.

#### Acceptance Criteria

1. THE Backend `main.py` SHALL read `request.context.get("selected_object_id")` for every incoming `QueryRequest`.
2. WHEN `context.selected_object_id` is a non-empty string and `plan.reference_id` is `None`, THE Backend SHALL set `plan.reference_id` to `context.selected_object_id` before executing the query.
3. WHEN `context.selected_object_id` refers to an object ID not present in `BY_ID`, THE Backend SHALL ignore it and proceed with the original plan.
4. THE change in Requirement 11 acceptance criterion 2 SHALL apply for the following intents: `near`, `nearest`, `directional`, `overlap`, `on_surface`.
5. WHEN `intent` is `seating` and `context.selected_object_id` refers to a table object, THE Backend SHALL return only the `SeatingResult` for that table.
6. WHEN `intent` is `seating` and `context.selected_object_id` refers to an object whose label does not start with "table" (case-insensitive), THE Backend SHALL ignore `selected_object_id` and proceed with the full `analyse_seating` result.

---

### Requirement 12: LLM Natural-Language Answer Generation

**User Story:** As a user, I want the assistant to answer my questions in natural language rather than template strings, so that the experience feels like a conversation rather than a database query.

#### Acceptance Criteria

1. THE LLM_Module SHALL define an `answer_with_llm` function in `llm.py` that accepts: `question: str`, `query_response_dict: dict` (the serialised `QueryResponse`), and `context: dict` (optional), and returns a natural-language `str` prose answer.
2. THE `answer_with_llm` function SHALL construct a prompt that provides the query results as structured JSON and instructs the LLM to produce a concise, grounded explanation without inventing object IDs, distances, or labels not present in the results.
3. WHEN `LLM_API_KEY` is not set, THE `answer_with_llm` function SHALL return `None` and THE Backend SHALL use the existing template answer string.
4. THE `answer_with_llm` function SHALL apply a timeout of 6 seconds and retry once on network failure before returning `None`.
5. WHEN `answer_with_llm` returns a non-null answer, THE Backend SHALL replace `QueryResponse.answer` with the LLM-generated prose before returning the response to the client.
6. THE Backend SHALL validate that the LLM-generated answer is a non-empty string before substituting it; IF the LLM returns an empty string or raises an exception, THEN THE Backend SHALL fall back to the template answer.

---

### Requirement 13: Conversation History

**User Story:** As a user, I want the assistant to remember earlier turns in our conversation, so that I can follow up on previous questions without repeating context.

#### Acceptance Criteria

1. THE `QueryRequest` model SHALL accept an optional `history` field of type `list[dict[str, str]]`, where each dict contains `role` ("user" or "assistant") and `content` (str).
2. WHEN `history` is non-empty and `LLM_API_KEY` is set, THE `parse_with_llm` function SHALL prepend the history entries as prior messages in the LLM chat completion request, up to a maximum of 10 prior turns.
3. THE `answer_with_llm` function SHALL include `history` (capped at 10 turns) in the LLM messages to allow contextually appropriate answers that reference prior turns.
4. THE Frontend `PhantomChat_Component` SHALL maintain a `history` array in component state and append each completed question/answer pair after every successful query.
5. THE Frontend `PhantomChat_Component` SHALL send the `history` array in every `QueryRequest` payload.
6. WHEN the `history` array exceeds 20 entries, THE Frontend `PhantomChat_Component` SHALL trim the oldest entries, keeping the 20 most recent.

---

### Requirement 14: Four Demo Queries — Seating Arrangements

**User Story:** As a demo presenter, I want to submit "Identify the seating arrangements" and receive a complete seating analysis, so that the product's core capability is immediately evident.

#### Acceptance Criteria

1. WHEN the user submits "Identify the seating arrangements", THE Backend LLM parser SHALL return a `QueryPlan` with `intent = "seating"`.
2. WHEN `intent = "seating"` with no reference constraint, THE Backend SHALL execute `analyse_seating` against the full object list and return all `SeatingResult` records.
3. THE `QueryResponse` for this query SHALL include: `results` containing one `QueryResult` per table (with `object_id` = `table_id` and `label` from actual `labels.json`), `evidence` containing the full `SeatingResult` list, and `actions` containing one `HIGHLIGHT` action per seating group listing all chair and table IDs.
4. THE `QueryResponse.answer` SHALL be a prose string that names each table, its chair count, and its pattern classification (LLM-generated when key is set, template otherwise).
5. THE Frontend SHALL highlight all table and chair annotations identified in the seating results in the `Annotation_Overlay` using the `highlightedIds` mechanism in `rebuildGroundTruthOverlay`.
6. THE seating analysis SHALL return only real object IDs present in the loaded `labels.json`; THE Backend SHALL never fabricate object IDs.

---

### Requirement 15: Four Demo Queries — Objects on a Selected Table

**User Story:** As a demo presenter, I want to select a table in the viewport and ask "How many objects are on this table?", so that I can demonstrate context-aware spatial queries.

#### Acceptance Criteria

1. WHEN the user clicks a table annotation in the 3D viewport, THE Viewer SHALL set `selectedGroundTruthId` to that annotation's `id`.
2. WHEN the user submits "How many objects are on this table?" with a non-null `selectedGroundTruthId`, THE Frontend SHALL send `context: { selected_object_id: selectedGroundTruthId }` in the `QueryRequest`.
3. THE Backend SHALL resolve the `selected_object_id` as the reference object per Requirement 11 and route the query to the `on_surface` handler.
4. THE Backend `on_surface` handler SHALL apply the `on_surface` function (Requirement 7) and return all matching objects.
5. THE `QueryResponse.answer` SHALL state the count of on-surface objects and list their labels (LLM-generated prose when key is set).
6. THE `QueryResponse` SHALL include a `HIGHLIGHT` action listing the on-surface object IDs and a `FOCUS` action targeting the reference table.
7. THE Frontend SHALL highlight matching object annotations and focus the camera on the reference table in response to the returned actions.

---

### Requirement 16: Four Demo Queries — Chairs Near Windows

**User Story:** As a demo presenter, I want to submit "How many and what kind of chairs are near the windows?", so that I can demonstrate multi-object spatial proximity queries.

#### Acceptance Criteria

1. WHEN the user submits "How many and what kind of chairs are near the windows?", THE Backend LLM parser SHALL return a `QueryPlan` with `intent = "near"`, `reference_label = "window"`, `target_label = "chair"`, and `radius ≥ 2.0` m.
2. THE Backend SHALL resolve all window objects as the reference set and compute `Bbox_Surface_Distance` from each chair to its nearest window.
3. THE Backend SHALL return all chair objects with `Bbox_Surface_Distance` to the nearest window ≤ `radius`.
4. THE `QueryResponse.results` SHALL list each matching chair with its `object_id`, `label`, and `distance` to the nearest window in metres.
5. THE `QueryResponse.answer` SHALL state the total count of matching chairs and their distinct label variants (e.g., "armchair", "dining chair") in prose.
6. THE Frontend SHALL highlight all matching chair annotations and scroll the Scene_Explorer list to the first result.

---

### Requirement 17: Four Demo Queries — Table with Most Chairs

**User Story:** As a demo presenter, I want to submit "Find the table with the most chairs around it" and have the camera fly to that table, so that I can demonstrate result-driven camera navigation.

#### Acceptance Criteria

1. WHEN the user submits "Find the table with the most chairs around it", THE Backend LLM parser SHALL return a `QueryPlan` with `intent = "seating"`.
2. THE Seating_Engine SHALL evaluate all tables and return them sorted by `chair_count` descending, with ties broken by `table_id` ascending (lexicographic); THE Backend SHALL select the first result as the winning table.
3. THE `QueryResponse` SHALL include: a `FOCUS` action targeting the winning table's `object_id`, a `HIGHLIGHT` action listing the winning table and all its associated chair IDs.
4. THE Frontend SHALL call `flyToAnnotation` with the annotation matching the `FOCUS` action's `object_id`.
5. THE Frontend SHALL highlight the winning table in a distinct accent colour (spectral violet) and its chairs in a secondary highlight (semi-transparent violet) in the `Annotation_Overlay`.
6. THE `QueryResponse.answer` SHALL name the winning table, its chair count, and the pattern classification in prose.

---

### Requirement 18: QueryPlan Seating and On_Surface Intents

**User Story:** As a backend developer, I want `QueryPlan` and all routing logic to support the two new intents, so that the system is extensible without touching existing intent paths.

#### Acceptance Criteria

1. THE `Intent` type alias in `models.py` SHALL include `"seating"` and `"on_surface"` as valid literal values.
2. THE `parse_question` regex fallback in `query.py` SHALL match patterns such as "seating", "arrangement", "on this", "on the table", "on the shelf" and assign `intent = "seating"` or `intent = "on_surface"` respectively.
3. THE `_QUERY_PLAN_SCHEMA` JSON schema in `llm.py` SHALL include `"seating"` and `"on_surface"` in the `intent` enum array.
4. THE `main.py` router SHALL handle `intent = "seating"` by calling `analyse_seating` and returning a `QueryResponse` with the seating evidence.
5. THE `main.py` router SHALL handle `intent = "on_surface"` by calling `on_surface` for each candidate and returning matching objects.
6. WHEN routing an unknown intent, THE Backend SHALL return `QueryResponse(status="invalid", answer="Unsupported query intent.")` with HTTP 200.

---

### Requirement 19: Backend CORS Configuration

**User Story:** As a developer, I want the backend to include CORS headers, so that the Vite dev server on a different port can reach the API without browser security errors.

#### Acceptance Criteria

1. THE Backend `main.py` SHALL add `CORSMiddleware` from `fastapi.middleware.cors` to the FastAPI application.
2. THE CORS configuration SHALL allow origins `["http://localhost:5173", "http://127.0.0.1:5173"]` by default.
3. WHERE the environment variable `CORS_ORIGINS` is set, THE Backend SHALL parse it as a comma-separated list and use those origins instead of the defaults.
4. THE CORS configuration SHALL allow HTTP methods `["GET", "POST", "OPTIONS"]` and headers `["Content-Type", "Authorization"]`.
5. WHEN a preflight `OPTIONS` request is made to any `/api/*` endpoint from an allowed origin, THE Backend SHALL respond with HTTP 204 and the appropriate CORS headers.

---

### Requirement 20: `GET /api/scene/seating` Endpoint

**User Story:** As a frontend developer, I want a dedicated seating endpoint, so that the Scene Explorer can pre-load seating data without sending a chat query.

#### Acceptance Criteria

1. THE Backend SHALL expose `GET /api/scene/seating` that returns `list[SeatingResult]`.
2. WHEN the endpoint is called, THE Backend SHALL execute `analyse_seating(OBJECTS)` using the already-loaded catalog and return the result.
3. THE endpoint SHALL complete within 2 seconds for a catalog of up to 2,000 objects.
4. THE endpoint SHALL return HTTP 200 with an empty list when no table objects are found in the catalog.

---

### Requirement 21: PhantomChat Conversational Component

**User Story:** As a user, I want a full-featured conversational panel where I can type questions, see conversation history, and click suggested queries, so that the assistant feels natural to use.

#### Acceptance Criteria

1. THE PhantomChat_Component SHALL replace `SpatialRagChat.tsx` and `ChatPanel.tsx` (which are functionally duplicate components) as the single conversational UI component.
2. THE PhantomChat_Component SHALL display a scrollable conversation history with alternating user and assistant turns, each turn showing the message text and a timestamp.
3. THE PhantomChat_Component SHALL display four suggested query chips for the Demo_Queries: "Identify the seating arrangements", "How many objects are on this table?", "How many chairs are near the windows?", "Find the table with the most chairs".
4. WHEN a suggested query chip is clicked, THE PhantomChat_Component SHALL populate the input field with that query text and immediately submit it.
5. THE PhantomChat_Component SHALL display structured result chips for each `QueryResult` in the response, showing the label and distance (if non-null). Each chip SHALL be clickable and SHALL trigger `flyToAnnotation` for the matching annotation and set it as the selected object.
6. WHEN `response.status === "ambiguous"`, THE PhantomChat_Component SHALL render clarification option chips inline in the conversation history.
7. THE PhantomChat_Component input SHALL accept multi-line text via a `textarea` element and SHALL submit on Enter (without Shift) or on button press.
8. WHEN a query is in-flight, THE PhantomChat_Component SHALL show a loading indicator in the conversation history and disable the submit button.
9. WHEN the backend is unreachable or returns a non-200 status, THE PhantomChat_Component SHALL display an inline error message in the conversation history without clearing previous history.
10. THE PhantomChat_Component SHALL accept `selectedObjectId: string | null` as a prop; WHEN `selectedObjectId` is non-null, THE PhantomChat_Component SHALL display a context indicator showing the selected object label and id (e.g., "Context: table #42"); WHEN `selectedObjectId` is null, THE context indicator SHALL be hidden entirely.
11. WHEN `selectedObjectId` changes to a non-null value, THE PhantomChat_Component SHALL update the context indicator and use the new ID in the next query's `context` field.

---

### Requirement 22: Updated `ragApi.ts` Contract

**User Story:** As a frontend developer, I want the API client to match the extended backend contract, so that new features like history, multi-object highlights, and focus actions work without manual fetch calls.

#### Acceptance Criteria

1. THE `QueryRequest` interface in `ragApi.ts` SHALL add an optional `history: { role: 'user' | 'assistant'; content: string }[]` field.
2. THE `QueryResponse` interface in `ragApi.ts` SHALL update the `actions` type to `{ type: 'HIGHLIGHT'; object_ids: string[] } | { type: 'FOCUS'; object_id: string } | { type: 'CLEAR' }[]` matching the backend's new action format.
3. THE `querySpatialApi` function SHALL accept the `history` array and include it in the request body.
4. THE `ragApi.ts` module SHALL export a `fetchSeating` function that calls `GET /api/scene/seating` and returns `SeatingResult[]`.
5. WHEN the `fetch` call returns a non-200 HTTP status, THE `querySpatialApi` function SHALL throw an `Error` whose message includes the HTTP status code (e.g., "Spatial query failed (HTTP 503)"). WHEN the `fetch` call throws a network error (no HTTP response received), THE `querySpatialApi` function SHALL throw an `Error` whose message is either the underlying exception's message or the string "Network error" if the original message is empty.

---

### Requirement 23: Action Dispatch in Viewer

**User Story:** As a user, I want the viewer to automatically highlight and navigate to query results, so that I do not have to manually find the objects mentioned in the assistant's answer.

#### Acceptance Criteria

1. WHEN `QueryResponse.actions` contains a `HIGHLIGHT` action, THE Viewer SHALL pass all `object_ids` from that action to `rebuildGroundTruthOverlay` via the `highlightedIds` set.
2. WHEN `QueryResponse.actions` contains a `FOCUS` action, THE Viewer SHALL call `flyToAnnotation` with the annotation whose `id` matches the `FOCUS` action's `object_id`.
3. WHEN `QueryResponse.actions` contains a `CLEAR` action, THE Viewer SHALL set `selectedGroundTruthId` to `null` and `queryResponse` to `null`.
4. WHEN multiple `FOCUS` actions are present, THE Viewer SHALL execute only the first one.
5. THE Viewer SHALL process actions in order: CLEAR first, then HIGHLIGHT, then FOCUS.
6. WHEN a `FOCUS` or `HIGHLIGHT` action references an object ID that is not found in the loaded `groundTruth` array, THE Viewer SHALL silently skip that action without throwing an error.

---

### Requirement 24: Annotation Selection to Chat Context Flow

**User Story:** As a user, I want clicking an object in the viewport to automatically set it as chat context, so that follow-up questions like "what's on this?" work without typing the object name.

#### Acceptance Criteria

1. WHEN the user clicks an annotation hitbox in the 3D viewport, THE Viewer_Engine SHALL call `onGroundTruthSelect` with the annotation's `id`.
2. THE Viewer SHALL update `selectedGroundTruthId` state and pass it as `selectedObjectId` prop to `PhantomChat_Component`.
3. THE PhantomChat_Component SHALL include `selectedObjectId` as `context.selected_object_id` in every `QueryRequest` it sends whilst the value is non-null.
4. THE Backend SHALL apply Requirement 11 (context handling) to resolve the reference object for context-sensitive intents.
5. WHEN `selectedGroundTruthId` is set, THE Object_Inspector_Component SHALL immediately display the annotation's details.
6. WHEN the user submits a new query and the response includes a `CLEAR` action, THE Viewer SHALL set `selectedGroundTruthId` to `null`.

---

### Requirement 25: Annotation Highlight Consistency

**User Story:** As a user, I want annotation highlights to be visually consistent with the PhantomSplat brand, so that selected objects and query results are immediately distinguishable.

#### Acceptance Criteria

1. THE `rebuildGroundTruthOverlay` function SHALL use `#a78bfa` (spectral violet) for the default annotation wireframe colour, replacing the existing `#38bdf8` (sky blue).
2. THE selected annotation wireframe colour SHALL remain `#fef08a` (yellow) for maximum contrast with the violet default.
3. WHEN an annotation's `id` appears in `highlightedIds` from a query result, THE annotation wireframe SHALL render in `#c4b5fd` (light violet) with opacity `1.0` to distinguish it from the default state.
4. WHEN an annotation's `id` is both the `selectedId` and present in `highlightedIds`, THE annotation wireframe and label SHALL use the selected colour (#fef08a yellow), not the highlighted colour (#c4b5fd light violet); the selected state takes precedence. For all other cases, THE label `Sprite` text colour SHALL match the wireframe: yellow for selected, light violet for highlighted, off-white for default.
5. WHEN no annotations are in `highlightedIds`, ALL annotation wireframes SHALL render at opacity `0.65`, increasing to `1.0` on selection or highlight.

---

### Requirement 26: Gaussian Splat Highlighting — Risk Documentation and Fallback

**User Story:** As a developer, I want a clear specification of what Gaussian splat highlighting requires and what the fallback is, so that the demo does not make false claims.

#### Acceptance Criteria

1. THE Application SHALL document in a comment in `Viewer.tsx` that true per-Gaussian highlighting requires `viewer_metadata.json` and `gaussian_supports.bin` under `frontend/public/data/`.
2. WHEN those files are absent (HTTP 404 on initial load attempt), THE Application SHALL silently disable the `selectedObjectId` splat highlight path in `Viewer.tsx` and rely exclusively on the annotation box overlay for visual feedback.
3. THE Application SHALL NOT display any UI element claiming Gaussian splat highlighting is active when `spatialIndex` is `null`.
4. WHEN `gaussian_supports.bin` and `viewer_metadata.json` are present and valid, THE Application SHALL enable full Gaussian splat highlighting via the existing `packedSplats` modification path in `Viewer.tsx`.
5. THE `ObjectExplorer` component SHALL remain hidden when `spatialIndex` is `null`; it SHALL only render when a valid `LoadedSpatialIndex` is available.

---

### Requirement 27: Backend Tests — Seating and On_Surface

**User Story:** As a developer, I want automated tests covering the new spatial operations, so that regressions are caught before deployment.

#### Acceptance Criteria

1. THE Backend test suite SHALL include a test `test_seating_analysis` that calls `analyse_seating(OBJECTS)` on the loaded catalog, asserts the result is a non-empty list of `SeatingResult` instances, and asserts each result has `chair_count ≥ 0`.
2. THE Backend test suite SHALL include a test `test_on_surface` that picks a known table object from the catalog, calls `on_surface(candidate, table)` for all candidates, and asserts the function returns `True` for at least one object and `False` for the table itself.
3. THE Backend test suite SHALL include a test `test_context_passthrough` that posts to `POST /api/query` with `plan.intent = "on_surface"` and `context.selected_object_id` set to a known table ID, asserting the response refers to that table as the reference.
4. THE Backend test suite SHALL include a test `test_answer_with_llm_no_key` that calls `answer_with_llm` with `LLM_API_KEY = None` and asserts it returns `None`.
5. THE Backend test suite SHALL include a test `test_seating_endpoint` that calls `GET /api/scene/seating` and asserts HTTP 200 with a JSON array.
6. THE Backend test suite SHALL include a test `test_cors_header` that sends an `OPTIONS` preflight to `/api/query` from `http://localhost:5173` and asserts the response includes `Access-Control-Allow-Origin`.
7. ALL new backend tests SHALL use the existing `pytest` + `httpx` test client pattern established in `backend/tests/`.

---

### Requirement 28: Frontend Property-Based Tests

**User Story:** As a developer, I want property-based tests for the most critical frontend pure functions, so that edge-case input distributions are tested beyond hand-crafted examples.

#### Acceptance Criteria

1. THE Frontend project SHALL add `vitest` and `fast-check` as `devDependencies` in `package.json` and a `test` script running `vitest --run`.
2. THE Frontend test suite SHALL include a property-based test for `annotationFromRecord` (in `boundingBoxUtils.ts`) asserting: for all valid `GroundTruthRecord` inputs with 8 finite-coordinate corners, `annotationFromRecord(record, rotationX)` produces an annotation where `annotation.min[i] ≤ annotation.center[i] ≤ annotation.max[i]` for all `i ∈ {0,1,2}`.
3. THE Frontend test suite SHALL include a round-trip property test for `sourcePointToViewer` (in `coordinateTransform.ts`): applying the forward transform at `rotationX = -Math.PI/2` followed by the inverse transform SHALL recover the original point to within `1e-6` tolerance for all finite input coordinates.
4. THE Frontend test suite SHALL include a property-based test for `parseSpatialIndex` asserting: for any valid metadata + binary pair generated by the test, `parsedIndex.objects.length === metadata.object_count` and `parsedIndex.totalGaussianSupports === metadata.objects.reduce((sum, o) => sum + o.gaussian_count, 0)`.
5. THE Frontend test suite SHALL include a property-based test for `querySpatialApi` error handling: for any HTTP status code in the range [400, 599], the function SHALL throw an `Error` whose message includes the status code as a string.
6. WHEN `vitest --run` is executed in the `frontend/` directory, THE test suite SHALL exit with code 0 when all tests pass and code 1 on any failure.

---

### Requirement 29: Integration Tests — Query Flow

**User Story:** As a developer, I want integration tests that validate the full selected-object → query → highlight flow, so that the end-to-end data path is confirmed.

#### Acceptance Criteria

1. THE Backend integration test suite SHALL include a test that sends `POST /api/query` with `intent = "near"`, `reference_label = "window"`, `target_label = "chair"`, `radius = 2.0`, and asserts the response `results` list is non-empty and every result has `label = "chair"`.
2. THE Backend integration test suite SHALL include a test for the `seating` intent that verifies the first result (highest chair count) has `chair_count > 0` and the `evidence` dict contains a non-empty `chair_ids` list.
3. THE Backend integration test suite SHALL include a test that sends `POST /api/query` with `intent = "on_surface"` and a valid table `reference_id` from the loaded catalog, and verifies the response results do not include the reference table itself.
4. THE Backend integration test suite SHALL include a test that verifies no result `object_id` returned for any Demo_Query is absent from `BY_ID` (the loaded catalog ID index).

---

### Requirement 30: Deployment Documentation

**User Story:** As an operator, I want clear instructions to run the full stack locally and in a demo environment, so that the application can be set up reliably.

#### Acceptance Criteria

1. THE repository SHALL contain a `README.md` (or update the existing one) at the workspace root documenting the following: required environment variables (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `CORS_ORIGINS`, `SEATING_RADIUS`), how to start the backend (`uvicorn app.main:app --reload` from `backend/`), and how to start the frontend (`npm run dev` from `frontend/`).
2. THE README SHALL document that scene `0001_839920` is the only scene with complete dataset files (`3dgs_compressed.ply`, `labels.json`, `occupancy.json`, `structure.json`) and that all other scene IDs in `sceneAssets.ts` will display as "unavailable" in the gallery.
3. THE README SHALL document the `GET /api/scene/seating` endpoint, the `POST /api/query` request format including the new `history` and `context.selected_object_id` fields, and the extended `QueryResponse.actions` format.
4. THE README SHALL state that the Gaussian splat highlighting path is inactive unless `viewer_metadata.json` and `gaussian_supports.bin` are placed under `frontend/public/data/`.
5. THE README SHALL include a "Demo script" section with the exact four Demo_Query strings and the expected response properties for each.

---

### Requirement 31: Duplicate Component Consolidation

**User Story:** As a developer, I want the codebase to have a single conversational component rather than two duplicates, so that future changes only need to be made in one place.

#### Acceptance Criteria

1. THE `ChatPanel.tsx` component SHALL be deleted after its functionality is fully superseded by `PhantomChat_Component`.
2. THE `SpatialRagChat.tsx` component SHALL be deleted after its functionality is fully superseded by `PhantomChat_Component`.
3. THE `Viewer.tsx` import of `SpatialRagChat` SHALL be replaced with an import of `PhantomChat`.
4. ALL references to `SpatialRagChat` and `ChatPanel` SHALL be removed from `Viewer.tsx`.
5. WHEN `PhantomChat_Component` is fully integrated, THE existing `SpatialRagChat.tsx` and `ChatPanel.tsx` files SHALL be absent from `frontend/src/components/`.

---

### Requirement 32: Performance and Correctness Constraints

**User Story:** As a user, I want queries to complete quickly and return results that match the actual scene, so that the experience is responsive and trustworthy.

#### Acceptance Criteria

1. THE Backend `POST /api/query` endpoint SHALL respond within 500 ms for deterministic (non-LLM) intents on the 1,402-object Milano Living catalog.
2. THE Backend `POST /api/query` endpoint SHALL respond within 8 seconds when `LLM_API_KEY` is set and the LLM call is included in the total.
3. THE Frontend SHALL complete annotation overlay rebuild (`rebuildGroundTruthOverlay`) within one animation frame (≤ 16 ms) for up to 50 highlighted annotations.
4. THE seating analysis (`analyse_seating`) SHALL complete within 100 ms for a catalog of up to 2,000 objects, without requiring numpy.
5. ALL spatial calculations (distances, containment, angular coverage) SHALL remain exclusively in the backend `spatial.py`; THE Frontend SHALL not duplicate spatial geometry logic.
6. WHEN `analyse_seating` is called, THE function SHALL return deterministic results for a given catalog input (no randomness in result ordering within a fixed sort key).
