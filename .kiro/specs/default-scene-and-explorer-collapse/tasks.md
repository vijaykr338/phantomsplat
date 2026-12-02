# Implementation Plan: Default Scene and Explorer Collapse

## Overview

All work is in `frontend/src` (React + TypeScript, Vitest + fast-check). The Spark `SplatMesh` renderer and the backend API contract are not touched. The plan builds the shared leaf modules first (`defaultScene.ts`, `explorerCollapse.ts`), then the router, the fallback guard and `App.tsx`, then the demo removal, then the Scene Explorer collapse UI, and ends with the quality gates.

Notes on the existing code that shape the tasks:

- `useViewerEngine.ts` already exports `START_POSITION`, `START_TARGET` and `lookAnglesFrom`, and `resetViewRef` is the single reset entry point (used by Reset_View and the return-to-overview action).
- `frontend/package.json` has no `test` script and no `@testing-library/react`. Run tests with `npx vitest --run`. Component tests use `// @vitest-environment jsdom` (the pragma already used in `useGaussianHighlights.test.ts`) with `react-dom/client` and `act`.
- Between tasks 2.1 and 4.3, `tsc -b` may report errors in files that still use the old `demo` route field. The type check is only required to be clean at checkpoint 6.

## Tasks

- [x] 1. Default scene constant and opening/reset camera view
  - [x] 1.1 Create `frontend/src/defaultScene.ts`
    - Export `DEFAULT_SCENE_ID = '0001_839920'`, `DEFAULT_SCENE_VIEW` (the `Anchor` with position `[-0.15865, 1.6, 5.89227]`, target `[0.6385, 1.47196, 5.30222]`) and `openingViewFor(sceneId): Anchor | null`.
    - Import only the `Anchor` type from `./anchors`; do not modify `anchors.ts` (its `anchors` list stays available to the saved views panel).
    - Comment that the view is already in viewer space: no source-to-viewer transform and no `rotationX`.
    - _Requirements: 5.1, 5.2, 5.5, 5.7, 5.9_

  - [x] 1.2 Add the `openingView` option to `frontend/src/hooks/useViewerEngine.ts`
    - Add optional `openingView?: Anchor` to `UseViewerEngineOptions`.
    - Compute `startPosition` and `startTarget` once from `openingView`, falling back to `START_POSITION` / `START_TARGET`.
    - Use them at both the mount-time camera placement (around line 111) and inside `resetView()` (around line 189), with `lookAnglesFrom(startPosition, startTarget)` for yaw and pitch.
    - Do not apply `rotationX` or `sceneTransform` to the opening view. Leave the `SplatMesh` / `SparkRenderer` setup unchanged.
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 9.10_

  - [x] 1.3 Write tests for `openingViewFor` in `frontend/src/defaultScene.test.ts`
    - **Property 5: Opening-view selection is total and exclusive**
    - Use `fc.string()` filtered to exclude `DEFAULT_SCENE_ID` for the `null` branch, and an explicit case for `DEFAULT_SCENE_ID` returning `DEFAULT_SCENE_VIEW`.
    - Add an example test that `DEFAULT_SCENE_VIEW.position` and `.target` equal the values in Requirement 5.1.
    - **Validates: Requirements 5.1, 5.5, 5.6, 5.7, 9.6**

  - [ ]* 1.4 Write a property test for `lookAnglesFrom` in `frontend/src/hooks/useViewerEngine.lookAngles.test.ts`
    - **Property 6: Look angles face the target**
    - Generate two distinct `THREE.Vector3` points with `fc.float()` triples (skip `from === to`), rebuild the forward vector from the returned yaw and pitch, and compare it with the normalised `to - from` within an epsilon.
    - **Validates: Requirements 5.8**

- [x] 2. Router rewrite
  - [x] 2.1 Rewrite `frontend/src/useSceneRoute.ts`
    - Export `Route { sceneId: string | null; isRootRoute: boolean }`, `parseHash`, `sceneHash(sceneId)` (no demo argument, no query string), and `libraryHash()` returning `'#/scenes'`.
    - `parseHash` strips any `?query` first, then classifies: `#/scenes` gives the library, a valid `#/scene/<id>` (percent-decodable and matching `SCENE_ID_PATTERN`) gives that scene, and everything else gives `DEFAULT_SCENE_ID`. `isRootRoute` is true only for `''`, `'#'` and `'#/'`.
    - `useSceneRoute` returns `sceneId`, `isRootRoute`, `lastSceneId`, `open`, `openLibrary` (sets the hash to `#/scenes`) and `replaceLibrary` (uses `history.replaceState` with `#/scenes` and updates hook state directly, since `replaceState` fires no `hashchange`).
    - Remove the `demo` field and every `?demo=1` code path. Keep the `hashchange` listener and the `phantomsplat.lastScene` handling.
    - _Requirements: 1.1, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 2.2, 3.6, 4.5, 4.6, 4.12_

  - [x] 2.2 Rewrite the property tests in `frontend/src/useSceneRoute.test.ts`
    - **Property 1: Scene and library hash round trip**
    - **Property 2: Fallback totality**
    - **Property 3: Query strings never change the resolved route**
    - Generate ids matching `SCENE_ID_PATTERN` for Property 1 and 3 (query strings include none, `?demo=1`, `?demo=0` and arbitrary text). For Property 2, filter `fc.string()` to exclude well-formed library and scene hashes.
    - Remove every `demo` expectation from the file.
    - **Validates: Requirements 1.1, 1.3, 1.4, 1.5, 1.6, 1.8, 4.6, 4.12, 9.1, 9.2**

  - [x] 2.3 Add example tests to `frontend/src/useSceneRoute.test.ts`
    - Root_Route cases `''`, `'#'`, `'#/'` resolve to the default scene with `isRootRoute` true.
    - Invalid ids: `..`, `a%2Fb`, `a b`, a 65-character id, malformed percent-encoding.
    - `openLibrary()` sets `window.location.hash` to `#/scenes`; `open(id)` sets a hash with no query string.
    - A `hashchange` event re-resolves the route; `replaceLibrary()` leaves `history.length` unchanged and sets the hash to `#/scenes`.
    - _Requirements: 1.2, 1.7, 2.2, 2.4, 3.6, 9.1, 9.3_

- [x] 3. Default-scene fallback guard, Viewer wiring and App
  - [x] 3.1 Create `frontend/src/hooks/useDefaultSceneGuard.ts`
    - Export a pure `isDefaultSceneAvailable(list, sceneId)` that returns true only when the list has an entry with that id and `ready === true`.
    - Export `useDefaultSceneGuard({ enabled, isRootRoute, sceneId, assetsPhase, assetsCanRetry, onUnavailable })`. One effect, only for the Root_Route, calls `fetchScenes` with an `AbortController` and calls `onUnavailable` when the availability check is false; a failed fetch is swallowed. A second effect calls `onUnavailable` when `assetsPhase === 'error' && !assetsCanRetry`.
    - Use the existing `AssetsPhase` / `canRetry` shape from `hooks/useSceneAssets.ts` and `fetchScenes` from `api/scenesApi.ts`; do not change either.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.7_

  - [x] 3.2 Update `frontend/src/Viewer.tsx` for the guard, the opening view and demo removal
    - Replace the `demo` prop with `guardDefaultScene`, `isRootRoute` and `onDefaultSceneUnavailable`. Call `useDefaultSceneGuard` in the outer `Viewer` next to `useSceneAssets`. Keep the existing `LoadingScreen` error state with retry and back controls for retryable errors.
    - Make the loading/error back control and the TopNav "Scenes" button call `onOpenLibrary` (which now sets `#/scenes`).
    - In `SceneView`, compute `openingViewFor(scene.id) ?? undefined` once and pass it to `useViewerEngine` as `openingView`.
    - Delete `resetDemo` and the `demo` prop on `SceneView`. Stop passing `onResetDemo` to `TopNav` and `demo` to `PhantomChat`. Render `DebugDrawer` in every state.
    - _Requirements: 2.1, 2.3, 3.3, 3.4, 4.4, 4.10, 5.1, 5.3, 5.4, 5.5, 5.6, 5.7_

  - [x] 3.3 Rewrite `frontend/src/App.tsx`
    - Read `sceneId`, `isRootRoute`, `lastSceneId`, `open`, `openLibrary`, `replaceLibrary` from `useSceneRoute`.
    - Hold `defaultUnavailable` state. `onDefaultSceneUnavailable` sets it and calls `replaceLibrary`.
    - Render `<Viewer key={sceneId} sceneId guardDefaultScene={sceneId === DEFAULT_SCENE_ID} isRootRoute onOpenLibrary={openLibrary} onDefaultSceneUnavailable />` for a scene, otherwise `<SceneLibrary lastSceneId onOpen={open} defaultUnavailable={defaultUnavailable} />`. The key no longer includes `demo`.
    - Set `defaultUnavailable` only in `onDefaultSceneUnavailable` (the fallback replace to `#/scenes`). Add `useEffect(() => { if (sceneId !== null) setDefaultUnavailable(false) }, [sceneId])` so the flag is cleared when the route resolves to any scene and when the user leaves the library. The banner must not reappear after the user opens scene `0001_839920` from a card and returns to the library.
    - _Requirements: 1.2, 2.6, 3.1, 3.2, 3.3, 3.5, 3.6, 3.8, 4.12, 4.13_

  - [ ]* 3.4 Write tests for the guard in `frontend/src/hooks/useDefaultSceneGuard.test.ts`
    - **Property 4: Default-scene availability predicate**
    - Generate arbitrary scene lists with `fc.array` and check `isDefaultSceneAvailable` returns true exactly when the entry exists and `ready` is true.
    - Example tests with a mocked `fetchScenes`: a non-retryable asset error calls `onUnavailable` (3.3), a retryable error does not (3.4), a rejected `fetchScenes` does not call `onUnavailable` by itself (3.7), and a missing or not-ready entry calls it only on the Root_Route (3.1, 3.2).
    - **Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.7**

  - [x] 3.5 Write tests for `frontend/src/App.test.tsx`
    - Mock `./Viewer` and `./components/SceneLibrary` with `vi.mock` so no renderer starts. The mocked library records its `defaultUnavailable` prop and exposes a way to call `onOpen`.
    - Root hash renders the Viewer for `0001_839920` and not the library (1.2). Changing the hash to `#/scenes` unmounts the Viewer and renders the library (2.6).
    - When the mocked Viewer calls `onDefaultSceneUnavailable`, the library receives `defaultUnavailable` true and the hash is `#/scenes` with no new history entry (3.5, 3.6).
    - Fallback flag lifecycle: after the fallback, call the library's `onOpen('0001_839920')`, assert the Viewer renders and the flag is cleared, then navigate back to `#/scenes` and assert the library receives `defaultUnavailable` false (3.8). Also assert the flag is false when the library is opened directly, with no fallback (3.8).
    - _Requirements: 1.2, 2.6, 3.5, 3.6, 3.8_

- [x] 4. Remove demo markings
  - [x] 4.1 Update `frontend/src/components/TopNav.tsx`
    - Remove the `onResetDemo` prop and the "Reset demo" button. Keep `onReset` and `onOpenLibrary`.
    - _Requirements: 4.3_

  - [x] 4.2 Update `frontend/src/components/PhantomChat.tsx`
    - Remove the `demo` prop. Label the suggestions group "Example questions" in every state and keep the example chips.
    - Reword the `PRESETS` comment that mentions a guided demo.
    - _Requirements: 4.8, 4.9, 4.14_

  - [x] 4.3 Update `frontend/src/components/SceneLibrary.tsx`
    - Remove the "Try the guided demo" hero (`demo-hero`), the "Start the demo" button, the "Demo scene" badge (`scene-card__badge--demo`), `demoScene` / `isDemo` and the `{ demo }` option on `onOpen`. Do not read `SceneList.demo_scene_id`; leave the field in `api/scenesApi.ts`.
    - Cards call `onOpen(sceneId)` only, and the "Last opened" badge stays driven by `phantomsplat.lastScene`.
    - Add the `defaultUnavailable?: boolean` prop and render `<p className="library__notice" role="alert">The default scene could not be opened. Choose a scene below.</p>` when it is true.
    - _Requirements: 2.4, 2.5, 3.5, 4.1, 4.2, 4.6, 4.11_

  - [x] 4.4 Update `frontend/src/styles/library.css`
    - Delete the `.demo-hero*` rules and `.scene-card__badge--demo`. Add `.library__notice` as a small banner using the existing warning colour tokens (amber), matching the `.warning` treatment.
    - _Requirements: 3.5, 4.7_

  - [ ]* 4.5 Write absence tests for `TopNav`, `SceneLibrary` and `PhantomChat`
    - Add `TopNav.test.tsx`, `SceneLibrary.test.tsx` and `PhantomChat.test.tsx` (jsdom, `react-dom/client` + `act`; mock `fetchScenes` for the library).
    - Assert there is no "Reset demo" button, no `.demo-hero`, no `.scene-card__badge--demo`, no "Start the demo" button, the "Last opened" badge is on the stored scene's card, a card click calls `onOpen` with the id only, the `defaultUnavailable` banner renders, and the chat group `aria-label` is always "Example questions" with chips present.
    - _Requirements: 2.4, 2.5, 3.5, 4.1, 4.2, 4.3, 4.8, 4.9, 4.13_

  - [x] 4.6 Sweep remaining demo wording in `frontend/src` and `frontend/docs`
    - Run a case-insensitive search for `demo`, skipping test files (`*.test.ts`, `*.test.tsx`), and remove or reword every hit except the `demo_scene_id` field in `api/scenesApi.ts` and the test title "finds the splats of the demo table" in `engine/gaussianSupport.scene.test.ts`.
    - Check the remaining comments in `Viewer.tsx`, `useSceneRoute.ts` and the touched component files.
    - _Requirements: 4.6, 4.14_

  - [ ]* 4.7 Add a source-scan test in `frontend/src/noDemoMarkings.test.ts`
    - Read every file under `frontend/src` and `frontend/docs` with `node:fs`, skipping any file whose name matches `*.test.*` (including `*.test.ts` and `*.test.tsx`, which legitimately use `?demo=1`, "Reset demo" and `.demo-hero` to assert legacy-link behaviour and removal, and which includes this test file). Assert no remaining file contains `demo` (case-insensitive) except the two exclusions in Requirement 4.14: the `demo_scene_id` field in `api/scenesApi.ts` and the "finds the splats of the demo table" title in `engine/gaussianSupport.scene.test.ts`.
    - Also assert `library.css` has no selector starting with `.demo-hero` and no `.scene-card__badge--demo`.
    - _Requirements: 4.7, 4.14_

- [x] 5. Collapsible Scene Explorer
  - [x] 5.1 Create `frontend/src/explorerCollapse.ts`
    - Export `readExplorerCollapsed(storage = window.localStorage)` and `writeExplorerCollapsed(value, storage = window.localStorage)` using the key `phantomsplat.explorerCollapsed`.
    - Read returns true only for the exact string `"true"`; a missing key, any other string, or a throwing `getItem` returns false. Write stores `String(value)` and swallows a throwing `setItem`.
    - _Requirements: 7.1, 7.3, 7.4, 7.5_

  - [x] 5.2 Write tests in `frontend/src/explorerCollapse.test.ts`
    - **Property 7: Collapse-state persistence is total and defaults safely**
    - Property: write then read on the same fake storage returns the value; any stored string other than `"true"` reads as false.
    - Examples: empty store, stored `"true"`, stored `"false"`, unrecognised values (`"1"`, `"yes"`, `""`), and storage doubles whose `getItem` / `setItem` throw (write must not throw).
    - **Validates: Requirements 7.1, 7.3, 7.4, 7.5, 9.4**

  - [x] 5.3 Add the collapse toggle to `frontend/src/components/SceneExplorer.tsx`
    - Add props `collapsed: boolean` and `onToggleCollapsed: () => void`.
    - Render one `<button type="button" className="explorer-toggle icon-btn">` in the panel header with `aria-expanded={!collapsed}`, `aria-controls="scene-explorer-content"`, and `aria-label` "Collapse Scene Explorer" / "Expand Scene Explorer". Reuse the same element in both states so focus stays on it.
    - Wrap the existing body in `<div id="scene-explorer-content" hidden={collapsed}>`. Hide the title text when collapsed. Add `ground-truth-panel--collapsed` to the `<aside>` when collapsed.
    - Give the loading, error and empty early-return branches the same header toggle and wrapper.
    - _Requirements: 6.1, 6.3, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_

  - [x] 5.4 Wire the collapse state in `frontend/src/Viewer.tsx`
    - In `SceneView`, add `const [explorerCollapsed, setExplorerCollapsed] = useState(readExplorerCollapsed)` and an effect that calls `writeExplorerCollapsed(explorerCollapsed)`.
    - Add `sidebar--left-collapsed` to the `.sidebar--left` wrapper when collapsed and pass `collapsed` / `onToggleCollapsed` to `SceneExplorer`.
    - Do not add resize code: the existing `ResizeObserver` in `useViewerEngine` resizes the canvas when the stage widens. Do not touch `selectedGroundTruthId`, highlight state or `chatEpoch`.
    - _Requirements: 6.2, 6.5, 6.6, 6.7, 6.8, 6.9, 7.2, 7.6_

  - [x] 5.5 Add the rail and transition styles in `frontend/src/styles/layout.css`
    - `.sidebar--left` gets `transition: width 200ms ease`. `.sidebar--left-collapsed` gets `width: 48px; overflow: hidden`. `.app-shell:has(.sidebar--left-collapsed)` sets the left grid column to `48px` while keeping the other columns.
    - `.explorer-toggle` gets `min-width: 32px; min-height: 32px` and a visible `:focus-visible` outline using the violet accent token.
    - `@media (prefers-reduced-motion: reduce)` sets `transition: none` on `.sidebar--left`. Check `components.css` for any rule that fixes the explorer panel's width and make it follow the rail.
    - _Requirements: 6.4, 6.5, 8.8, 8.9, 8.10_

  - [x] 5.6 Write tests for the toggle in `frontend/src/components/SceneExplorer.test.tsx`
    - **Property 8: Toggle ARIA state correspondence**
    - Render `SceneExplorer` for both `collapsed` values (jsdom, `react-dom/client` + `act`) and assert `aria-expanded` and `aria-label`.
    - Examples: the toggle is a `button` with `type="button"` (8.1); `aria-controls` equals the content wrapper id (8.4); a click calls `onToggleCollapsed` (8.5); focus stays on the toggle after a re-render with the flipped prop (8.6); the content wrapper has `hidden` exactly when collapsed (8.7).
    - **Validates: Requirements 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 9.5**

  - [ ]* 5.7 Write collapse behaviour tests in `frontend/src/Viewer.collapse.test.tsx`
    - Mock `useViewerEngine`, `useSceneAssets` and the heavy child components so no renderer starts.
    - Assert the stored `"true"` value renders the collapsed class on first render (7.2), toggling writes the new value under `phantomsplat.explorerCollapsed` (7.1), a throwing `localStorage` does not break toggling (7.5), a remount keeps the stored state (7.6), `DebugDrawer` renders regardless of how the scene was opened (4.10), and the selected id and chat props are unchanged across a toggle (6.8, 6.9).
    - _Requirements: 4.10, 6.8, 6.9, 7.1, 7.2, 7.5, 7.6_

- [x] 6. Final checkpoint - Run the quality gates
  - From `frontend/`, run `npx tsc -b` and confirm zero type errors.
  - From `frontend/`, run `npx vitest --run` and confirm zero failing tests.
  - From `frontend/`, run `npm run build` and confirm it completes without errors.
  - Confirm `git diff --stat` shows no change under `backend/`, and no change to the `SplatMesh` / `SparkRenderer` setup in `useViewerEngine.ts` beyond the opening-view option.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 9.7, 9.8, 9.9, 9.10_

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP. The tests that Requirement 9 says shall exist (1.3, 2.2, 2.3, 5.2, 5.6) and the App fallback-flag tests (3.5) are required and carry no `*`. The remaining `*` tasks (1.4, 3.4, 4.5, 4.7, 5.7) are additional coverage. The final checkpoint's `vitest --run` covers whichever tests exist.
- Each task references the requirement clauses it satisfies.
- Property tests use fast-check (already a dev dependency) and map to Properties 1 to 8 in the design.
- `Viewer.tsx` is edited in tasks 3.2, 5.4 and 4.6, and `useViewerEngine.ts` in 1.2. These are placed in separate waves so they never run in parallel.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "5.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "2.1", "3.1", "5.2", "5.3", "5.5"] },
    { "id": 2, "tasks": ["1.4", "2.2", "3.2", "3.4", "5.6"] },
    { "id": 3, "tasks": ["2.3", "4.1", "4.2", "4.3", "4.4"] },
    { "id": 4, "tasks": ["3.3", "4.5", "5.4"] },
    { "id": 5, "tasks": ["3.5", "5.7"] },
    { "id": 6, "tasks": ["4.6"] },
    { "id": 7, "tasks": ["4.7"] }
  ]
}
```
