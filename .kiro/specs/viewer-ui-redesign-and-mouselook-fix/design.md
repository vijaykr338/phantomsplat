# Viewer UI Redesign and Mouse-Look Fix Bugfix Design

## Overview

The 3DGS viewer in `frontend/` has two input defects and three UI defects, and the user has asked for the UI styling to be rebuilt from scratch.

- **Mouse look (1.1 to 1.4).** Camera drag is started only by `onPointerDown` in `src/hooks/useViewerEngine.ts`. That handler returns early, without starting a drag, whenever the press hits a ground-truth object or happens in placement mode. It never releases focus from the chat textarea. The layout also puts full-width, pointer-capturing strips (header row, bottom bar) on top of the canvas.
- **Scene Library (1.5).** `SceneGallery` is rendered unconditionally by `Viewer.tsx`. It sits at `top: 54px; left: 0` and covers the header.
- **Scene Explorer clipping (1.6).** The `.category-summary` text has no CSS in the stylesheet that is actually loaded, so it grows without bound inside a panel that has `overflow: hidden`. The list is squeezed and clipped.
- **Overlapping, cluttered UI (1.7).** Panels are positioned by a mix of grid docks, absolute and `position: static !important` overrides, and several classes used by components have no CSS at all (`.status-row`, `.object-inspector__*`, `.category-summary`, `.spatial-error`). 704 permanent 3D labels are drawn in the default scene.

The fix has four parts:

1. Make the press handler always start a drag, move text focus back to the canvas, and defer placement to click-up.
2. Remove the Scene Library and its dead state.
3. Rebuild the page as a CSS grid app shell where the canvas, header, sidebars and footer are separate cells. Replace the stylesheets with a tokenised set under `src/styles/`.
4. Reduce 3D label clutter.

All existing functionality is kept.

## Glossary

- **Bug_Condition (C)**: A user input on the viewer that should give camera control and does not. This covers a press on the scene after chat focus, a press that lands on an object, a press during placement mode, and a press blocked by an overlay strip. The UI defects in 1.5 to 1.7 are the static condition "the viewer is rendered".
- **Property (P)**: The press starts a camera drag (plus its side effect, such as selection) and text focus is released. The Scene Library is absent, the Explorer is contained, and no panels overlap.
- **Preservation**: Behaviour for inputs outside C, listed under Expected Behavior.
- **onPointerDown**: The pointer handler in `useViewerEngine.ts` (lines ~108-137). It does the picking and starts the drag.
- **handleKeyDown / pressedKeys**: The `window` keyboard handler and the set of held movement keys in `useViewerEngine.ts`.
- **Ground-truth hitbox**: The invisible `THREE.Mesh` per annotation, created in `src/ground-truth/GroundTruthOverlay.ts`. It carries `userData.groundTruthId`.
- **Placement mode**: `placementLabelRef.current !== null`. The next press registers a marker on the floor plane.
- **Registered marker**: The sphere and label sprite built in the `registeredMarkersGroupRef` effect in `Viewer.tsx`. It is not pickable by pointer.
- **Fly-to**: The 900 ms camera animation in `flyTo`. It overwrites `lookRef` every frame.
- **App shell**: The new top-level CSS grid (header, left sidebar, stage, right sidebar, footer).
- **Stage**: The grid cell that contains the WebGL canvas and the few overlays that belong to it (toasts, debug drawer, loading splash).

## Bug Details

### Bug Condition

Mouse look fails when a pointer press on the canvas does not set `dragging = true`. This happens in three cases.

- **Object hit.** `raycaster.intersectObjects(groundTruthGroup.children, true)` returns a hit with a `groundTruthId`. `onPointerDown` calls `onGroundTruthSelect` and then `return`s before the lines that set `dragging = true` and call `setPointerCapture`.
- **Placement mode.** The `if (label) { ...; return }` branch places the marker (or does nothing if the ray misses the floor) and returns without a drag. While placement mode is active the user cannot look around to find the floor spot.
- **Text focus not released.** The textarea in `PhantomChat` stays focused, and nothing in the engine blurs it or clears the movement keys.

The press can also be blocked outright by DOM that covers the canvas. `.hud-top` and `.bottom-bar` are `pointer-events: auto` flex or grid rows that span the whole width. The bottom bar's second grid column is `1fr` and holds the chat panel, so the chat is as wide as the viewport.

**Formal Specification:**
```
FUNCTION isBugCondition(input)
  INPUT: input of type { kind: 'pointerdown' | 'keydown', target: Element, state: ViewerState }
  OUTPUT: boolean

  IF input.kind == 'pointerdown' AND input.target IS viewer canvas THEN
    RETURN pickHit(input).groundTruthId != null            // 1.3, 1.4  object under cursor
        OR input.state.placementLabel != null              // marker path, same defect class
        OR isEditable(document.activeElement)              // 1.1       chat still focused
  END IF

  IF input.kind == 'keydown' AND input.key IN MOVEMENT_KEYS THEN
    RETURN input.state.chatWasFocused                      // 1.2       keys not restored / stuck
           AND NOT isEditable(input.target)
           AND NOT movementApplied(input)
  END IF

  RETURN false
END FUNCTION
```

The static UI defects use a second condition.

```
FUNCTION isUiBugCondition(viewport)
  INPUT: viewport of type { width, height }  // desktop, width >= 1024
  OUTPUT: boolean

  RETURN sceneLibraryRendered()                                  // 1.5
      OR explorerContentExceedsOwnBounds() OR explorerClipped()  // 1.6
      OR anyTwoPanelRectsIntersect(viewport)                     // 1.7
      OR statusPartsRunTogether()                                // "connectedready"
END FUNCTION
```

### Examples

- Click a door box in the scene, then drag. Expected: door selected and camera rotates. Actual: door selected, camera does not move, because `onPointerDown` returned before `dragging = true`.
- Click a marker or box, release, then drag on empty space nearby. Expected: camera rotates. Actual: often nothing, because with 704 annotations and `Raycaster.params.Line.threshold` at its default of 1 (world unit), most pointer positions hit some wireframe within 1 unit.
- Type a question in Phantom Chat, then press on the scene and drag. Expected: textarea blurs, camera rotates, W/A/S/D move the camera. Actual: the document focus handoff is not made explicit and the chat strip can sit under the cursor.
- Click "Register objects", type "sofa", press Place, then press and drag the scene to find the floor. Expected: camera rotates, sofa placed on a click. Actual: the first press places immediately (or silently does nothing if the ray misses the floor) and never drags.
- Pick "chair" in the Scene Explorer and drag during the 900 ms fly-to. Expected: the user's drag wins. Actual: `flyTo` overwrites `lookRef.yaw/pitch` every frame until it finishes.
- Load the viewer. Expected: no "Scene Library / Choose a 3DGS file" bar. Actual: it renders over the header, and the status text reads `connectedready`.
- Scene Explorer with `door × 3, window × 5, chair × 44 ...` (about 20 categories). Expected: wrapped summary, list scrolls inside the panel. Actual: the summary has no styles, pushes the list down, and the bottom is cut off.
- Edge case: a press in the empty 3D area with chat never touched, nothing selected. Expected and actual: camera rotates (preserved).

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- Dragging on empty scene space rotates the camera; the scroll wheel moves forward and back (3.1, 3.2).
- W/A/S/D/Q/E/arrows/Shift move the camera when the scene has focus (3.2).
- Typing in the chat input or any other text field never moves the camera. Enter submits, Shift+Enter inserts a newline (3.3).
- Chat send, suggestion chips, history, results chips and clarification chips behave as before (3.4).
- Selecting an object shows ID, dimensions, centre and room in the Object Inspector. Focus and Clear work (3.5).
- Choosing an entry in the Scene Explorer selects it and flies to it (3.6).
- Debug tools toggle, Log this view, Export processed catalogue, registration toolbar, capture and restore, and the ground-truth overlay behave as before (3.7).
- Reset view returns to `START_POSITION` / `START_TARGET` (3.8).
- The default scene (`sceneAssets[0]`) loads and renders, loading and error states show, and the controls guide text is unchanged (3.9).
- Dark theme with a purple accent (3.10).

**Scope:**
All inputs that do NOT involve pressing the pointer on the canvas after chat focus, on an object, or in placement mode should be unaffected. This includes:
- Wheel events, window blur, and keys pressed while a text field has focus.
- All React callbacks and data flows (`applyQueryResults`, `flyToAnnotation`, `focusRegistered`, exports, capture).
- Backend probing, ground-truth loading, catalogue building.

## Hypothesized Root Cause

Code reading gives these causes. The first four are directly visible in the source. The last two are plausible contributors that the exploratory tests must confirm or refute.

1. **Early return before drag (confirmed in code).** `src/hooks/useViewerEngine.ts`, `onPointerDown`.
   - After `callbacksRef.current.onGroundTruthSelect(id)` there is a `return`, so `dragging = true; el.setPointerCapture(...)` is never reached (1.3).
   - After this press, `onPointerMove` sees `dragging === false` and ignores movement. Because the early return fires on every press that hits an object, 1.4 is perceived as "stuck until cleared". No state is actually latched; each press just fails the same way.
   - The placement branch has the same early `return` (marker path).

2. **Oversized pick region (confirmed in code; severity depends on data).** `GroundTruthOverlay.ts` adds both a `LineSegments` wireframe and a hitbox mesh to the group, and both carry `userData.groundTruthId`. `onPointerDown` calls `intersectObjects(groundTruthGroup.children, true)`. `Raycaster.params.Line.threshold` defaults to 1, so a wireframe edge within about 1 unit of the ray is a hit. The default scene has 704 annotations (`public/assets/0001_839920/labels.json`). The probability that an arbitrary press hits something is high, which turns cause 1 into "mouse look rarely works".
   - Label sprites are also in the group. If a sprite is the nearest hit, `userData.groundTruthId` is `undefined`, so the press falls through to a drag. Label sprites therefore shadow selection in an inconsistent way.

3. **No focus handoff (confirmed absent; effect to confirm).**
   - Nothing in the engine blurs the textarea, makes the canvas focusable, or clears `pressedKeys` when a text field gains focus.
   - `handleKeyDown` ignores keys whose `event.target` is an input, textarea or select. It does not treat `contentEditable` as editable.
   - `handleKeyUp` has no editable guard, which is correct.
   - `pressedKeys` is only cleared on window `blur`. A key held when focus moves into a text field has no cleanup other than keyup.
   - Browsers usually blur the active element on mousedown over a non-focusable canvas. The exploratory test will show whether chat focus alone breaks drag, or only combined with cause 5.

4. **Fly-to fights user input (confirmed in code).** `flyTo` writes `lookRef.current.yaw/pitch` on every animation frame for 900 ms and is cancelled only by `resetView` or another `flyTo`. A drag, wheel or movement key during that time is overwritten. Selecting from the Scene Explorer or the registration list always triggers a fly-to, so this affects 1.4 "selected from a list".

5. **Overlay strips capture the pointer (confirmed in CSS).** In `viewer.css`:
   - `.hud-top`, `.bottom-bar`, `.controls-guide`, `.toast-stack` are `pointer-events: auto`.
   - `.bottom-bar` is `grid-template-columns: auto minmax(0, 1fr) minmax(320px, 420px)` but has only two children, so the chat sits in the `1fr` column and spans most of the viewport width. Its history area is up to 220 px tall.
   - Presses that land on these rows never reach the canvas. After the user interacts with chat, "returning to the scene" often means pressing inside that region.

6. **Missing and conflicting CSS (confirmed in code).**
   - `src/App.css` is not imported anywhere. It holds old absolute-positioned rules (`.ground-truth-panel { position: absolute; top: 112px; ... }`, `.category-summary`, `.spatial-error`).
   - `viewer.css` has `position: static !important; width: auto !important` overrides to fight those rules, and no rules for `.category-summary`, `.status-row`, `.backend-status`, `.splat-status`, `.warning-pill`, `.scene-info`, `.scene-name`, `.branding`, `.tagline`, `.object-inspector*`, `.btn.secondary`, `.skeleton` or `.spatial-error`.
   - `TopNav` renders the status parts as adjacent `<span>`s with no separator style, giving "connectedready".
   - `.scene-gallery` is `position: absolute; top: 54px; left: 0` inside the HUD layer and covers the header.
   - `.ground-truth-panel` is `flex: 1 1 0; min-height: 220px; overflow: hidden`, and its header block (title plus unstyled category summary) has no `min-width: 0` or max height, so the list is squeezed out of view.

## Correctness Properties

Property 1: Bug Condition - Pressing the scene always gives mouse look and returns focus to the viewer

_For any_ pointer press on the viewer canvas where the bug condition holds (the press hits a ground-truth object, or placement mode is active, or a text field has focus, or an object is already selected), the fixed handler SHALL release focus from any text field, start a camera drag for that same press, apply the press's side effect (select the object; for placement, register the marker on release if the pointer moved no more than 4 px), rotate the camera on subsequent pointer movement, and leave no movement key stuck in `pressedKeys`. A user drag during a fly-to SHALL cancel the fly-to.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4**

Property 2: Preservation - Non-buggy input and existing features behave as before

_For any_ input where the bug condition does NOT hold (drag on empty space with nothing focused or selected, wheel, movement keys with the scene focused, typing in text fields, chat send, list selection, Focus/Clear, debug tools, Reset view, default scene load), the fixed code SHALL produce the same camera result and the same React state transitions as the original code, preserving the dark theme with a purple accent and the controls guide content.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10**

Property 3: Bug Condition - Scene Library is gone

_For any_ render of the viewer, the fixed UI SHALL NOT contain the "Scene Library" label, the "Choose a 3DGS file" heading, the asset count, or the "+" toggle, and the header and status line SHALL render unobstructed.

**Validates: Requirements 2.5**

Property 4: Bug Condition - Contained, non-overlapping, readable layout

_For any_ desktop viewport width from 1024 px up, the fixed UI SHALL place the header, Scene Explorer, Object Inspector, Phantom Chat, controls guide, Reset view button and 3D stage in disjoint grid cells. The Scene Explorer SHALL show each entry's full text, wrap rather than clip, and scroll inside its own bounds. The status line parts SHALL be visibly separated, and 3D labels SHALL be limited to selected and highlighted objects and drawn on a legible background.

**Validates: Requirements 2.6, 2.7**

## Fix Implementation

### Changes Required

Assuming the root-cause analysis holds.

#### A. Input handling

**File**: `frontend/src/engine/viewerInput.ts` (new), `frontend/src/hooks/useViewerEngine.ts`

Move the pointer and keyboard code out of the effect into a module that does not need WebGL. This also makes it testable.

```ts
export const CLICK_MOVE_THRESHOLD_PX = 4
export function isEditableTarget(t: EventTarget | null): boolean   // input, textarea, select, [contenteditable]
export function attachPointerInput(deps: PointerInputDeps): () => void
export function attachKeyboardInput(): { pressedKeys: Set<string>; detach: () => void }
```

`PointerInputDeps` carries `el`, `camera`, `look` (the `lookRef`), `getPlacementLabel()`, `isGroundTruthVisible()`, `getPickTargets()`, the callbacks `onPlace`, `onSelect`, `onStatus`, and `onUserControl()`.

**Specific Changes**:
1. **Always start the drag.** In `onPointerDown`, run the selection logic, then fall through to `dragging = true; setPointerCapture; cursor = 'grabbing'`. Remove both `return`s. If the ray hits an object, call `onSelect(id)` and `onStatus(...)` first (press selects, per 2.3).
2. **Placement on click.** In placement mode, do not place on press. Store `{ x, y }` at press. In `onPointerUp`, if placement is still active and the pointer moved at most `CLICK_MOVE_THRESHOLD_PX`, raycast at the release position against the floor plane and call `onPlace`. If the ray misses the plane, keep placement mode and the camera as is. The marker lands where it did before for a stationary click.
3. **Release text focus on press.** At the top of `onPointerDown`, if `document.activeElement` is editable (or any element other than `body`), call `.blur()`. Give the canvas `tabIndex = -1` and call `el.focus({ preventScroll: true })`. Clear `pressedKeys` if focus was in a text field.
4. **Narrow the pick set.** Pick only hitbox meshes (mark them `userData.isGroundTruthHitbox = true` in `GroundTruthOverlay.ts`; `getPickTargets()` returns those). Wireframes and sprites are no longer raycast, so the 1-unit line threshold and sprite shadowing disappear. A press selects the nearest hitbox surface exactly as before for direct hits.
5. **Keyboard hardening.** `isEditableTarget` also covers `contentEditable`. Add a window `focusin` listener that clears `pressedKeys` when an editable element gains focus. Keep `keyup` unguarded so releases are never lost. Keep the window `blur` clear.
6. **User input cancels fly-to.** `onUserControl()` (called on drag start, wheel and any movement key) cancels `flyToFrame` and resolves the pending promise. `flyTo` stores its resolver so `captureSavedViews` (which awaits it) cannot hang. `resetView` keeps its behaviour.
7. **Hook wiring.** The effect calls `attachPointerInput` and `attachKeyboardInput`, reads `pressedKeys` in the animation loop as before, and calls both `detach`es in cleanup.

#### B. Scene Library removal

**File**: `frontend/src/Viewer.tsx`, `frontend/src/components/SceneGallery.tsx` (delete)

1. Delete `SceneGallery.tsx` and its import and JSX.
2. Remove `galleryOpen`, `sceneAvailability`, the availability probe effect, `selectScene`, and `selectedSceneId`/`setSelectedSceneId`. Replace with `const selectedScene = sceneAssets[0]`. The splat HEAD probe, ground-truth and catalogue loaders keep using `selectedScene` URLs, so the default scene loads exactly as before (3.9).
3. Leave `sceneAssets.ts` (including the unused `previewUrl`) untouched.

#### C. Layout and component markup

**File**: `frontend/src/Viewer.tsx`, `TopNav.tsx`, `SceneExplorer.tsx`, `ObjectInspector.tsx`, `ControlsGuide.tsx`, `DebugDrawer.tsx`, `RegistrationToolbar.tsx`, `PhantomChat.tsx`

Replace the `viewer-shell > hud-layer > (hud-top, hud-main, bottom-bar)` nesting with:

```tsx
<main className="app-shell">
  <TopNav ... />                                           {/* area: header */}
  <aside className="sidebar sidebar--left">                {/* area: left   */}
    {spatialIndex !== null && <ObjectExplorer ... />}
    <SceneExplorer ... />
  </aside>
  <section className="stage" aria-label="3D scene">        {/* area: stage  */}
    <div ref={containerRef} className="stage__canvas" />
    <div className="stage__overlays"> toasts, placement hint </div>
    <DebugDrawer ... />                                    {/* anchored inside the stage */}
  </section>
  <aside className="sidebar sidebar--right">               {/* area: right  */}
    <ObjectInspector ... />
    <PhantomChat ... />
  </aside>
  <footer className="statusbar"><ControlsGuide /></footer>{/* area: footer */}
  {loading / error splash (fixed, full screen, as today)}
</main>
```

Markup tweaks, with the same props and handlers throughout:
- **TopNav**: three groups. Brand on the left (wordmark, tagline). Scene name in the centre. Status pills and the Reset view button on the right. Each pill reads `● Backend connected` / `● Scene ready` with a gap between pills, which fixes "connectedready". Keep the `connected` / `disconnected` / `connecting` and `ready` / `loading` text.
- **SceneExplorer**: render the category summary as a wrapping list of `<li>`s, each `{cat} × {count}`, inside a region capped at about 96 px with its own scroll. Rows wrap their text with `overflow-wrap: anywhere` and carry a `title` attribute. The ID badge does not shrink.
- **ObjectInspector**: keep the content. Use the `panel`, `panel__head`, `panel__body` structure shared by all panels.
- **ControlsGuide**: moves into the footer. Same text and toggle.
- **PhantomChat**: markup unchanged apart from the class names noted below; the history region becomes the flexible, scrolling part of the panel.

#### D. 3D labels

**File**: `frontend/src/viewer/labelSprite.ts` (new), `GroundTruthOverlay.ts`, `Viewer.tsx` marker effect

1. One shared `makeLabelSprite(text, tone)` draws at 2× resolution on a rounded dark pill with light text. It measures the text and sizes the canvas to fit, so labels are not cut off at 512 px. It sets a fixed world height and an aspect-correct width, and exposes `disposeLabelSprite`.
2. In `rebuildGroundTruthOverlay`, create label sprites only for the selected and highlighted annotations. Resting wireframes get a lower opacity (0.35) and the accent colour. Selected stays `#fef08a` and highlighted stays `#c4b5fd`.
3. Registered markers use the same helper and are disposed on each rebuild. The current marker effect never disposes geometry, materials or textures.
4. Registered markers stay non-pickable. There is no pointer path for them, only the registration list `focusRegistered`.

#### E. Stylesheets (rebuilt from scratch)

**Files**: `src/styles/tokens.css`, `base.css`, `layout.css`, `components.css`, `chat.css`, `overlays.css`, `src/styles/index.css` (imports them in that order). `src/index.css` is reduced to the document reset. `src/viewer.css` and the unused `src/App.css` are deleted. `Viewer.tsx` imports `./styles/index.css`.

Class names that components already use are kept (`.btn`, `.chip`, `.glass` becomes `.panel`, `.ground-truth-row`, `.chat-*`, `.debug-drawer*`). Every class used in TSX gets a rule. No `!important`.

**Design tokens** (`tokens.css`):

| Group | Tokens |
|---|---|
| Surface | `--bg-app #0b0b12`, `--bg-panel #12121c`, `--bg-raised #1a1a28`, `--bg-hover #232336`, `--bg-input #0e0e17` |
| Border | `--border #2a2a3d`, `--border-strong #3d3d57` |
| Text | `--text #ecebf5`, `--text-muted #a09eb8`, `--text-faint #75738f` |
| Accent | `--accent #7c3aed` (fills, white text 5.7:1), `--accent-hover #8b5cf6`, `--accent-text #c4b5fd` (text on dark), `--accent-soft rgba(139,92,246,.16)` |
| Semantic | `--selected #fef08a` (matches 3D overlay), `--ok #34d399`, `--warn #fbbf24`, `--danger #f87171` |
| Shape | `--radius-sm 6px`, `--radius-md 10px`, `--radius-pill 999px`, `--gap 8px`, spacing scale 4/8/12/16/24 |
| Type | font stack Inter / system-ui; sizes 12 / 13 / 14 / 16 / 20; line-height 1.4 |
| Layout | `--header-h 56px`, `--footer-h 40px`, `--sidebar-left clamp(260px, 22vw, 320px)`, `--sidebar-right clamp(300px, 26vw, 380px)` |

**Layout** (`layout.css`):

```css
.app-shell {
  display: grid; height: 100dvh; padding: var(--gap); gap: var(--gap);
  grid-template-columns: var(--sidebar-left) minmax(0, 1fr) var(--sidebar-right);
  grid-template-rows: var(--header-h) minmax(0, 1fr) var(--footer-h);
  grid-template-areas: "header header header" "left stage right" "footer footer footer";
}
.app-shell > * { min-width: 0; min-height: 0; }
.sidebar { display: flex; flex-direction: column; gap: var(--gap); }
.sidebar--right > .inspector { flex: 0 1 auto; max-height: 45%; overflow: auto; }
.sidebar--right > .chat-panel { flex: 1 1 0; min-height: 260px; }
.stage { position: relative; overflow: hidden; border-radius: var(--radius-md); }
.stage__canvas, .stage__canvas canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
```

- Every panel is `display: flex; flex-direction: column; min-height: 0`, with exactly one scrolling child (list, history, or body). That removes the clipping class of bug.
- The header and footer are grid cells, not overlays, so they can never sit on the canvas.
- Only elements inside `.stage` overlay the canvas: toasts (top centre), debug drawer (bottom right), placement hint. The drawer panel is capped at `max-height: calc(100% - 16px)` and scrolls inside the stage, so it never overlaps another panel.
- Pointer events: no `pointer-events: none` layers remain, because nothing covers the canvas except small stage overlays.

**Responsive plan** (CSS only, no new state):

| Viewport width | Layout |
|---|---|
| >= 1280 | Three columns as above |
| 960 to 1279 | Same grid with narrower clamps (left 240, right 300) |
| < 960 | One column, page scrolls. Rows: header, stage (`min-height: 48dvh`), left and right sidebars side by side from 560 px (stacked below), footer |

**Components** (`components.css`, `chat.css`, `overlays.css`):

- **Panel**: `--bg-panel`, 1 px `--border`, `--radius-md`, no blur or shadow. Header row 40 px with a 13 px uppercase muted title and a count badge in `--accent-text`.
- **Buttons**: `.btn` (neutral), `.btn.primary` (accent fill), `.btn.secondary` (outline), `.icon-btn`, `.chip`. Min height 32 px, 2 px accent focus ring, hover and active states, disabled at 50% opacity.
- **Inputs**: shared rule for input, select, textarea: `--bg-input`, border, accent border on focus.
- **Rows** (`.ground-truth-row`, `.object-row`): flex, label wraps, ID badge fixed, hover `--bg-hover`, selected uses `--accent-soft` plus an accent left bar.
- **Chat**: history `flex: 1; overflow-y: auto`. Turns are bubbles (user bubble tinted accent, assistant neutral). Suggestions wrap in a capped, scrollable strip. The form is pinned at the bottom.
- **Status pills**, **kbd**, **toast**, **loading splash** (kept, restyled with tokens), and **debug drawer** (toggle plus panel) are restyled in the same set.
- `@media (prefers-reduced-motion: reduce)` disables the loading spin and transitions.

## Testing Strategy

### Validation Approach

First surface counterexamples on the unfixed code, then verify the fix and preservation. Because the pointer and key logic is inline in a hook that needs WebGL, the first step is a behaviour-preserving extraction of that logic into `engine/viewerInput.ts`. The exploratory tests run against the extracted, still-unfixed code.

Test tooling: `vitest` and `fast-check` are already devDependencies. DOM tests need a DOM environment. This adds `jsdom` as a devDependency, with `// @vitest-environment jsdom` in the test files. jsdom has no `setPointerCapture`, so tests stub it on the element. `three` raycasting works on plain meshes without WebGL.

### Exploratory Bug Condition Checking

**Goal**: Surface counterexamples that demonstrate the bug BEFORE implementing the fix. Confirm or refute the root causes. If a cause is refuted (for example, if chat focus alone does not break drag), re-hypothesise.

**Test Plan**: Extract the code verbatim, write tests that assert the fixed behaviour, run them, and record which fail.

**Test Cases**:
1. **Press on object starts drag**: Build a hitbox at the origin, press at a pointer position over it, then fire a `pointermove` with `movementX`. Assert `look.yaw` changed (will fail on unfixed code).
2. **Drag after selection**: Select an object via a press, release, press again on empty space and move. Assert the camera rotates. This tells us whether any state latches (may pass; refutes a latch theory).
3. **Pick region size**: Build 704 random boxes and fire presses at random pixels. Count presses that hit with the current `intersectObjects(group.children, true)` versus hitbox-only (will show a high hit rate on unfixed code).
4. **Placement press**: With a placement label, press and move. Assert no marker is placed and the camera rotates (will fail on unfixed code).
5. **Chat focus handoff**: Focus a textarea, press on the canvas. Assert `document.activeElement` is the canvas and `pressedKeys` is empty (may fail on unfixed code).
6. **Fly-to override**: Start a fly-to, drag, advance fake timers. Assert the user's yaw wins (will fail on unfixed code).
7. **Overlay strips (manual)**: In the browser, press at the bottom edge of the screen and at the top row, and check what `document.elementFromPoint` returns.

**Expected Counterexamples**:
- Press over a hitbox leaves `look` unchanged after movement.
- A large fraction of random presses hit some `groundTruthId` object when wireframes are in the pick set.
- Possible causes: early `return`, line-threshold pick region, missing focus handoff, fly-to overwrite, full-width pointer-capturing strips.

### Fix Checking

**Goal**: Verify that for all inputs where the bug condition holds, the fixed handler produces the expected behaviour.

**Pseudocode:**
```
FOR ALL input WHERE isBugCondition(input) DO
  result := attachPointerInput_fixed(input)
  ASSERT expectedBehavior(result)
END FOR

FUNCTION expectedBehavior(result)
  RETURN result.dragging == true
     AND isEditable(document.activeElement) == false
     AND result.pressedKeys IS EMPTY WHEN focus was in a text field
     AND (result.hitId == null OR result.selectedId == result.hitId)
     AND lookChangesWith(subsequent pointermove)
END FUNCTION
```

### Preservation Checking

**Goal**: Verify that for all inputs where the bug condition does NOT hold, the fixed code matches the original.

**Pseudocode:**
```
FOR ALL input WHERE NOT isBugCondition(input) DO
  ASSERT original(input) = fixed(input)
END FOR
```

**Testing Approach**: Property-based testing, because it covers many pointer positions, movement sequences and key sequences. The "original" side is a snapshot of the extracted module's pre-fix output, recorded before the fix is applied.

**Test Plan**: Observe behaviour on the unfixed extracted code for drags on empty space, wheel events, movement keys and text-field typing, then write properties that capture it.

**Test Cases**:
1. **Empty-space drag**: For random `movementX/Y` sequences, yaw and pitch (clamped to `MAX_PITCH`) match the original.
2. **Wheel and keys**: Wheel deltas move the camera along the view direction. Movement keys with the scene focused produce the same `pressedKeys`. Keys with an editable target never enter `pressedKeys`.
3. **Direct-hit selection**: A press whose ray passes through a hitbox selects the same ID as before. For a set of boxes, the nearest hitbox is chosen.
4. **Placement position**: A stationary click in placement mode places a marker at the same floor-plane point as the old press-time ray.
5. **Chat behaviour**: Enter submits, Shift+Enter inserts a newline, suggestions send (component test with `react-dom` and jsdom).
6. **Feature smoke**: Inspector, Focus, Clear, Reset view, exports and the debug toggle callbacks still fire (component tests with stubbed props).

### Unit Tests

- `isEditableTarget` for input, textarea, select, contentEditable, button, canvas, null.
- `attachPointerInput`: press-on-hit starts a drag; press-on-empty starts a drag; placement defers to release; a move beyond 4 px cancels the placement; pointer capture is set and released; an active editable element is blurred.
- `attachKeyboardInput`: add and remove, editable-target guard, `focusin` clears keys, window blur clears keys, keyup always removes.
- Fly-to cancellation resolves its promise.
- `GroundTruthOverlay`: hitboxes are flagged; labels exist only for selected and highlighted annotations; disposal runs.
- `SceneExplorer` markup: category summary renders `{cat} × {count}` entries; all rows render their full text.
- `TopNav` markup: status pills are separate elements with text; no `SceneGallery` strings anywhere (`Scene library`, `Choose a 3DGS file`).

### Property-Based Tests

- For any sequence of presses (random positions over a random box set), movements and releases, every press leaves the camera responsive to the next movement (Property 1).
- For any pair of random boxes and cursor positions, picking returns the nearest hitbox and never a wireframe or sprite.
- For random key sequences interleaved with focus changes, `pressedKeys` never contains a key whose keyup has been seen, and is empty after focus enters a text field.
- For random drag sequences with no objects hit and no focus, the new yaw/pitch equals the original formula (Property 2).
- For random annotation lists (0 to 1000, random labels), the overlay creates at most `selected + highlighted` sprites.

### Integration Tests

- Mount the shell with stubbed engine and data: select an object from the Scene Explorer, check the Inspector, Focus and Clear.
- Chat flow: type, submit, receive a stubbed response, click a result chip, check `onFlyTo`.
- Layout verification (manual checklist, 1920×1080, 1440×900, 1280×720, 1024×768, 800×1000): no two panel rectangles intersect (inspect with DevTools or `getBoundingClientRect`), Scene Explorer with 704 rows scrolls inside its panel, the longest category summary wraps, the status line reads `● Backend connected  ● Scene ready`, the chat history scrolls and the input stays visible, the debug drawer opens inside the stage and does not cover the sidebars.
- Browser smoke test: click an object, drag to look; type in chat, press the scene, drag, press W; start placement, drag to look, click the floor; select from the list during a fly-to and drag.
- `npm run build` and `npm run lint` pass. Searching `src/` for `SceneGallery`, `scene-gallery`, `Choose a 3DGS file` and `App.css` returns nothing.

## Decisions to Confirm

These are assumptions made in this design. Each is cheap to change.

1. **Label declutter.** Only selected and highlighted objects get a 3D label. All 704 wireframes stay visible, dimmed. If you want labels for everything, the alternative is a "Show all labels" toggle in the debug drawer.
2. **Select on press.** Selecting on press follows 2.3 literally. A drag that starts on an object also selects it. Selecting on release only for stationary clicks would avoid that, at the cost of departing from 2.3.
3. **Placement moves to release.** Placement is deferred to the release of a stationary click so the user can look around while in placement mode. Placement is not covered by an existing requirement, but 1.3 names markers as an example.
4. **Responsive behaviour below 960 px.** The page scrolls with stacked panels instead of hiding the left and right docks as the current CSS does.
5. **Not included.** An Escape-to-blur shortcut in the chat, modifier-key filtering for Ctrl+W/S/D, and surfacing the unused `status` string in the UI.
