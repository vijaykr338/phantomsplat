# Implementation Plan

## Overview

This plan fixes mouse look, removes the Scene Library, and rebuilds the viewer layout and styling. It follows the bug condition workflow: exploration test (Property 1) and preservation tests (Property 2) are written and run on unfixed code first, then the fix is applied, then both are re-run.

All paths are relative to `frontend/`. Run tests with `npx vitest --run` (there is no `test` script in `package.json`). DOM tests start with `// @vitest-environment jsdom`.

## Tasks

- [x] 1. Write bug condition exploration test
  - **Property 1: Bug Condition** - Pressing the scene does not give mouse look
  - **CRITICAL**: This test MUST FAIL on unfixed code. Failure confirms the bug exists.
  - **DO NOT attempt to fix the test or the code when it fails**
  - **NOTE**: The test encodes the expected behavior, so it validates the fix when it passes after implementation
  - **GOAL**: Surface counterexamples that show why mouse look fails
  - **Prerequisite (behavior-preserving extraction, no fixes yet)**:
    - Add `jsdom` as a devDependency (`npm install -D jsdom`)
    - Create `src/engine/viewerInput.ts` exporting `CLICK_MOVE_THRESHOLD_PX`, `isEditableTarget`, `attachPointerInput(deps)` and `attachKeyboardInput()`
    - Move the `onPointerDown`, `onPointerMove`, `onPointerUp`, wheel, `handleKeyDown`, `handleKeyUp` and window `blur` code out of `src/hooks/useViewerEngine.ts` verbatim, including the early `return`s and the `intersectObjects(groundTruthGroup.children, true)` pick set
    - Wire the hook to call the extracted functions and detach them in cleanup
    - Confirm `npm run build` still passes, so the extraction changes no behavior
  - **Scoped PBT Approach**: The bug is deterministic for presses that hit an object, so scope the property to a press whose ray passes through a hitbox, with any `movementX/Y` sequence
  - Create `src/engine/viewerInput.explore.test.ts` (jsdom). Stub `setPointerCapture` and `releasePointerCapture` on the canvas element. Build `three` meshes and a `PerspectiveCamera` without WebGL.
  - Implement the `isBugCondition` cases from the design (pointerdown on the canvas where `pickHit(input).groundTruthId != null`, or `placementLabel != null`, or `isEditable(document.activeElement)`), and assert `expectedBehavior`:
    - `dragging == true`, `document.activeElement` is not editable, `pressedKeys` is empty if focus was in a text field, `selectedId == hitId` when something was hit, and `look.yaw` changes on the next `pointermove`
  - Test cases (from the design):
    1. Press on object starts drag: press over a hitbox, fire `pointermove` with `movementX`, assert `look.yaw` changed
    2. Drag after selection: press an object, release, press empty space, move, assert the camera rotates (may pass, which would refute a latched-state theory)
    3. Pick region size: 704 random boxes (wireframe plus hitbox) and random pixels; count hits with `intersectObjects(group.children, true)` versus hitbox-only (expect a high hit rate on unfixed code)
    4. Placement press: with a placement label set, press and move, assert no marker is placed on press and the camera rotates
    5. Chat focus handoff: focus a textarea, press on the canvas, assert `document.activeElement` is the canvas and `pressedKeys` is empty (may fail)
    6. Fly-to override: start `flyTo`, drag, advance fake timers, assert the user's yaw wins
    7. Overlay strips (manual): in the browser, check `document.elementFromPoint` at the bottom edge and top row of the viewport and note whether `.hud-top` or `.bottom-bar` covers the canvas
  - Run the tests on UNFIXED code
  - **EXPECTED OUTCOME**: Tests FAIL (this is correct, it proves the bug exists)
  - Document counterexamples (for example, "press at the center of a hitbox followed by `movementX: 20` leaves `look.yaw` unchanged" and "N of 1000 random presses hit a `groundTruthId`")
  - Confirm or refute each root cause: early return, line-threshold pick region, missing focus handoff, fly-to overwrite, full-width overlay strips. Re-hypothesize if one is refuted.
  - Mark the task complete when the tests are written, run, and the failures are documented
  - _Requirements: 1.1, 1.2, 1.3, 1.4_

- [ ] 2. Write preservation property tests (BEFORE implementing fix)
  - **Property 2: Preservation** - Non-buggy input and existing features behave as before
  - **IMPORTANT**: Follow observation-first methodology
  - Non-bug condition: `NOT isBugCondition(input)`. That means a press on empty space with nothing focused or selected, wheel events, movement keys with the scene focused, keys with an editable target, and all React callbacks and data flows.
  - Observe on UNFIXED code (using the extracted module from task 1) and record:
    - Drag on empty space gives `yaw -= movementX * sensitivity` and a pitch clamped to `MAX_PITCH`
    - Wheel deltas move the camera along the view direction
    - W/A/S/D/Q/E/arrows/Shift add to `pressedKeys`; keys whose target is an input, textarea or select never do; keyup always removes
    - A press whose ray passes through a hitbox selects the nearest hitbox ID
    - A placement press registers a marker at the floor-plane point of the press-time ray
    - Chat: Enter submits, Shift+Enter inserts a newline, a suggestion chip sends the query
    - Inspector shows ID, dimensions, centre and room; Focus and Clear callbacks fire
    - Reset view returns to `START_POSITION` / `START_TARGET`
    - The controls guide text is "Drag: look, WASD move, Q/E down/up, Scroll: forward/back, Shift: fast"
  - Write property-based tests with `fast-check` in `src/engine/viewerInput.preserve.test.ts` and component tests in `src/components/preserve.test.tsx` (jsdom, `react-dom`, stubbed props):
    1. Empty-space drag: for random `movementX/Y` sequences, yaw and pitch equal the original formula
    2. Wheel and keys: for random wheel deltas and key sequences, camera movement and `pressedKeys` match the observed behavior; keys with an editable target never enter `pressedKeys`
    3. Direct-hit selection: for random box sets and a ray through a hitbox, the nearest hitbox ID is selected
    4. Placement position: a stationary press in placement mode resolves to the same floor-plane point as the original press-time ray (snapshot the original point calculation)
    5. Chat: Enter, Shift+Enter and suggestion chip behavior
    6. Feature smoke: Inspector content, Focus, Clear, Reset view, Export processed catalogue, Log this view and the Debug tools toggle callbacks fire with the same arguments
  - Run the tests on UNFIXED code
  - **EXPECTED OUTCOME**: Tests PASS (this confirms the baseline behavior to preserve)
  - Mark the task complete when the tests are written, run, and passing on unfixed code
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10_

- [ ] 3. Fix mouse look, remove Scene Library, rebuild layout and styling

  - [ ] 3.1 Fix input handling in `src/engine/viewerInput.ts` and `src/hooks/useViewerEngine.ts`
    - Always start the drag: in `onPointerDown`, run selection first (`onSelect(id)` and `onStatus(...)` when the ray hits), then fall through to `dragging = true`, `setPointerCapture` and `cursor = 'grabbing'`. Remove both early `return`s.
    - Defer placement to release: on press in placement mode store `{ x, y }`. In `onPointerUp`, if placement is still active and the pointer moved at most `CLICK_MOVE_THRESHOLD_PX` (4), raycast at the release position against the floor plane and call `onPlace`. If the ray misses the plane, keep placement mode and the camera as is. A move beyond 4 px cancels the placement.
    - Release text focus on press: at the top of `onPointerDown`, blur `document.activeElement` if it is editable (or any element other than `body`). Set `tabIndex = -1` on the canvas and call `el.focus({ preventScroll: true })`. Clear `pressedKeys` if focus was in a text field.
    - Narrow the pick set: mark hitboxes with `userData.isGroundTruthHitbox = true` in `src/ground-truth/GroundTruthOverlay.ts` and make `getPickTargets()` return only hitboxes, so wireframes and sprites are not raycast
    - Keyboard hardening: `isEditableTarget` also covers `contentEditable`. Add a window `focusin` listener that clears `pressedKeys` when an editable element gains focus. Keep `keyup` unguarded and keep the window `blur` clear.
    - User input cancels fly-to: add `onUserControl()` and call it on drag start, wheel and any movement key. It cancels `flyToFrame` and resolves the pending promise. Store the resolver in `flyTo` so `captureSavedViews` cannot hang. `resetView` keeps its behavior.
    - Hook wiring: the effect calls `attachPointerInput` and `attachKeyboardInput`, reads `pressedKeys` in the animation loop as before, and calls both `detach`es in cleanup
    - Add unit tests in `src/engine/viewerInput.test.ts`: `isEditableTarget` for input, textarea, select, contentEditable, button, canvas and null; press-on-hit starts a drag; press-on-empty starts a drag; placement defers to release; a move beyond 4 px cancels placement; pointer capture is set and released; an active editable element is blurred; `focusin` and window blur clear keys; keyup always removes; fly-to cancellation resolves its promise
    - Add unit tests in `src/ground-truth/GroundTruthOverlay.test.ts`: hitboxes are flagged and disposal runs
    - _Bug_Condition: isBugCondition(input) where input.kind = 'pointerdown' AND (pickHit(input).groundTruthId != null OR placementLabel != null OR isEditable(document.activeElement)), or input.kind = 'keydown' AND chatWasFocused AND NOT movementApplied(input)_
    - _Expected_Behavior: expectedBehavior(result) from design: dragging == true, no editable element focused, pressedKeys empty after text focus, selectedId == hitId, look changes on the next pointermove_
    - _Preservation: Preservation Requirements from design (empty-space drag, wheel, movement keys, typing in text fields, direct-hit selection, placement position)_
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3_

  - [ ] 3.2 Remove the Scene Library
    - Delete `src/components/SceneGallery.tsx` and remove its import and JSX from `src/Viewer.tsx`
    - Remove `galleryOpen`, `sceneAvailability`, the availability probe effect, `selectScene`, and `selectedSceneId` / `setSelectedSceneId`
    - Replace them with `const selectedScene = sceneAssets[0]`. The splat HEAD probe, ground-truth loader and catalogue loader keep using `selectedScene` URLs, so the default scene loads as before.
    - Leave `src/sceneAssets.ts` (including the unused `previewUrl`) untouched
    - Add `src/Viewer.noLibrary.test.tsx` (property-based over viewer render states): rendered output contains none of "Scene library", "Choose a 3DGS file", an asset count or a "+" toggle
    - Verify that searching `src/` for `SceneGallery`, `scene-gallery` and `Choose a 3DGS file` returns nothing
    - _Bug_Condition: isUiBugCondition(viewport) where sceneLibraryRendered()_
    - _Expected_Behavior: Property 3 from design (the Scene Library is absent and the header and status line render unobstructed)_
    - _Preservation: default scene (`sceneAssets[0]`) loads and shows loading and error states (3.9)_
    - _Requirements: 2.5, 3.9_

  - [ ] 3.3 Reduce 3D label clutter
    - Create `src/viewer/labelSprite.ts` with `makeLabelSprite(text, tone)` and `disposeLabelSprite`. Draw at 2x resolution on a rounded dark pill with light text, measure the text and size the canvas to fit, and use a fixed world height with an aspect-correct width.
    - In `rebuildGroundTruthOverlay` (`src/ground-truth/GroundTruthOverlay.ts`) create label sprites only for the selected and highlighted annotations. Resting wireframes use opacity 0.35 and the accent colour. Selected stays `#fef08a` and highlighted stays `#c4b5fd`.
    - In the registered-marker effect in `src/Viewer.tsx` use `makeLabelSprite` and dispose the marker geometry, materials and textures on each rebuild. Markers stay non-pickable and are reached only through `focusRegistered`.
    - Add property-based tests in `src/ground-truth/GroundTruthOverlay.test.ts`: for random annotation lists (0 to 1000, random labels), the overlay creates at most `selected + highlighted` sprites, and all sprite textures are disposed on rebuild
    - _Bug_Condition: isUiBugCondition(viewport) where 3D labels are cluttered (704 permanent labels in the default scene)_
    - _Expected_Behavior: Property 4 from design (3D labels limited to selected and highlighted objects, on a legible background)_
    - _Preservation: ground-truth overlay and registration behavior (3.7)_
    - _Requirements: 2.7, 3.7_

  - [ ] 3.4 Rebuild the layout and component markup
    - Replace the `viewer-shell > hud-layer > (hud-top, hud-main, bottom-bar)` nesting in `src/Viewer.tsx` with `main.app-shell` containing `TopNav` (header area), `aside.sidebar.sidebar--left` (`ObjectExplorer` when `spatialIndex !== null`, then `SceneExplorer`), `section.stage` (`.stage__canvas` holding `containerRef`, `.stage__overlays` for toasts and the placement hint, and `DebugDrawer` anchored inside the stage), `aside.sidebar.sidebar--right` (`ObjectInspector`, `PhantomChat`) and `footer.statusbar` (`ControlsGuide`). Keep the loading and error splash fixed and full screen.
    - `TopNav.tsx`: three groups. Brand (wordmark and tagline) on the left, scene name in the centre, status pills and the Reset view button on the right. Pills read `● Backend connected` and `● Scene ready` as separate elements, keeping the `connected` / `disconnected` / `connecting` and `ready` / `loading` text.
    - `SceneExplorer.tsx`: render the category summary as a wrapping list of `<li>` items (`{cat} × {count}`) in a region capped at about 96 px with its own scroll. Rows wrap text, carry a `title` attribute, and the ID badge does not shrink.
    - `ObjectInspector.tsx`: keep the content and use the shared `panel`, `panel__head`, `panel__body` structure
    - `ControlsGuide.tsx`: move into the footer with the same text and toggle
    - `PhantomChat.tsx`: keep markup apart from class names, and make the history region the flexible scrolling part
    - `DebugDrawer.tsx`, `RegistrationToolbar.tsx`, `ObjectExplorer.tsx`, `GroundTruthPanel.tsx`: use the shared panel structure and class names. Keep props and handlers the same.
    - Add component tests (jsdom): `TopNav` renders separate status pill elements with text and no run-together "connectedready" string; `SceneExplorer` renders `{cat} × {count}` entries and all rows with their full text; the shell renders header, left sidebar, stage, right sidebar and footer as siblings
    - _Bug_Condition: isUiBugCondition(viewport) where anyTwoPanelRectsIntersect(viewport) OR statusPartsRunTogether()_
    - _Expected_Behavior: Property 4 from design (panels in disjoint grid cells, readable status pills, wrapping Scene Explorer rows)_
    - _Preservation: same props and handlers for chat, inspector, focus, debug tools, registration toolbar, ground-truth overlay and controls guide (3.3 to 3.9)_
    - _Requirements: 2.6, 2.7, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9_

  - [ ] 3.5 Rebuild the stylesheets from scratch
    - Create `src/styles/tokens.css`, `base.css`, `layout.css`, `components.css`, `chat.css`, `overlays.css` and `src/styles/index.css` (imports them in that order). Import `./styles/index.css` from `src/Viewer.tsx`.
    - `tokens.css`: surface, border, text, accent (purple), semantic, shape, type and layout tokens exactly as listed in the design (`--bg-app #0b0b12` through `--sidebar-right clamp(300px, 26vw, 380px)`)
    - `layout.css`: `.app-shell` grid with areas `"header header header" "left stage right" "footer footer footer"`, `.app-shell > * { min-width: 0; min-height: 0 }`, `.sidebar`, `.stage`, `.stage__canvas`. Every panel is a flex column with `min-height: 0` and exactly one scrolling child.
    - Responsive plan: three columns at 1280 px and up; narrower clamps (left 240, right 300) from 960 to 1279 px; one column below 960 px with a scrolling page, stage `min-height: 48dvh`, and the sidebars side by side from 560 px
    - `components.css`: panel (1 px border, `--radius-md`, no blur or shadow), buttons (`.btn`, `.btn.primary`, `.btn.secondary`, `.icon-btn`, `.chip`, min height 32 px, 2 px accent focus ring, hover, active and disabled states), shared input, select and textarea rule, rows (`.ground-truth-row`, `.object-row` with wrapping label, fixed ID badge, hover and selected states), status pills, kbd, toast
    - `chat.css`: history `flex: 1; overflow-y: auto`, user and assistant bubbles, capped scrollable suggestion strip, form pinned at the bottom
    - `overlays.css`: debug drawer (toggle and panel, `max-height: calc(100% - 16px)`, scrolls inside the stage), placement hint, loading splash, `@media (prefers-reduced-motion: reduce)`
    - Give every class used in TSX a rule (including `.status-row`, `.category-summary`, `.object-inspector*`, `.spatial-error`, `.btn.secondary`, `.skeleton`). Use no `!important` and no `pointer-events: none` layers over the canvas.
    - Reduce `src/index.css` to the document reset. Delete `src/viewer.css` and the unused `src/App.css`.
    - Add a script test `src/styles/styles.test.ts` that reads the CSS files and checks: no `!important`; every `className` string literal in `src/**/*.tsx` has a matching selector; no references to `viewer.css` or `App.css` remain
    - Verify that `npm run build` and `npm run lint` pass
    - _Bug_Condition: isUiBugCondition(viewport) where explorerContentExceedsOwnBounds() OR explorerClipped() OR anyTwoPanelRectsIntersect(viewport) OR statusPartsRunTogether()_
    - _Expected_Behavior: Property 4 from design (contained, non-overlapping, readable layout at widths of 1024 px and up)_
    - _Preservation: dark theme with a purple accent (3.10) and the controls guide content (3.9)_
    - _Requirements: 2.6, 2.7, 3.9, 3.10_

  - [ ] 3.6 Verify bug condition exploration test now passes
    - **Property 1: Expected Behavior** - Pressing the scene always gives mouse look and returns focus to the viewer
    - **IMPORTANT**: Re-run the SAME test from task 1. Do NOT write a new test.
    - The test from task 1 encodes the expected behavior. When it passes, the expected behavior is satisfied.
    - Run `src/engine/viewerInput.explore.test.ts`
    - Update the pick-region test (case 3) to use `getPickTargets()` and confirm the hit rate is now limited to direct hitbox hits
    - **EXPECTED OUTCOME**: Test PASSES (confirms the bug is fixed)
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [ ] 3.7 Verify preservation tests still pass
    - **Property 2: Preservation** - Non-buggy input and existing features behave as before
    - **IMPORTANT**: Re-run the SAME tests from task 2. Do NOT write new tests.
    - Run `src/engine/viewerInput.preserve.test.ts` and `src/components/preserve.test.tsx`
    - **EXPECTED OUTCOME**: Tests PASS (confirms no regressions)
    - Confirm all tests still pass after the fix
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10_

  - [ ] 3.8 Write property-based tests for press and key sequences
    - **Property 1: Expected Behavior** - Every press leaves the camera responsive
    - For any sequence of presses (random positions over a random box set), movements and releases, every press leaves the camera responsive to the next movement
    - For any pair of random boxes and cursor positions, picking returns the nearest hitbox and never a wireframe or a sprite
    - For random key sequences interleaved with focus changes, `pressedKeys` never contains a key whose keyup has been seen, and is empty after focus enters a text field
    - Add the tests to `src/engine/viewerInput.test.ts`
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [ ] 3.9 Write integration tests with stubbed engine and data
    - Mount the shell (jsdom, `react-dom`) with a stubbed engine and data: select an object from the Scene Explorer, check the Inspector shows ID, dimensions, centre and room, then use Focus and Clear
    - Chat flow: type, submit, receive a stubbed response, click a result chip, check `onFlyTo`
    - Check that text typed in the chat input never reaches `pressedKeys`, and that a press on the stage after chat focus blurs the input
    - Put these in `src/Viewer.integration.test.tsx`
    - _Requirements: 2.1, 2.2, 3.3, 3.4, 3.5, 3.6_

  - [ ] 3.10 Run the manual layout and browser smoke checklist
    - Start the app manually with `npm run dev` (do not start it from the agent) and check at 1920×1080, 1440×900, 1280×720, 1024×768 and 800×1000:
      - No two panel rectangles intersect (inspect with DevTools or `getBoundingClientRect`)
      - The Scene Explorer with 704 rows scrolls inside its panel and the longest category summary wraps
      - The status line reads `● Backend connected  ● Scene ready`
      - The chat history scrolls and the input stays visible
      - The debug drawer opens inside the stage and does not cover the sidebars
    - Browser smoke test: click an object and drag to look; type in chat, press the scene, drag, press W; start placement, drag to look, click the floor; select from the list during a fly-to and drag
    - Confirm the decisions in the design's "Decisions to Confirm" section (label declutter, select on press, placement on release, behavior below 960 px) with the user
    - Record results in the task notes
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 3.8, 3.9, 3.10_

- [ ] 4. Checkpoint - Ensure all tests pass
  - Run `npx vitest --run`, `npm run build` and `npm run lint` in `frontend/`
  - Search `src/` for `SceneGallery`, `scene-gallery`, `Choose a 3DGS file` and `App.css`; each must return nothing
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks 1 and 2 must run against unfixed code. Task 1 only extracts the input code into `src/engine/viewerInput.ts` and changes no behavior.
- Task 1 is expected to fail and task 2 is expected to pass before task 3.1 begins.
- Tasks 3.1 to 3.4 touch `src/Viewer.tsx` or `src/ground-truth/GroundTruthOverlay.ts`, so they are ordered to avoid edit conflicts.
- Decisions listed under "Decisions to Confirm" in `design.md` (label declutter, select on press, placement on release, behavior below 960 px) are assumptions. Confirm them in task 3.10 and adjust 3.1, 3.3 or 3.5 if the user decides otherwise.
- Not included: an Escape-to-blur shortcut in the chat, modifier-key filtering for Ctrl+W/S/D, and surfacing the unused `status` string in the UI.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3.1", "3.2"] },
    { "id": 3, "tasks": ["3.3"] },
    { "id": 4, "tasks": ["3.4"] },
    { "id": 5, "tasks": ["3.5"] },
    { "id": 6, "tasks": ["3.6", "3.7", "3.8", "3.9"] },
    { "id": 7, "tasks": ["3.10"] },
    { "id": 8, "tasks": ["4"] }
  ]
}
```
