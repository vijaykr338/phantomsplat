# Design Document

## Overview

This feature changes four things in `frontend/src`, with no change to the Gaussian Splatting renderer (`@sparkjsdev/spark`'s `SplatMesh`/`SparkRenderer`) or the backend API contract:

1. **Routing** (`useSceneRoute.ts`, `App.tsx`): `#/` now opens scene `0001_839920` directly instead of the Scene_Library. The library moves to `#/scenes`. Any hash that isn't the library hash or a well-formed scene hash falls back to the default scene. A guard in `Viewer.tsx` watches for the default scene being genuinely unavailable (missing, not ready, or failing to load) and automatically returns to the library with an explanatory message.
2. **Default camera view** (`defaultScene.ts`, `useViewerEngine.ts`): scene `0001_839920` opens at — and resets to — one fixed, named camera anchor expressed in viewer space. Every other scene keeps today's automatic framing.
3. **Demo removal**: every demo-specific prop, button, badge, section, query parameter and CSS rule is deleted from `Viewer.tsx`, `TopNav.tsx`, `PhantomChat.tsx`, `SceneLibrary.tsx`, `App.tsx`, `useSceneRoute.ts` and `library.css`. `DebugDrawer` is shown unconditionally. The `demo_scene_id` field stays in the `SceneList` type (it mirrors a real backend field) but no UI component reads it any more.
4. **Collapsible Scene Explorer** (`SceneExplorer.tsx`, `Viewer.tsx`, `layout.css`): the left sidebar can collapse to a 48px rail. The collapsed/expanded flag is a single piece of state, persisted to `localStorage`, read synchronously before first paint, and shared by every scene.

None of these changes touch `backend/`, the Pydantic models, or the `/api/*` contracts. The only backend-adjacent surface touched is the `SceneList.demo_scene_id` field, which is kept in the TypeScript type per Requirement 4.11 and simply goes unread.

## Architecture

```mermaid
graph TD
    Hash["window.location.hash"] -->|hashchange| USR[useSceneRoute]
    USR -->|Route: sceneId or null| App[App.tsx]
    App -->|sceneId| V["Viewer (outer)"]
    App -->|null| SL[SceneLibrary]

    V --> USA[useSceneAssets]
    V --> DSG["useDefaultSceneGuard\n(Scene_List pre-check + asset-failure watch)"]
    DSG -->|onUnavailable| App
    USA -->|ready| SV["SceneView (inner)"]

    SV --> UVE[useViewerEngine]
    DEF[defaultScene.ts\nDEFAULT_SCENE_ID, DEFAULT_SCENE_VIEW, openingViewFor] --> USR
    DEF --> SV
    SV -->|openingView| UVE

    SV --> SE[SceneExplorer]
    SV -->|explorerCollapsed| EC[explorerCollapse.ts\nread/write localStorage]
    SV --> DD[DebugDrawer]
    SV --> PC[PhantomChat]
    SV --> TN[TopNav]
```

`defaultScene.ts` is the single new leaf module shared by the router and the viewer, which avoids a circular import between `useSceneRoute.ts` (routing) and `useViewerEngine.ts`/`anchors.ts` (camera). `anchors.ts` itself is untouched (Requirement 5.9).

## Components and Interfaces

### `defaultScene.ts` (new)

```typescript
import type { Anchor } from './anchors'

/** Opened for `#/`, and the id the fallback guard watches. */
export const DEFAULT_SCENE_ID = '0001_839920'

/** Fixed opening/reset view for the Default_Scene, already in viewer space: no source-to-viewer
 *  transform and no scene-rotation is applied to it. */
export const DEFAULT_SCENE_VIEW: Anchor = {
  id: 'view',
  name: 'New view',
  position: [-0.15865, 1.6, 5.89227],
  target: [0.6385, 1.47196, 5.30222],
}

/** Requirement 5.7: the one place that decides which opening pose a scene gets. Both the initial
 *  camera placement and Reset_View in useViewerEngine read this function, never the constant directly. */
export function openingViewFor(sceneId: string): Anchor | null {
  return sceneId === DEFAULT_SCENE_ID ? DEFAULT_SCENE_VIEW : null
}
```

### `useSceneRoute.ts` (rewritten)

```typescript
export interface Route {
  /** null means the Scene_Library. */
  sceneId: string | null
  /** True only for the empty hash, '#', or '#/' — used by the default-scene availability guard. */
  isRootRoute: boolean
}

export function parseHash(hash: string): Route
export function sceneHash(sceneId: string): string      // '#/scene/<encoded id>', no query string
export function libraryHash(): string                   // '#/scenes'

export function useSceneRoute(): {
  sceneId: string | null
  isRootRoute: boolean
  lastSceneId: string | null
  open: (id: string) => void          // pushes a new hash
  openLibrary: () => void             // pushes '#/scenes'
  replaceLibrary: () => void          // replaces the current history entry with '#/scenes'
}
```

`parseHash` strips any `?query` before classifying the path, so a legacy `?demo=1` (or any other query string) never changes the outcome (Requirement 4.6, 4.12):

```typescript
export function parseHash(hash: string): Route {
  const path = hash.split('?')[0]
  const isRootRoute = path === '' || path === '#' || path === '#/'
  if (path === libraryHash()) return { sceneId: null, isRootRoute: false }

  const match = path.match(/^#\/scene\/([^/?#]+)$/)
  if (match) {
    try {
      const id = decodeURIComponent(match[1])
      if (SCENE_ID_PATTERN.test(id)) return { sceneId: id, isRootRoute: false }
    } catch { /* fall through to the default */ }
  }
  return { sceneId: DEFAULT_SCENE_ID, isRootRoute }
}
```

`replaceLibrary` uses `history.replaceState` (Requirement 3.6) instead of assigning `location.hash`, because a plain hash assignment always pushes a new history entry. `replaceState` does not fire `hashchange`, so it updates the hook's own state directly:

```typescript
const replaceLibrary = useCallback(() => {
  const url = new URL(window.location.href)
  url.hash = libraryHash()
  window.history.replaceState(null, '', url)
  setRoute(parseHash(libraryHash()))
}, [])
```

`open`/`openLibrary` keep today's behaviour of assigning `window.location.hash` (a normal, back-button-friendly push), used for every user-initiated navigation (TopNav "Scenes", scene cards, the library's own back/cancel controls).

### `App.tsx` (rewritten)

```tsx
function App() {
  const { sceneId, isRootRoute, lastSceneId, open, openLibrary, replaceLibrary } = useSceneRoute()
  const [defaultUnavailable, setDefaultUnavailable] = useState(false)

  // Clear the fallback banner flag whenever the route resolves to a scene (any scene, including
  // 0001 opened from a card). The effect depends only on sceneId, so it does not run when the
  // fallback sets the flag and the route moves to the library in the same callback.
  useEffect(() => {
    if (sceneId !== null) setDefaultUnavailable(false)
  }, [sceneId])

  const onDefaultSceneUnavailable = useCallback(() => {
    setDefaultUnavailable(true)
    replaceLibrary()
  }, [replaceLibrary])

  return sceneId ? (
    <Viewer
      key={sceneId}
      sceneId={sceneId}
      guardDefaultScene={sceneId === DEFAULT_SCENE_ID}
      isRootRoute={isRootRoute}
      onOpenLibrary={openLibrary}
      onDefaultSceneUnavailable={onDefaultSceneUnavailable}
    />
  ) : (
    <SceneLibrary lastSceneId={lastSceneId} onOpen={open} defaultUnavailable={defaultUnavailable} />
  )
}
```

`defaultUnavailable` has a defined lifecycle (Requirement 3.8):

- **Set** only in `onDefaultSceneUnavailable`, which is the fallback replace to `#/scenes`. No other code path sets it.
- **Cleared** by the `useEffect` on `sceneId` as soon as the route resolves to any scene, which covers both the user opening a scene (including `0001_839920` from a card) and any other navigation that leaves the library.
- The banner therefore shows on the library reached by the fallback, and does not reappear when the user opens scene `0001_839920` from a card and later returns to the library with the TopNav "Scenes" button or the browser back button.

The effect depends on `[sceneId]` only. When the fallback runs, `setDefaultUnavailable(true)` and `replaceLibrary()` happen in one callback, and the route changes from the default scene to `null`, so the effect runs with `sceneId === null` and does not clear the flag that was just set.

### `hooks/useDefaultSceneGuard.ts` (new)

Encapsulates Requirement 3's two independent checks: the one-time Scene_List pre-check (only when the route is the Root_Route), and the continuous watch over `useSceneAssets`'s result (for any route that resolved to the default scene, including explicit `#/scene/0001_839920` links).

```typescript
export function useDefaultSceneGuard(options: {
  enabled: boolean           // sceneId === DEFAULT_SCENE_ID
  isRootRoute: boolean
  sceneId: string
  assetsPhase: AssetsPhase
  assetsCanRetry: boolean
  onUnavailable: () => void
}): void {
  const { enabled, isRootRoute, sceneId, assetsPhase, assetsCanRetry, onUnavailable } = options

  // Requirement 3.1/3.2/3.7: a one-time list check, only for the Root_Route. A failed list fetch is
  // swallowed; the asset-fetch watch below still runs and covers the fallback (Requirement 3.7).
  useEffect(() => {
    if (!enabled || !isRootRoute) return
    const controller = new AbortController()
    fetchScenes(controller.signal)
      .then((list) => {
        const entry = list.scenes.find((scene) => scene.id === sceneId)
        if (!entry || !entry.ready) onUnavailable()
      })
      .catch(() => { /* Requirement 3.7: rely on the asset-fetch outcome instead */ })
    return () => controller.abort()
  }, [enabled, isRootRoute, sceneId, onUnavailable])

  // Requirement 3.3: a non-retryable asset error for the default scene also triggers the fallback,
  // regardless of how the route was reached.
  useEffect(() => {
    if (!enabled) return
    if (assetsPhase === 'error' && !assetsCanRetry) onUnavailable()
  }, [enabled, assetsPhase, assetsCanRetry, onUnavailable])
}
```

`Viewer` (the outer component, which already owns the `useSceneAssets` loader) calls this hook and otherwise renders its existing loading/error screen unchanged (Requirement 3.4 — retryable errors keep the current `LoadingScreen` with `onRetry`/`onBack`).

### `Viewer.tsx`

`ViewerProps` drops `demo`:

```typescript
interface ViewerProps {
  sceneId: string
  guardDefaultScene: boolean
  isRootRoute: boolean
  onOpenLibrary?: () => void
  onDefaultSceneUnavailable?: () => void
}
```

`SceneViewProps` drops `demo` and gains nothing new (the collapse state is local to `SceneView`, not a prop). `SceneView` computes its opening view once per mount:

```typescript
const openingView = openingViewFor(scene.id) ?? undefined
const { containerRef, /* … */ resetViewRef } = useViewerEngine({ sceneUrl: plyUrl, rotationX, openingView, /* … */ })
```

`resetDemo` is deleted; the TopNav call becomes `onReset={() => resetViewRef.current?.()}` only (no demo branch). `DebugDrawer` is rendered unconditionally (Requirement 4.10):

```tsx
<DebugDrawer anchors={anchors} open={debugOpen} /* … */ />
```

### `hooks/useViewerEngine.ts`

Adds one optional option and uses it at both call sites that currently hardcode `START_POSITION`/`START_TARGET`:

```typescript
interface UseViewerEngineOptions {
  sceneUrl: string
  rotationX: number
  /** Requirement 5.7: when present, both the initial pose and Reset_View use it verbatim (no
   *  rotationX, no sceneTransform — it is already expressed in viewer space). Omitted for every
   *  scene but the Default_Scene, which keeps today's Automatic_Framing. */
  openingView?: Anchor
  // … unchanged fields
}
```

```typescript
const startPosition = openingView ? new THREE.Vector3(...openingView.position) : START_POSITION
const startTarget = openingView ? new THREE.Vector3(...openingView.target) : START_TARGET

// at mount:
camera.position.copy(startPosition)
lookRef.current = lookAnglesFrom(startPosition, startTarget)

// inside resetView():
const resetView = () => {
  cancelFlyTo()
  camera.position.copy(startPosition)
  lookRef.current = lookAnglesFrom(startPosition, startTarget)
  callbacksRef.current.onStatus('Ready')
}
```

Because `startPosition`/`startTarget` are computed once from the `openingView` prop (itself computed once per mount in `SceneView` from the immutable `sceneId`), the mount-time pose and `resetView()` always agree — this is what makes Requirement 5.7's "defined once, read by both" hold structurally rather than by convention. `lookAnglesFrom` (Requirement 5.8) is unchanged; it already derives yaw/pitch from `target - position`.

There is exactly one reset-camera entry point in the codebase (`resetViewRef`), wired to the TopNav "Reset view" button. Requirements 5.3 and 5.4 ("Reset_View" and "the return-to-overview action") both resolve to this one function; no second control exists to implement separately.

### `TopNav.tsx`

Drops `onResetDemo` entirely (prop and button):

```typescript
interface TopNavProps {
  sceneName: string
  backendConnected: boolean | null
  splatReady: boolean
  onReset: () => void
  onOpenLibrary?: () => void
}
```

### `PhantomChat.tsx`

Drops the `demo` prop; the suggestions group is always labelled "Example questions":

```tsx
<div className="chat-suggestions" role="group" aria-label="Example questions">
```

The comment above `PRESETS` is reworded to drop "guided demo" language (Requirement 4.14).

### `SceneLibrary.tsx`

Drops the demo hero section, the demo badge, and the `{ demo?: boolean }` option on `onOpen`; gains the fallback banner:

```typescript
interface SceneLibraryProps {
  lastSceneId: string | null
  onOpen: (sceneId: string) => void
  defaultUnavailable?: boolean
}
```

```tsx
{defaultUnavailable && (
  <p className="library__notice" role="alert">
    The default scene could not be opened. Choose a scene below.
  </p>
)}
```

`demoScene`/`isDemo`/`SceneCard`'s `isDemo` prop and the `.demo-hero`/`.scene-card__badge--demo` JSX are all removed. `SceneList.demo_scene_id` is no longer read here (Requirement 4.11); the field stays in `api/scenesApi.ts`'s `SceneList` type untouched.

### `styles/library.css`

Deletes the `.demo-hero`, `.demo-hero h2`, `.demo-hero p`, `.demo-hero__start` and `.scene-card__badge--demo` rules (Requirement 4.7) and adds `.library__notice` (small, `--warn`-coloured banner, consistent with the existing `.warning`/`.toast.error` treatment elsewhere).

### `components/SceneExplorer.tsx` — collapse

The toggle and the rail are added to the existing component rather than built as a separate wrapper, because `SceneExplorer` already owns its own `<aside>` element and header; lifting collapse into a new wrapper would duplicate that header. New props:

```typescript
interface SceneExplorerProps {
  // … existing props unchanged
  collapsed: boolean
  onToggleCollapsed: () => void
}
```

```tsx
const contentId = 'scene-explorer-content'

return (
  <aside className={`ground-truth-panel glass${collapsed ? ' ground-truth-panel--collapsed' : ''}`}>
    <div className="panel-title">
      {!collapsed && <h2>Scene Explorer <span className="count">{props.annotations.length}</span></h2>}
      <button
        type="button"
        className="explorer-toggle icon-btn"
        aria-expanded={!collapsed}
        aria-controls={contentId}
        aria-label={collapsed ? 'Expand Scene Explorer' : 'Collapse Scene Explorer'}
        onClick={props.onToggleCollapsed}
      >
        {collapsed ? '»' : '«'}
      </button>
    </div>
    <div id={contentId} hidden={collapsed}>
      {/* … existing filters, category summary, list, details — unchanged */}
    </div>
  </aside>
)
```

One `<button>` element is reused across both states (only its `aria-*` attributes, label glyph, and `onClick` target change), so focus never has to be restored across a conditional unmount/remount (Requirement 8.6). The `hidden` attribute (not just a CSS class) is what removes the content from the tab order and the accessibility tree (Requirement 8.7) — this is a native HTML behaviour, not something `components.css` needs to implement. The loading/error/empty early-return branches gain the same toggle in their header so the control is always present (Requirement 6.1).

The early-return branches (`error`, `loading`, empty-list) each render their own `<div className="panel-title">`; each one also needs the toggle+`hidden` wrapper treatment for consistency, so collapsing while a scene's annotations are still loading does not lose the control.

### `Viewer.tsx` — collapse state

`SceneView` owns the flag, initialized synchronously from storage (Requirement 7.2 — no flash of the wrong layout):

```typescript
const [explorerCollapsed, setExplorerCollapsed] = useState(readExplorerCollapsed)

useEffect(() => {
  writeExplorerCollapsed(explorerCollapsed)
}, [explorerCollapsed])
```

```tsx
<div className={`sidebar sidebar--left${explorerCollapsed ? ' sidebar--left-collapsed' : ''}`}>
  <SceneExplorer
    /* … */
    collapsed={explorerCollapsed}
    onToggleCollapsed={() => setExplorerCollapsed((value) => !value)}
  />
</div>
```

No new resize code is needed for Requirement 6.6: `useViewerEngine` already observes `containerRef.current` with a `ResizeObserver` and calls `resize()` (which updates `camera.aspect` and `renderer.setSize`) whenever the container's box changes. Because `.stage` only widens as a side effect of the CSS grid column for `.sidebar--left` shrinking, that `ResizeObserver` fires on its own the moment the collapse class changes layout — no new wiring is added in `Viewer.tsx` for this.

Because `explorerCollapsed` lives inside `SceneView`, which fully remounts whenever `sceneId` changes (the `key={sceneId}` chain from `App.tsx` through `Viewer`'s `generation`-keyed `SceneView`), Requirement 7.6 ("one state applies to every scene") is satisfied without lifting this state above the per-scene boundary: every fresh mount's `useState(readExplorerCollapsed)` initializer reads back whatever was last written, so switching scenes always lands on the same collapsed/expanded value. Requirement 6.8/6.9 (selection, highlights, conversation unaffected) hold for the same structural reason — collapsing only toggles a CSS class and the `hidden` attribute on the explorer's own content; it does not touch `selectedGroundTruthId`, `highlightedIds`, `highlightGroups`, or the chat's `chatEpoch`.

### `explorerCollapse.ts` (new)

A tiny, dependency-free module so the read/write rules (Requirement 7.3, 7.4, 7.5) are unit-testable without mounting React:

```typescript
const KEY = 'phantomsplat.explorerCollapsed'

export function readExplorerCollapsed(storage: Pick<Storage, 'getItem'> = window.localStorage): boolean {
  try {
    return storage.getItem(KEY) === 'true'
  } catch {
    return false
  }
}

export function writeExplorerCollapsed(
  value: boolean,
  storage: Pick<Storage, 'setItem'> = window.localStorage,
): void {
  try {
    storage.setItem(KEY, String(value))
  } catch {
    // Private mode or a full quota: the in-memory React state still works for this session.
  }
}
```

Only the exact string `"true"` is treated as collapsed; anything else (missing key, `"false"`, `"1"`, garbage, or a thrown `getItem`) resolves to `false` (expanded), satisfying Requirements 7.3 and 7.4 with one rule instead of two special cases.

### `styles/layout.css` — rail and animation

```css
.sidebar--left {
  transition: width 200ms ease;
}

.sidebar--left-collapsed {
  width: 48px;
  overflow: hidden;
}

.explorer-toggle {
  min-width: 32px;
  min-height: 32px;
}

@media (prefers-reduced-motion: reduce) {
  .sidebar--left { transition: none; }
}
```

The grid column itself (`--sidebar-left` in `.app-shell`) is driven by the same collapsed class rather than a second CSS variable, so there is one rule, not two numbers to keep in sync: `.app-shell:has(.sidebar--left-collapsed) { grid-template-columns: 48px minmax(0, 1fr) var(--sidebar-right); }`, scoped next to the existing grid rules in `layout.css`. 48px and 200ms satisfy the "at most 48px" / "at most 250ms" bounds in Requirements 6.4 and 8.9. The reduced-motion override follows the exact pattern already used for `.scene-card` in `library.css` and `.load-step__spinner` in `overlays.css` — no new convention introduced.

## Data Models

No backend Pydantic model changes. The only frontend type changes:

```typescript
// useSceneRoute.ts
export interface Route {
  sceneId: string | null
  isRootRoute: boolean
}

// SceneLibrary.tsx
interface SceneLibraryProps {
  lastSceneId: string | null
  onOpen: (sceneId: string) => void   // demo option removed
  defaultUnavailable?: boolean        // new
}

// TopNav.tsx
interface TopNavProps {
  sceneName: string
  backendConnected: boolean | null
  splatReady: boolean
  onReset: () => void
  onOpenLibrary?: () => void          // onResetDemo removed
}

// PhantomChat.tsx — `demo` prop removed, no replacement
```

`api/scenesApi.ts`'s `SceneList.demo_scene_id: string | null` is unchanged (Requirement 4.11).

## Error Handling

| Failure | Handling |
|---|---|
| Hash is malformed, unknown, or an invalid scene id | `parseHash` falls back to `DEFAULT_SCENE_ID`; no error is shown, the app simply opens the default scene (Requirements 1.5, 1.6). |
| Scene `0001_839920` missing from the Scene_List, or `ready: false`, discovered via the Root_Route pre-check | `useDefaultSceneGuard` calls `onDefaultSceneUnavailable`, which replaces the hash with `#/scenes` and sets the library banner flag, which is cleared once any scene is opened (Requirements 3.1, 3.2, 3.5, 3.6, 3.8). |
| Scene_List request itself fails during the pre-check | Swallowed; the asset-fetch watch is the fallback of record (Requirement 3.7). |
| Asset fetch for the default scene fails with a non-retryable error (`canRetry: false`) | Same `onDefaultSceneUnavailable` path as above, regardless of whether the route was the Root_Route or an explicit `#/scene/0001_839920` link (Requirement 3.3). |
| Asset fetch for the default scene fails with a retryable error | Unchanged existing `LoadingScreen` with `onRetry`/`onBack` (Requirement 3.4) — no new behaviour, explicitly preserved. |
| `localStorage.getItem`/`setItem` throws (collapse state) | `explorerCollapse.ts` catches and returns/continues with the in-memory default; nothing is surfaced to the user (Requirement 7.5). |
| `localStorage` throws (last-opened scene, camera distance) | Already handled by existing try/catch blocks in `useSceneRoute.ts` and `Viewer.tsx`; unchanged. |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Scene and library hash round trip

For any scene id that matches `SCENE_ID_PATTERN`, `parseHash(sceneHash(id))` returns `{ sceneId: id, isRootRoute: false }`, and `parseHash(libraryHash())` returns `{ sceneId: null, isRootRoute: false }`.

**Validates: Requirements 1.3, 1.4, 1.8**

### Property 2: Fallback totality

For any hash string that, once its query string is stripped, is neither exactly `libraryHash()` nor a string of the form `#/scene/<id>` where `<id>` percent-decodes and matches `SCENE_ID_PATTERN`, `parseHash` returns `{ sceneId: DEFAULT_SCENE_ID, isRootRoute: (path is '', '#', or '#/') }`.

**Validates: Requirements 1.1, 1.5, 1.6**

### Property 3: Query strings never change the resolved route

For any valid scene id and any query string (including no query string, `?demo=1`, `?demo=0`, or arbitrary other content), `parseHash` of that scene's hash with the query string appended returns the same route as `parseHash` of the bare scene hash.

**Validates: Requirements 4.6, 4.12**

### Property 4: Default-scene availability predicate

For any `Scene_List` and any scene id, the default-scene availability check returns `true` exactly when the list contains an entry whose `id` equals that scene id and whose `ready` field is `true`, and `false` for every other list shape (missing entry, entry present with `ready: false`, or an empty list).

**Validates: Requirements 3.1, 3.2**

### Property 5: Opening-view selection is total and exclusive

For any scene id, `openingViewFor(id)` returns `DEFAULT_SCENE_VIEW` if and only if `id === DEFAULT_SCENE_ID`, and returns `null` for every other id.

**Validates: Requirements 5.1, 5.5, 5.6, 5.7**

### Property 6: Look angles face the target

For any two distinct, non-degenerate 3D points `from` and `to`, reconstructing a forward direction vector from the yaw and pitch returned by `lookAnglesFrom(from, to)` yields a unit vector parallel to the normalised vector `to - from`, within floating-point tolerance.

**Validates: Requirements 5.8**

### Property 7: Collapse-state persistence is total and defaults safely

For any value previously written with `writeExplorerCollapsed`, `readExplorerCollapsed` using the same storage returns that value. For any raw stored string that is not exactly `"true"` (including absence of a stored value, and a storage whose `getItem` throws), `readExplorerCollapsed` returns `false`. For any storage whose `setItem` throws, `writeExplorerCollapsed` does not throw.

**Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5**

### Property 8: Toggle ARIA state correspondence

For either value of `collapsed`, the Explorer_Toggle's `aria-expanded` equals `!collapsed` and its `aria-label` equals `"Expand Scene Explorer"` when `collapsed` is `true` and `"Collapse Scene Explorer"` when `collapsed` is `false`.

**Validates: Requirements 8.2, 8.3**

## Testing Strategy

**Unit / property tests (Vitest + fast-check, already a dev dependency):**

- `defaultScene.test.ts` (new): Property 5 (`openingViewFor`), with `fc.string()` filtered to exclude `DEFAULT_SCENE_ID` for the "else" branch and an explicit case for `DEFAULT_SCENE_ID` itself.
- `useSceneRoute.test.ts` (rewritten, Requirement 9.1): Property 1 (round trip, using `fc` to generate ids matching `SCENE_ID_PATTERN`), Property 2 (fallback totality, using `fc.string()` filtered to exclude well-formed library/scene hashes, plus the explicit Root_Route cases `''`, `'#'`, `'#/'` and the invalid-id cases already in the current suite: `..`, `a%2Fb`, `a b`, a 65-character id, and malformed percent-encoding), and Property 3 (query-string irrelevance, Requirement 9.2). No expectation anywhere references a `demo` field. An explicit example test covers `openLibrary()` setting `window.location.hash` to `'#/scenes'` (Requirement 9.3) and a second covers `hashchange` re-resolving the route (Requirement 1.7).
- `explorerCollapse.test.ts` (new, Requirement 9.4): Property 7, plus the explicit edge cases the requirement names — an empty store, a stored `"true"`, a stored `"false"`, an unrecognised value (e.g. `"1"`, `"yes"`, `""`), and a storage double whose `getItem`/`setItem` throw.
- `useViewerEngine.lookAngles.test.ts` (new, or added to an existing engine test file): Property 6, generating two distinct `THREE.Vector3` points with `fc.float()` triples (excluding the degenerate `from === to` case) and checking the reconstructed forward vector against the normalised `to - from` within a small epsilon.
- `SceneExplorer.test.tsx` (new, Requirement 9.5): Property 8 (both `collapsed` values), plus example tests for the native-button activation (8.1, 8.5), `aria-controls` referencing the content id (8.4), focus staying on the same element across a toggle click (8.6), and the `hidden` attribute being present on the content wrapper exactly when collapsed (8.7).
- `useDefaultSceneGuard.test.ts` (new): Property 4 (availability predicate, generating arbitrary `SceneInfo[]` lists with `fc.array`), plus the edge cases from the prework that are not profitable as 100-iteration properties: a non-retryable asset error triggers `onUnavailable` (3.3), a retryable asset error does not (3.4), and a rejected Scene_List fetch does not call `onUnavailable` itself (3.7).

**Example / integration tests:**

- `App.test.tsx` (new or extended): root hash renders `Viewer` for `0001_839920` and not `SceneLibrary` (1.2); a hash change from a scene route to `#/scenes` unmounts the Viewer and renders the library (2.6); the default-unavailable path sets the library's banner and uses `history.replaceState` rather than a hash push, verified by asserting no new history entry was added (3.5, 3.6); after the fallback, opening scene `0001_839920` from the library (route resolves to a scene) and returning to `#/scenes` renders the library with `defaultUnavailable` false, so the banner does not reappear (3.8). These App tests are required, not optional.
- `TopNav.test.tsx`, `SceneLibrary.test.tsx`, `PhantomChat.test.tsx` (existing files, updated): assert the removed elements are genuinely absent — no `onResetDemo`/"Reset demo" button, no `.demo-hero`, no `.scene-card__badge--demo`, no `demo` prop accepted, `aria-label` on the chat suggestions group is always `"Example questions"` (Requirement 4.1–4.10, 4.8, 4.13).
- `Viewer.test.tsx` (existing or new): `DebugDrawer` renders regardless of how the scene was opened (4.10); toggling collapse resizes the renderer (asserting `renderer.setSize`/`camera.updateProjectionMatrix` is called again, or that the `ResizeObserver` callback fires) (6.6); selection, highlights and the chat's `chatEpoch` are unchanged across a collapse toggle (6.8, 6.9); the "Last opened" badge appears on the right card (2.5); opening a card sets a hash with no query string (2.4).
- A source-text check (either a small Vitest test using `readFileSync` over `frontend/src` and `frontend/docs`, or a manual review before merge) confirms no remaining `demo`-mode wording outside the two excluded cases named in Requirement 4.14 (the `demo_scene_id` field and the test title in `engine/gaussianSupport.scene.test.ts`). The scan skips test files (`*.test.ts` and `*.test.tsx`), because tests legitimately contain `?demo=1`, "Reset demo" and `.demo-hero` to assert legacy-link handling and removal. It still scans non-test source, `frontend/docs` and `library.css`.
- Requirement 9 tests (those for Properties 1, 2, 3, 5, 7 and 8, the `openLibrary` example, and the App fallback-flag tests) are required tasks, not optional ones.

**Quality gates (Requirements 9.7–9.10), run from `frontend/`:**

```
tsc -b                 # zero type errors
vitest --run           # zero failing tests
npm run build          # tsc -b && vite build, completes without errors
```

No change to `backend/`, so no backend test run is required for this feature; the Gaussian Splatting renderer integration (`SparkRenderer`/`SplatMesh`) and every `/api/*` contract are left exactly as they are today.
