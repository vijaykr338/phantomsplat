# Design Document

## Overview

This feature replaces two problem areas in the existing frontend-only annotation drawing path, with no backend change and no change to geometry, selection, highlighting, camera interaction or the Spark renderer:

1. **Relationship_Label layout.** Today `rebuildLaserLines` (`frontend/src/viewer/laserLines.ts`) draws a `THREE.Sprite` badge at the raw 3D `Connector_Midpoint` for at most 8 (or, for metre-distance edges, 10) `LaserSegment`s, via `makeLabelSprite` in `frontend/src/ground-truth/GroundTruthOverlay.ts`. Because the sprite is a fixed *world*-space size, it grows huge up close and several badges at the same midpoint stack exactly on top of each other. This feature moves Relationship_Labels out of the 3D scene entirely into a screen-space HTML/SVG overlay, adds a pure collision-avoidance layout engine, gives every edge its own label (no 8/10 limit), and makes the label text name its target.
2. **Bounding_Box_Wireframe styling.** Today `rebuildGroundTruthOverlay` merges every wireframe into one of two `THREE.LineSegments` batches ("strong" vs "dim") using `THREE.LineBasicMaterial`, whose `linewidth` is ignored by WebGL — every box already renders at the same one-pixel weight regardless of role. This feature assigns each box exactly one of five roles from state the code already has, and renders role-appropriate pixel-accurate line weight (via `Line2`/`LineMaterial`, the same technique `laserLines.ts` already uses for Connectors) and opacity, which doubles as the depth/translucency cue.

Both changes are additive and isolated: `queryViz.ts` gains pure text/data helpers, a new pure module computes label positions, a new small overlay controller owns the HTML/SVG DOM, `GroundTruthOverlay.ts` gains a pure role-mapping function and switches its wireframe batching from `LineBasicMaterial` to `LineSegments2`/`LineMaterial`, and `useViewerEngine.ts` gains one optional callback invoked once per actually-rendered frame. No Pydantic model, `viewer_payload.py`, `TypeScript` API interface, or geometry/selection/camera/renderer code changes.

## Architecture

```mermaid
graph TD
    subgraph Backend [unchanged]
        VP[viewer_payload.py] -->|SpatialEdge, HighlightGroup| API[ragApi.ts types]
    end

    subgraph Pure modules
        QV["queryViz.ts\nlaserSegments, catalogueLabelsById,\nreferenceIdsFrom, relationshipLabelText"]
        LL["viewer/labelLayout.ts (new)\nlayoutLabels, labelsFit, label size constants"]
        BR["ground-truth/boxRoles.ts (new)\nderiveBoxRole, boxRoleStyle, isGroupBox"]
    end

    subgraph Scene (Three.js, unchanged draw path)
        LLN["laserLines.ts\nrebuildLaserLines: Connector halo+core only"]
        GTO["GroundTruthOverlay.ts\nrebuildGroundTruthOverlay: hitboxes (unchanged) +\nper-role LineSegments2 wireframes"]
    end

    subgraph New overlay
        AO["viewer/annotationOverlay.ts (new)\ncreateAnnotationOverlay(container)\n.update({camera, segments, labelsById, width, height})"]
        DOM["pooled HTML label elements + one <svg> for leader lines\nin Viewer.tsx's .stage, pointer-events: none"]
    end

    API --> QV
    QV -->|LaserSegment[]| LLN
    QV -->|LaserSegment[] + catalogueLabelsById| AO
    AO -->|anchors + sizes| LL
    LL -->|LayoutResult[]| AO
    AO --> DOM

    UVE["useViewerEngine.ts render loop\n(renders about every 100 ms when idle)"] -->|onAnnotationFrame(camera,w,h)\nafter every rendered frame| AO

    Viewer["Viewer.tsx\nowns selectedId/highlightedIds/\nhighlightGroups/groundTruth state"] --> GTO
    Viewer --> BR
    BR -->|BoxRole per annotation| GTO
```

The render-loop wiring mirrors the existing `createPerfReadout` pattern in `useViewerEngine.ts`: a callback that writes to the DOM directly, outside React state, so it never triggers a React re-render on every frame. Because the idle loop still renders about every 100 ms, the callback also fires while idle; the overlay stays cheap then because `update()` returns immediately when its inputs are unchanged (see `annotationOverlay.ts`).

## Components and Interfaces

### `viewer/labelLayout.ts` (new, pure)

No Three.js, DOM, or camera dependency, per Requirement 11.4. Pure geometry-free screen-space packing. The module also exports the sizing constants, so the layout, the overlay DOM and the tests share one source of truth.

```typescript
/** The single tuning constant for Relationship_Label height, in CSS px. Retune labels here only. */
export const RELATIONSHIP_LABEL_HEIGHT_PX = 16
/** Allowed range for the label height; the overlay clamps the constant into it (Requirement 6.2). */
export const RELATIONSHIP_LABEL_HEIGHT_MIN_PX = 14
export const RELATIONSHIP_LABEL_HEIGHT_MAX_PX = 20
/** Label text size in CSS px, kept at 11-12 so the compact label stays readable. */
export const RELATIONSHIP_LABEL_FONT_PX = 11
export const LABEL_GAP_PX = 4
export const LABEL_HYSTERESIS_PX = 8
/** Number of slot rings searched around an anchor. */
export const LABEL_RING_COUNT = 6
/** `slotIndex` of a label placed by the shelf fallback (not relative to its anchor). */
export const SHELF_SLOT = -1

/** `RELATIONSHIP_LABEL_HEIGHT_PX` clamped to [MIN, MAX]; the one height every consumer uses. */
export function relationshipLabelHeight(): number

export interface LayoutAnchor {
  /** Unique layout key (see `uniqueLayoutKeys`); used for ordering and hysteresis. */
  key: string
  anchorX: number
  anchorY: number
  width: number
  height: number
}

export interface LayoutOptions {
  viewportWidth: number
  viewportHeight: number
  /** Minimum gap (CSS px) kept between label rectangles. Default `LABEL_GAP_PX` (4). */
  gapPx?: number
  /** Previous frame's result, keyed by layout key, for Requirement 7's hysteresis. */
  previous?: ReadonlyMap<string, PlacedLabel>
}

export interface PlacedLabel {
  key: string
  /** Centre of the placed rect, CSS px, after clamping into the viewport. */
  x: number
  y: number
  /** The unclamped projected anchor, carried through unchanged for the leader line. */
  anchorX: number
  anchorY: number
  width: number
  height: number
  /** True when the final (clamped) rect centre differs from the anchor by more than 0.5 px. */
  displaced: boolean
  /** Index into the slot list; 0 is "centred on the anchor", `SHELF_SLOT` is the shelf fallback. */
  slotIndex: number
}

/**
 * One rect per anchor, never dropping a label. Deterministic: anchors are sorted by `key` first, so input
 * order never changes the result (Requirement 1.6). Keys must be unique; the overlay guarantees that.
 */
export function layoutLabels(anchors: LayoutAnchor[], options: LayoutOptions): PlacedLabel[]

/**
 * The Labels_Fit test: deterministic shelf packing in key order. Rows have pitch `maxHeight + gap`; labels
 * are placed left to right with `gap` between neighbours; returns true when every label lands inside the
 * viewport. Conservative: false does not mean the labels cannot physically fit.
 */
export function labelsFit(anchors: LayoutAnchor[], options: LayoutOptions): boolean
```

**Slot geometry.** A label's candidate slots depend on its own size `(w, h)` and the gap `g`, so spacing always scales with the label, whatever its width (about 60 to 240 px with the compact 16 px height). Slot 0 is centred on the anchor. Rings `k = 1 .. LABEL_RING_COUNT` follow, each with 8 directions in the fixed order N, S, E, W, NE, SE, SW, NW. With unit vector `(ux, uy)` (`uy = -1` is up on screen), the centre offset of a slot is `(ux * k * (w + g), uy * k * (h + g))`, and `slotIndex = 1 + 8 * (k - 1) + directionIndex`. This gives `1 + 8 * 6 = 49` slots, and it has these properties:

- Vertical stacking: slot N1 or S1 sits exactly `h + g` from slot 0, so two same-width labels at one anchor are separated by exactly the 4 px gap, and further labels stack at `k * (h + g)`.
- Side offsets: slot E1 or W1 sits `w + g` from slot 0, so a label beside a centred label of the same width clears it by exactly the gap. Wider or narrower neighbours are handled by the first-fit search moving to the next slot or ring.
- Rings grow with the label, so a 200 px wide label is never tried only 24 px from its anchor.

Each candidate rectangle is clamped (translated, not shrunk) into `[0, viewportWidth] x [0, viewportHeight]` before it is tested, so the clamp can never silently create an overlap afterwards.

**Algorithm.**

1. Sort `anchors` by `key` (stable string compare). This is the only use of order in the module.
2. For each label in key order, build its candidate list. If `previous` has an entry for the key with `slotIndex >= 0`, that slot is tried first and the remaining slots follow in index order (previous-slot preference). Otherwise slots 0..48 are tried in index order.
3. A candidate is *free* when, after clamping, its rectangle is separated from every rectangle already accepted in this pass by at least `g` along the x axis or the y axis. The first free candidate is accepted. If the label has no free candidate, it is an *overflow* label: the candidate with the smallest penalty is accepted (ties go to the earlier candidate), where the penalty is the intersection area between the candidate and every accepted rectangle inflated by `g`. Using the inflated rectangles means the overflow branch still prefers positions that keep the gap where physically possible.
4. **Shelf fallback.** If at least one label overflowed and `labelsFit` is true, the ring result is discarded and every label is placed by the shelf packing (`slotIndex = SHELF_SLOT`). Shelf positions do not depend on anchors, so the result is stable under camera movement, no two rectangles overlap and every gap is at least `g`. This is what guarantees Property 1 and Property 2 when the labels fit.
5. **Overflow safeguard.** If at least one label overflowed and `labelsFit` is false, the result is compared with the baseline of every label centred on its (clamped) anchor. If the total plain pairwise overlap area of the result is larger than the baseline's, the baseline is returned instead (Property 4).
6. `displaced` is computed last, from the final clamped rectangle centre, so a label that was only moved by clamping still gets a leader line. `anchorX` and `anchorY` are the unclamped inputs.

**Hysteresis and fast motion (Requirements 7.1 to 7.3 and 7.8).** Step 2 applies to every label individually, using that label's own anchor displacement, so one label that moved a long way never changes how its neighbours are treated. When a label's anchor moved by less than `LABEL_HYSTERESIS_PX` (8 px), Property 13 guarantees that it keeps its slot and moves by exactly the anchor displacement whenever the slot is still free. When it moved by 8 px or more (fast camera motion), the engine searches again in the same deterministic order, but because the previous slot is still tried first, a label only jumps when its previous slot has become blocked. The 8 px threshold therefore marks the boundary of the guaranteed contract, not a second code path. A pass that falls back to the shelf layout, or leaves it for the ring search, can change slots for many labels at once. That happens only in crowded scenes that overflow the ring search, and the shelf result itself does not move with the camera.

The width and height of each `LayoutAnchor` are supplied by the caller (width measured off-screen with `CanvasRenderingContext2D.measureText`, height `relationshipLabelHeight()`), so the engine never touches a canvas or the DOM.

**Cost.** At most 49 candidates, each tested against at most 39 accepted rectangles, per label: under about 80,000 rectangle comparisons for 40 labels in the worst overflow case, and typically a few hundred because the first free slot is accepted.

### `viewer/annotationOverlay.ts` (new)

Owns the screen-space annotation DOM and bridges the pure layout engine to real elements. This is the "Annotation_Layer" code for Relationship_Labels; it has camera and Three.js dependencies (projection), unlike `labelLayout.ts`.

Labels are absolutely positioned **HTML elements** positioned with the CSS `transform` property, and the Leader_Lines are `<line>` elements in **one `<svg>`**. No CSS transition is used anywhere: SVG `transform` attributes are never transitioned, and HTML `transform` is never transitioned either, because a CSS transition would lag every camera-driven position change (Requirement 7.7). Slot-change easing is driven from JavaScript instead.

```typescript
export interface AnnotationOverlayOptions {
  now?: () => number                       // default performance.now
  prefersReducedMotion?: () => boolean     // default matchMedia('(prefers-reduced-motion: reduce)').matches, false if unavailable
  requestFrame?: (callback: () => void) => number   // default requestAnimationFrame
  cancelFrame?: (handle: number) => void            // default cancelAnimationFrame
}

export interface AnnotationOverlayHandle {
  /** Called from the render loop after each rendered frame, and once when the segment list changes. */
  update(params: {
    camera: THREE.Camera
    segments: readonly LaserSegment[]
    labelsById: ReadonlyMap<string, string>
    width: number
    height: number
  }): void
  dispose(): void
}

export function createAnnotationOverlay(container: HTMLElement, options?: AnnotationOverlayOptions): AnnotationOverlayHandle
```

DOM structure inside the container (`.annotation-overlay`, `pointer-events: none`):

```html
<svg class="annotation-leaders">  <!-- first child: below the labels -->
  <line data-key="..." />          <!-- pooled, one per displaced label -->
</svg>
<div class="relationship-label" data-key="..." style="transform: translate(Xpx, Ypx)">predicate → table #65 · 0.42 m</div>
```

`update()`:

1. **Unchanged-inputs check.** The overlay stores a copy of the camera's `matrixWorldInverse` and `projectionMatrix` elements, plus the previous `segments` reference, `labelsById` reference, `width` and `height`. If every one is identical to the last processed call, `update()` returns immediately: no projection, no layout, no DOM write (Requirement 10.2). This is the check that keeps the idle pass cheap, because the render loop still calls it about every 100 ms while the camera is still. `Viewer.tsx` passes memoised `segments` and `labelsById`, so the reference comparison is meaningful.
2. **Layout keys.** `uniqueLayoutKeys(segments)` gives each segment a unique key (first occurrence unchanged, duplicates suffixed `#2`, `#3`, ... in segment order). The layout map, the label element pool and the leader element pool are all keyed by this layout key, never by the raw `segment.key`.
3. For each segment, compute the `Connector_Midpoint` from the segment's existing viewer-world endpoints (no new coordinate transform, Requirement 11.3) and its camera-space position `point.clone().applyMatrix4(camera.matrixWorldInverse)`. A perspective camera looks down its own `-Z`, so `viewSpace.z > 0` means behind the camera. That segment's label and leader are removed this frame (Requirement 6.3) and its animation state is dropped.
4. Project the remaining midpoints with `point.clone().project(camera)` and convert to CSS pixels: `x = (ndc.x * 0.5 + 0.5) * width`, `y = (1 - (ndc.y * 0.5 + 0.5)) * height`.
5. Build `relationshipLabelText(edge, labelsById)`, measure its width through a cached off-screen canvas (cache key text plus font; width plus 14 px for padding and border), set the height to `relationshipLabelHeight()`, and assemble the `LayoutAnchor[]`.
6. Call `layoutLabels(anchors, { viewportWidth: width, viewportHeight: height, previous })` and keep the result as the new `previous`.
7. **Slot-change animation.** For each key the overlay keeps `{ slotIndex, shownDx, shownDy, anim? }`, where `(shownDx, shownDy)` is the displayed label-centre offset from the current anchor. When the placed `slotIndex` is the same as before, `shown` is set to the target offset (`placed.x - placed.anchorX`, `placed.y - placed.anchorY`) at once, so the label follows the camera with no easing and no lag. When the `slotIndex` changed for an existing key and motion is allowed, an `anim` starts from the current shown offset to the target over `SLOT_ANIMATION_MS = 160` (at most 200 ms) with ease-out cubic; while it runs, the target tracks the newest layout. A new key, a key returning from behind the camera, and every change under `prefersReducedMotion()` snap to the target. An `anim` is the only thing that eases.
8. **One placement function.** `place(key)` computes the shown centre `(anchorX + shownDx, anchorY + shownDy)`, writes the label element's `transform: translate(left, top)`, and writes the leader `<line>`: `x1,y1` = the anchor, `x2,y2` = the anchor clamped into the shown label rectangle, with the line visible only while the shown centre differs from the anchor by more than 0.5 px. Because the label and its leader are written by the same function from the same shown offset, they can never separate, in a steady state or during an animation (Requirement 2.7). Leader stroke width is a fixed 1.5 CSS px (Requirement 2.3), in the segment colour, and always thinner than the Connector core.
9. While at least one `anim` is active, the overlay runs its own `requestAnimationFrame` loop that advances each `anim` and calls `place(key)` only (no projection or layout). The loop stops when no animation is active, and `dispose()` cancels it. This lets the easing finish smoothly even though the render loop only calls `update()` about every 100 ms while idle.
10. Reconcile elements by layout key: labels for keys no longer present are removed from the DOM and returned to a free pool; new keys take an element from the pool or create one (Requirement 10.3, 10.5, 10.6). Label text is written only when it differs from the element's current text. Each label element gets `style.height` and `style.fontSize` from `relationshipLabelHeight()` and `RELATIONSHIP_LABEL_FONT_PX`, `style.lineHeight` equal to its height, and its border and text colour from the segment colour.
11. `<svg class="annotation-leaders">` precedes the label elements in the DOM, so labels paint above leaders. The container sits above the WebGL canvas (z-index), so labels and leaders are always above Connectors (Requirement 2.6) with no `renderOrder` bookkeeping.

`dispose()` cancels any pending animation frame, removes the overlay's elements, empties the pools and clears the measurement cache and the stored previous state (called from the effect cleanup in `Viewer.tsx`, mirroring `disposeLaserLines`).

The overlay element lives in `Viewer.tsx`, as a sibling of `.stage__canvas` inside `.stage`:

```tsx
<div ref={annotationOverlayRef} className="annotation-overlay" aria-hidden="true" />
```

```css
.annotation-overlay { position: absolute; inset: 0; z-index: 2; pointer-events: none; overflow: hidden; }
.annotation-overlay svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
.relationship-label {
  position: absolute; left: 0; top: 0; box-sizing: border-box;
  padding: 0 6px; border: 1px solid currentColor; border-radius: 8px;
  background: rgba(12, 12, 20, 0.82);
  font-family: Inter, system-ui, sans-serif; font-weight: 600;
  white-space: nowrap; will-change: transform;
  /* height, font-size and line-height are set inline from the constants in labelLayout.ts; no transition. */
}
```

`pointer-events: none` on the overlay root (inherited by children) means the hitbox raycast in `viewerInput.ts` and the existing drag/wheel camera controls on the canvas underneath are entirely unaffected: the overlay is purely visual (Requirement 11.2).

**Reduced motion (Requirements 7.6, 7.7).** Because the easing is JavaScript-driven, reduced motion is handled in JavaScript: `prefersReducedMotion()` is read on each `update()`, and when it is true the overlay never starts an `anim`, cancels any running one, and snaps labels and leaders to their targets. No CSS `prefers-reduced-motion` rule is needed, since the stylesheet declares no transition.

### `viewer/queryViz.ts` (extended)

```typescript
export interface LaserSegment {
  key: string
  from: Vec3
  to: Vec3
  label: string
  predicate: string
  color: string
  // `badge` is removed: every segment now always gets a label (Requirement 3.2).
}

/** Object id -> its catalogue label, for every annotation currently loaded. */
export function catalogueLabelsById(annotations: GroundTruthAnnotation[]): Map<string, string>

/**
 * One layout key per segment, in segment order. The first occurrence of a `source>target:predicate` key is
 * returned unchanged; later duplicates (keep mode concatenates edge lists, so they can occur) get `#2`, `#3`, ...
 * The loop also skips a suffixed key that is already taken, so the result is always unique and deterministic.
 * `LaserSegment.key` itself is not changed (Requirement 4.6).
 */
export function uniqueLayoutKeys(segments: readonly LaserSegment[]): string[]

/** Object ids belonging to the answer's `reference` HighlightGroup, if any. */
export function referenceIdsFrom(groups: HighlightGroup[]): Set<string>

/**
 * `predicate → target label #id [· <metre text>]`. Falls back to `predicate` plus the metre suffix, if any, when
 * the target's catalogue label is unknown, so the predicate is always
 * present (Requirement 4.5) and nothing is fabricated beyond the four allowed inputs (Requirement 4.4).
 */
export function relationshipLabelText(edge: SpatialEdge, labelsById: ReadonlyMap<string, string>): string {
  const isMetreLabel = edge.distance_m !== null && edge.label.endsWith(' m')
  const distanceSuffix = isMetreLabel ? ` · ${edge.label}` : ''
  const target = labelsById.get(edge.target_id)
  if (target === undefined) return `${edge.predicate}${distanceSuffix}`
  return `${edge.predicate} → ${target} #${edge.target_id}${distanceSuffix}`
}
```

`laserSegments` drops the `badge`/`MAX_BADGES`/`BADGE_ALL_UP_TO` machinery entirely — every edge whose endpoints are known now flows straight to the overlay, which labels all of them (Requirements 3.1–3.3). `rebuildLaserLines` in `laserLines.ts` drops its `makeLabelSprite(segment.label, ...)` call and the `badge` check; it now only draws the halo + dashed-core `Connector` (unchanged geometry/material code), because Relationship_Labels live entirely in the new overlay.

### `ground-truth/boxRoles.ts` (new, pure)

```typescript
export type BoxRole = 'selected' | 'reference' | 'related' | 'group' | 'background'

export interface BoxRoleStyle { lineWidth: number; opacity: number }

const STYLES: Record<BoxRole, BoxRoleStyle> = {
  selected:   { lineWidth: 3,    opacity: 1 },
  reference:  { lineWidth: 3,    opacity: 1 },
  related:    { lineWidth: 2,    opacity: 0.6 },
  group:      { lineWidth: 1.5,  opacity: 0.35 },   // == 0.35 x selected's opacity (Requirement 8.4 cap)
  background: { lineWidth: 1,    opacity: 0.3 },
}

/** No WebGL context needed — a plain lookup (Requirement 8.6). */
export function boxRoleStyle(role: BoxRole): BoxRoleStyle {
  return STYLES[role]
}

/**
 * A Group_Box per the glossary: its largest extent is at least 3x the *typical* largest extent of a
 * single object in the scene, which is approximated by the median largest-dimension across every
 * loaded annotation (robust to a handful of other large objects or tiny ones).
 */
export function isGroupBox(annotation: GroundTruthAnnotation, all: readonly GroundTruthAnnotation[]): boolean {
  const extents = all.map((item) => Math.max(...item.dimensions)).sort((a, b) => a - b)
  const typical = extents[Math.floor(extents.length / 2)] ?? 0
  return typical > 0 && Math.max(...annotation.dimensions) >= 3 * typical
}

/**
 * Pure: reads exactly the state `rebuildGroundTruthOverlay` already computes per annotation
 * (isSelected, isHighlighted/groupColor, manualColor) plus the reference-group ids and Group_Box
 * test above. Never changes selection/highlight/group state (Requirement 8.1).
 *
 * Precedence: selected, reference, related, group, background. `isRelated` means coloured, highlighted or a
 * query match, so a matched large box (for example "find tables") is `related`, never faded to `group`.
 * `group` therefore only applies to an unmatched, unselected, non-reference Group_Box (Requirement 8.8).
 */
export function deriveBoxRole(params: {
  isSelected: boolean
  isReference: boolean
  isRelated: boolean
  isGroup: boolean
}): BoxRole {
  if (params.isSelected) return 'selected'
  if (params.isReference) return 'reference'
  if (params.isRelated) return 'related'
  return params.isGroup ? 'group' : 'background'
}
```

### `ground-truth/GroundTruthOverlay.ts` (changed)

`rebuildGroundTruthOverlay` keeps every existing hitbox exactly as-is (Requirement 9.4) and keeps every existing emphasised/dim selection rule for *which* boxes are drawn (Requirement 8.7's "as it does today"). What changes is how the drawn boxes are batched and materialised:

- Instead of two `WireBatch` buffers (`strong`, `dim`) feeding one `THREE.LineBasicMaterial` `LineSegments` each, there are up to five buffers, one per `BoxRole` actually present this rebuild, each feeding one `LineSegmentsGeometry` + `LineSegments2` + `LineMaterial({ vertexColors: true, linewidth, opacity, resolution, depthTest: false })` — the same `three/examples/jsm/lines/LineSegments2.js` class already available in this repo's `three` dependency (used today only for Connectors), now reused for wireframes so `linewidth` is a real, resolution-aware CSS-pixel value instead of the WebGL-ignored `THREE.LineBasicMaterial.linewidth`.
- `lineWidth`/`opacity` per role come from `boxRoleStyle(role)`; the role itself comes from `deriveBoxRole(...)`, fed from the exact same `isSelected`/`groupColor`/`isHighlighted`/`manualColor` locals the function already computes (`isRelated` is true when any of `groupColor`, `isHighlighted` or `manualColor` applies, so every matched or coloured box is at least `related`), plus a new `referenceIds` parameter (from `referenceIdsFrom(highlightGroups)`, threaded in from `Viewer.tsx`) and `isGroupBox(annotation, annotations)`.
- Colours stay per-vertex exactly as today (`SELECTED_COLOR`/group colour/`MATCH_COLOR`/manual colour/`MUTED_COLOR`) — only the weight/opacity axis is now role-driven (Requirement 8.5).
- `depthTest: false` is kept exactly as today (see "Resolved: depth cue" below) — no filled mesh is ever created for a wireframe (Requirement 9.3); the only `Mesh` objects in the group remain the invisible hitboxes.
- A new exported `setGroundTruthResolution(group, width, height)` (mirroring `setLaserResolution`) updates every `LineMaterial.resolution` on resize; `Viewer.tsx` wires this to a dedicated, always-on `ResizeObserver` effect. The observer in the laser-line effect cannot be reused, because that effect returns early when there are no laser edges, which would leave the wireframe `LineMaterial.resolution` stale. Each wireframe object also carries `userData.boxRole`, so tests can read the role without a WebGL context.

`makeLabelSprite` is unchanged and still used for object-name labels (Requirement 5.4) and registered-object markers — untouched by this feature.

### `Viewer.tsx` (changed)

- Computes `catalogueLabelsById(groundTruth)` and `referenceIdsFrom(highlightGroups)` alongside the existing `colorMapFromGroups` call (same `useMemo` pattern).
- Memoises `centersById` (id to annotation centre) and `segments = showLasers ? laserSegments(spatialEdges, centersById, colorById) : EMPTY_SEGMENTS` in `useMemo`, and the existing laser-line effect consumes the same `segments`, so its behaviour is unchanged. The stable `segments` and `labelsById` references are what the overlay's unchanged-inputs check relies on.
- Mounts `createAnnotationOverlay` once per scene mount (effect keyed like the other group refs) into a new `annotationOverlayRef` div placed in `.stage`, and disposes it on cleanup.
- Mirrors `segments` and `labelsById` into a ref (`annotationInputsRef`), exactly like the existing `placementLabelRef`/`groundTruthVisibleRef` pattern, so the render-loop callback (created once at engine-mount time) always reads current values without re-subscribing.
- Passes `onAnnotationFrame: (camera, width, height) => overlayRef.current?.update({ camera, segments, labelsById, width, height })` into `useViewerEngine`, reading `segments` and `labelsById` from `annotationInputsRef`.
- Calls `update()` once more from an effect that runs when `segments` changes, using the last camera, so a new result appears without waiting for the next render-loop call.
- Adds an always-on `ResizeObserver` effect for the container that calls `setGroundTruthResolution(groundTruthGroup, width, height)`, and calls it once after each ground-truth rebuild using the renderer size.
- Passes `referenceIds` into `rebuildGroundTruthOverlay`.

### `hooks/useViewerEngine.ts` (changed)

Adds one optional prop:

```typescript
onAnnotationFrame?: (camera: THREE.PerspectiveCamera, width: number, height: number) => void
```

stored in the existing `callbacksRef` (same lifecycle as `onPlace`/`onStatus`/etc.) and invoked from inside `renderer.setAnimationLoop(...)` **immediately after** `renderer.render(scene, camera)`:

```typescript
renderer.render(scene, camera)
perf?.frame(now, renderer)
callbacksRef.current.onAnnotationFrame?.(camera, container.clientWidth, container.clientHeight)
```

The existing idle throttle `if (idle && now - lastRenderAt < IDLE_FRAME_MS) return` exits before `renderer.render(...)` only on the frames it skips. Once the camera has been still for `IDLE_AFTER_MS` (1000 ms) the loop still renders about every `IDLE_FRAME_MS` (100 ms), so `onAnnotationFrame` is called about 10 times per second while idle. It runs at most once per rendered frame (Requirement 10.1), but it is not silent while idle. Requirement 10.2 is met by the overlay's unchanged-inputs check (camera matrix, projection, `segments` reference, `labelsById` reference and size), which turns each idle call into a cheap comparison with no layout and no DOM writes. No second throttle variable is added.

## Resolved open points

**Per-role box line weight.** `Line2`/`LineSegments2` + `LineMaterial` (resolution-aware pixel width), not opacity-only tiers. Requirement 8.2 explicitly requires a higher *line weight*, not just opacity, between `selected`/`reference` and `related`; `THREE.LineBasicMaterial.linewidth` is a no-op in WebGL (which is exactly why every box renders at the same weight today), so only the `Line2` family gives a real per-role pixel width. This reuses a dependency and a resize-handling pattern (`setLaserResolution`) already proven in `laserLines.ts` — no new library. Draw calls stay bounded: wireframes batch into one `LineSegments2` mesh per role *actually present* in a given rebuild (at most 5, but typically 2–3), which is "the existing merged draw calls [2: strong+dim] plus one per additional role [up to 3 more: reference/related/group split out of the old single 'strong' bucket]" — within Requirement 10.4. Hitbox picking is untouched: hitboxes stay plain invisible `THREE.Mesh` objects, created and raycast exactly as today, with no participation in the new per-role batching.

**Translucency/depth cue.** Per-role opacity (Requirement 8's tiers), not a depth-buffer compare. `useViewerEngine.ts` configures `SparkRenderer`/`SplatMesh` for an interval-based resort (`minSortIntervalMs: 33`) rather than a depth pre-pass, and every existing overlay material already sets `depthTest: false` specifically so wireframes always draw on top regardless of what the splat renderer did with the depth buffer that frame. There is no verified, readable depth texture from the Spark splat pass to test against, so a true per-pixel "behind splat content = more transparent" effect is not implementable without first adding that pipeline — out of scope for a frontend-only annotation-styling feature. Requirement 9.1 explicitly allows "an equivalent per-role translucency", which the `boxRoleStyle` table already provides: `group` opacity (0.35) is capped at ≤ 0.35x `selected` opacity (1.0) (Requirement 9.2/8.4), and no role ever reaches an opaque filled face (Requirement 9.3 — the code never creates a filled `Mesh` for a wireframe, only the already-invisible hitbox).

**Label rendering approach.** Screen-space HTML labels with SVG leader lines, not world-space sprites with distance-compensated scale. A `THREE.Sprite` can be made to appear a constant CSS-pixel size by recomputing `scale` from camera distance every frame, but that reintroduces per-frame per-label Three.js object/matrix churn and a canvas-texture rebuild whenever text changes, which is exactly the cost Requirement 10 is trying to avoid, and the current code's fixed *world* height is what causes today's "huge pill up close" bug. Absolutely positioned HTML elements (a sibling of the canvas, the pattern already used for `.stage-toolbar`/`.debug-drawer`/`.stage__toasts`) get a literal constant CSS-pixel height, need no canvas texture (so no label textures exist to reuse or dispose), and composite above the WebGL canvas without `renderOrder` bookkeeping. Labels are HTML rather than SVG `<g>` groups so that their position can be set with the CSS `transform` property on an element; no CSS transition is applied to any position, because a transition would lag the camera (Requirement 7.7), and the slot-change easing is JavaScript-driven so the leader line is written from the same position as the label. The compact height comes from one constant, `RELATIONSHIP_LABEL_HEIGHT_PX = 16` (clamped to 14 to 20) with 11 px text, replacing the earlier 22 px height that produced oversized labels. `pointer-events: none` on the overlay root means neither labels nor leaders intercept the pointer events that drive camera drag or hitbox picking in `viewerInput.ts`. All leaders live in one `<svg>` with one pooled `<line>` per displaced label.

**Pure layout module.** `viewer/labelLayout.ts`, detailed above: `LayoutAnchor`/`LayoutOptions`/`PlacedLabel` types, key-sorted processing, a 49-slot search whose offsets scale with each label's own width, height and the 4 px gap, first-fit then least-violation selection, a deterministic shelf fallback that makes the no-overlap and gap guarantees hold whenever `labelsFit` is true, an overflow safeguard against the all-centred baseline, previous-slot preference with an 8 px contract threshold, clamping before each candidate is tested, and `displaced` computed from the clamped result. The module has no camera or behind-camera logic (that lives in `annotationOverlay.ts`, which excludes behind-camera anchors before calling the engine) and no animation (easing lives in the overlay).

**Label text composition.** `relationshipLabelText` in `queryViz.ts`, detailed above. Requirement 4.3 (as amended) says the fallback for a missing catalogue label is the predicate plus the metre suffix when present, with no generated target name, and Requirement 4.5 says the predicate stays in every label. Today's `edge.label` is sometimes the predicate (for example `on_surface`) and sometimes a pre-formatted distance string (for example `0.42 m`) that does not contain the predicate, so the fallback branch builds `predicate + (metre suffix, if any)` and never uses `edge.label` verbatim. That keeps the predicate as the leading token and invents no object name.

**Box role mapping.** `deriveBoxRole` in `boxRoles.ts`, a pure function over booleans that `Viewer.tsx`/`GroundTruthOverlay.ts` already compute today (`isSelected`, `isHighlighted`/`groupColor`/`manualColor` combined into `isRelated`) plus one cheap derived set (`referenceIdsFrom(highlightGroups)`, reading the existing `HighlightGroup.group_id === 'reference'` field that the backend already sends) and one pure size heuristic (`isGroupBox`). The precedence is fixed as selected, reference, related, group, background, so a large box that a query matched (for example the tables in "find tables") stays `related` at its normal opacity, and `group` fades only large boxes that nothing selected, referenced, highlighted or coloured. None of this changes *which* objects are selected, highlighted, grouped or coloured; the resulting role only affects `lineWidth`/`opacity` via `boxRoleStyle`.

**Timing budget (Requirement 10.7).** The algorithm is O(anchors x 49 slots x accepted rectangles), under about 80,000 simple rectangle comparisons for 40 labels in the worst overflow case, and usually a few hundred because the first free slot is accepted. Requirement 10.7 states the CI-tolerant bound that the optional smoke test asserts (median of 20 runs under 5 ms) and keeps a median under 2 ms on the development machine as a best-effort target. The loosened bound is a test-robustness decision, not a product behaviour change.

## Data Models

No backend Pydantic model changes; no `SpatialEdge`/`HighlightGroup`/`GroundTruthAnnotation` TypeScript interface changes (Requirement 11.6). New frontend-only types, all listed above: `LayoutAnchor`, `LayoutOptions`, `PlacedLabel` (`labelLayout.ts`); `BoxRole`, `BoxRoleStyle` (`boxRoles.ts`); the `AnnotationOverlayHandle` parameter object (`annotationOverlay.ts`). `LaserSegment` drops its `badge: boolean` field.

## Error Handling

| Failure | Handling |
| --- | --- |
| `CanvasRenderingContext2D` unavailable (no 2D canvas, as already handled by `makeLabelSprite` returning `null`) | The overlay's text-measurement helper falls back to a fixed width estimate (`text.length * averageCharWidth + padding`) so layout still runs; labels are plain HTML elements, which need no canvas at all. |
| `annotationOverlayRef.current` not yet mounted when the first `onAnnotationFrame` fires | `update()` is a no-op guarded by an early return; the next frame retries once the ref is set (same pattern as the existing `groundTruthGroupRef`/`spatialEdgesGroupRef` null checks in `Viewer.tsx`). |
| `referenceIdsFrom`/`catalogueLabelsById` given an empty or stale `groundTruth`/`highlightGroups` | Both are pure `Map`/`Set` builders over whatever is passed; an empty scene yields empty lookups, and `deriveBoxRole`/`relationshipLabelText` already have defined fallback branches (`background` role; predicate-only text) for ids they don't recognise — never a thrown error. |
| A `Laser_Segment`'s `Connector_Midpoint` is behind the camera | Its label/leader are hidden for that frame (Requirement 6.3); the Connector itself (drawn in the 3D scene, `depthTest: false`) is unaffected by this feature and keeps its existing behaviour. |
| `isGroupBox` with fewer than one annotation loaded | `typical` is `0`, the function returns `false` (never a group role when there is no meaningful "typical size" to compare against). |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: No overlap when the labels fit, including identical anchors

For any set of anchors (including two or more at the exact same point, and anchors outside the viewport) and any viewport for which `labelsFit` is true, `layoutLabels` SHALL return one rectangle per anchor such that no two returned rectangles overlap. `labelsFit` is a conservative sufficient condition, so the property makes no claim for sets where it is false.

**Validates: Requirements 1.1, 1.2**

### Property 2: Minimum gap between labels when the labels fit

For any input for which `labelsFit` is true, every pair of returned rectangles SHALL be separated by at least 4 CSS pixels along the x axis or along the y axis, whether or not either label was displaced.

**Validates: Requirements 1.3**

### Property 3: Labels always stay inside the canvas, and `displaced` reflects the clamped result

For any anchor position (including positions outside `[0, viewportWidth] x [0, viewportHeight]`) and any label size no larger than the viewport, `layoutLabels` SHALL return a rectangle fully contained within `[0, viewportWidth] x [0, viewportHeight]`, with the returned `anchorX`/`anchorY` equal to the unclamped input anchor. `displaced` SHALL be true if and only if the final clamped rectangle centre differs from the anchor by more than 0.5 px, so a label moved only by clamping is displaced.

**Validates: Requirements 1.4, 6.4**

### Property 4: Overflow preserves every label and does not increase overlap

For any set of anchors where some pair of returned rectangles is closer than the 4 px gap (an overflow result), `layoutLabels` SHALL still return exactly one rectangle per input anchor, and the total pairwise overlap area of the returned rectangles SHALL be no greater than the total overlap area of centring every rectangle (clamped) on its own anchor.

**Validates: Requirements 1.5**

### Property 5: Deterministic layout independent of input order

For any set of anchors and any permutation of that same set, `layoutLabels` SHALL return the same rectangle (position and size) for each segment key, regardless of the order the anchors were supplied in.

**Validates: Requirements 1.6**

### Property 6: Leader lines exist exactly when a label is displaced, and end at the anchor

For any layout result, a Leader_Line SHALL be drawn for a Relationship_Label if and only if its placed rectangle's centre differs from its Anchor by more than 0.5 px, and whenever drawn, the Leader_Line SHALL end exactly at that Anchor's projected screen coordinates, with its other end on the label rectangle (the anchor clamped into the rectangle).

**Validates: Requirements 2.1, 2.4, 2.5**

### Property 7: Leader and label colour match the Laser_Segment colour

For any Laser_Segment, the border colour of its Relationship_Label and the colour of its Leader_Line (when drawn) SHALL both equal that Laser_Segment's colour.

**Validates: Requirements 2.2, 5.1**

### Property 8: Every Laser_Segment keeps its own distinct Relationship_Label

For any list of Laser_Segments of any length, including two or more segments that share a predicate, `relationshipLabelText` applied per segment combined with the overlay's one-label-per-segment rule SHALL produce exactly one Relationship_Label per Laser_Segment, with distinct segments (different source, target or predicate) producing distinct label keys, and segments with different target ids producing different label text.

**Validates: Requirements 3.1, 3.2, 3.3**

### Property 9: Relationship_Label text names the target and keeps the predicate and distance

For any Spatial_Edge whose target id has a known Catalogue_Label, `relationshipLabelText` SHALL return text containing the predicate, a `→` separator, the Catalogue_Label, `#` followed by the target id, and, when `distance_m` is not null and the edge's existing label text ends in `" m"`, that existing metre text as well.

**Validates: Requirements 4.1, 4.2, 4.5**

### Property 10: Relationship_Label fallback keeps the predicate without a generated target name

For any Spatial_Edge whose target id has no known Catalogue_Label, `relationshipLabelText` SHALL return text that starts with the predicate, contains no `→` separator and no generated `#<id>` target reference, and still includes the existing metre text when `distance_m` is not null and the edge's existing label text ends in `" m"`.

**Validates: Requirements 4.3, 4.5**

### Property 11: Constant on-screen label height independent of camera distance

For any Connector_Midpoint and any two camera distances to that point (with the point in front of the camera in both cases), the rendered Relationship_Label element's height in CSS pixels SHALL be identical in both cases, and SHALL equal `RELATIONSHIP_LABEL_HEIGHT_PX` clamped to `[RELATIONSHIP_LABEL_HEIGHT_MIN_PX, RELATIONSHIP_LABEL_HEIGHT_MAX_PX]` (16 px by default, always between 14 and 20 px).

**Validates: Requirements 6.1, 6.2, 6.5**

### Property 12: Labels and leaders are hidden exactly when their anchor is behind the camera

For any Connector_Midpoint and any camera pose, the overlay SHALL render neither the Relationship_Label nor the Leader_Line for that Laser_Segment if and only if the point's camera-space Z is positive (behind the camera), and SHALL render both (subject to the layout engine's placement) whenever the point's camera-space Z is negative (in front of the camera).

**Validates: Requirements 6.3**

### Property 13: Stability under small camera movement, and previous-slot preference

For any label placed in a previous frame in a ring slot (`slotIndex >= 0`), and a new frame in which the ring search places every label, if the previous slot, evaluated at the new anchor, is collision-free (gap of at least 4 px) against the labels placed before it in key order and lies inside the viewport without clamping in both frames, then `layoutLabels` SHALL keep the same `slotIndex` and move the label's rectangle by exactly the anchor's own displacement. This holds for each label independently of how far other labels' anchors moved, and applies both when the label's anchor moved less than 8 px (the guaranteed contract) and when it moved 8 px or more (the previous slot is still tried first). A new slot MAY be chosen only when the previous slot would overlap another rectangle, violate the gap, or not fit in the viewport.

**Validates: Requirements 7.1, 7.2, 7.3, 7.8**

### Property 14: Identical input yields identical output across repeated calls

For any set of anchors and any `previous` map, calling `layoutLabels` twice with byte-identical arguments SHALL return byte-identical results both times.

**Validates: Requirements 7.4**

### Property 15: A slot change for one label never changes another label's presence

For any two layout calls with the same set of keys but different anchors or `previous` maps, the result SHALL contain every key exactly once, so one label changing its `slotIndex` never removes or hides another label. Visibility is decided only by the overlay's behind-camera test (Property 12).

**Validates: Requirements 7.5**

### Property 16: Box role styling is correctly ordered

For any two `BoxRole` values drawn from `{selected, reference}` and `related`, `boxRoleStyle` SHALL return a `lineWidth` and an `opacity` for the first that are each greater than or equal to the corresponding value for `related`; for `related` versus `group`, both values SHALL be strictly greater for `related`; and `boxRoleStyle('group').opacity` SHALL be no greater than `0.35 * boxRoleStyle('selected').opacity`.

**Validates: Requirements 8.2, 8.3, 8.4**

### Property 17: Box role assignment is a pure, total function with fixed precedence

For any combination of `isSelected`, `isReference`, `isRelated` and `isGroup` booleans, `deriveBoxRole` SHALL return exactly one of the five `BoxRole` values, following this precedence: `'selected'` whenever `isSelected` is true; otherwise `'reference'` whenever `isReference` is true; otherwise `'related'` whenever `isRelated` is true, regardless of `isGroup`; otherwise `'group'` when `isGroup` is true; otherwise `'background'`. In particular `'group'` is returned only when none of `isSelected`, `isReference` and `isRelated` is true.

**Validates: Requirements 8.1, 8.8**

### Property 18: No Bounding_Box_Wireframe is ever rendered as an opaque filled face

For any set of annotations and any selection/highlight/group state passed to `rebuildGroundTruthOverlay`, every `THREE.Mesh` added to the group SHALL be an invisible hitbox (`visible === false`), and every visible wireframe-drawing object added to the group SHALL be a line primitive (`LineSegments2`/`Line2`), never a visible filled `Mesh`.

**Validates: Requirements 9.3**

### Property 19: Disposal removes exactly the stale nodes

For any sequence of `update()` calls to the annotation overlay with varying Laser_Segment sets (including a call with an empty set), after each call the overlay's DOM SHALL contain exactly one label element and, where displaced, one visible leader line per layout key present in that call's input, and no elements for any key absent from that call's input. After `dispose()`, the overlay's elements SHALL be gone and no animation frame SHALL remain pending.

**Validates: Requirements 10.6**

### Property 20: The source-to-viewer transform is applied exactly as many times as before

For any `GroundTruthAnnotation` (already transformed once, at load time, via `boundingBoxUtils.ts`) and any pair of its endpoints used to form a Laser_Segment, the Connector_Midpoint and the screen-space Anchor derived from it by the overlay SHALL be computed solely from that annotation's existing `center`/`min`/`max` viewer-world coordinates, with no call to `sourcePointToViewer` or any other source-to-viewer transform occurring anywhere in `laserSegments`, `labelLayout.ts`, or `annotationOverlay.ts`.

**Validates: Requirements 11.3**

### Property 21: Layout keys are unique and deterministic

For any list of Laser_Segments, including lists where several segments share the same `source>target:predicate` key, `uniqueLayoutKeys` SHALL return one key per segment, all distinct, where the first occurrence of each raw key is unchanged and later occurrences get a deterministic `#n` suffix in segment order, and the same input SHALL always give the same output. The overlay SHALL render one label element per returned key.

**Validates: Requirements 3.6, 3.3**

### Property 22: Slot-change animation keeps the label and leader attached and never delays camera following

For any overlay update sequence with motion allowed: when a label's `slotIndex` is unchanged, its shown centre SHALL equal the current anchor plus the target offset exactly, so camera motion is followed with no easing. When a label's `slotIndex` changes, at every sampled time of the animation the shown centre SHALL lie on the path between the old and new offsets, the leader's anchor end SHALL equal the current anchor and its label end SHALL lie on the boundary of the shown label rectangle, and the shown centre SHALL equal the target after at most 200 ms. With the Reduced_Motion_Preference set, the shown centre SHALL equal the target immediately after every update.

**Validates: Requirements 2.7, 7.6, 7.7**

## Testing Strategy

**Unit and property tests (Vitest + fast-check, already a dev dependency), following the project's existing seeded-PRNG convention (see `viewerInput.explore.test.ts`, `gaussianSupport.test.ts`) and `fc.assert(..., { numRuns: 100 })` minimum per Requirement 12.2:**

- `viewer/labelLayout*.test.ts` (new): Properties 1 to 5 and 13 to 15. The generators build random `LayoutAnchor[]` (up to about 60 anchors, widths 60 to 240 px, heights from `relationshipLabelHeight()` with some variation, anchors anywhere including outside the viewport and including duplicates, viewports of at least 400 x 300). Properties 1 and 2 only draw inputs for which `labelsFit` is true (generated with `fc.pre`, which discards little because the generated viewports are roomy), so the generator is consistent with the precisely stated property. A separate generator for Property 4 builds crowded or tiny viewports where `labelsFit` is false. Example cases cover Requirement 12.1: no overlap when the labels fit, identical-anchor stacking with exactly the 4 px gap, the shelf fallback (a crowded set that overflows the ring search but fits), determinism, sub-8 px stability, previous-slot preference above 8 px, clamping with `displaced` decided after clamping, leader-endpoint-equals-anchor, and an overflow case (for example 40 anchors in a tiny viewport) that returns every label. A small example test checks `labelsFit` itself on hand-built cases.
- `viewer/queryViz*.test.ts` (extended and new): Properties 8 to 10 and 21. The removed badge-limiting tests are replaced by `relationshipLabelText` tests (catalogue label present or missing, with or without metre distance, fallback without `→` and `#id`) and a `laserSegments`-level test that two edges sharing a predicate with different targets produce two segments with different keys and different text, run for 1, 8, 9 and 40 edges (Requirements 12.3, 12.5). `uniqueLayoutKeys` is tested with duplicated raw keys (Requirement 12.10).
- `ground-truth/boxRoles.test.ts` (new): Properties 16 and 17. `fc.assert` over the four boolean flags checks the precedence of `deriveBoxRole`, including that `isRelated` always beats `isGroup`, and a table-driven test over the five `BoxRole` values checks `boxRoleStyle` ordering (Requirement 12.4).
- `ground-truth/GroundTruthOverlay.test.ts` (new): Property 18, by calling `rebuildGroundTruthOverlay` with `fc`-generated annotation sets and selection/highlight combinations and scanning the resulting `THREE.Group` for any visible filled `Mesh`. It also holds the regression test that `rebuildGroundTruthOverlay` still succeeds for the existing `viewerInput.explore.test.ts` call shape (Requirement 12.6), and the "find tables" test: three large annotations that are highlighted or coloured are drawn in the `related` batch with the `related` opacity, while an unmatched large annotation with `showAll` on is drawn in the `group` batch (Requirement 12.9). Roles are read from `userData.boxRole`.
- `viewer/annotationOverlay.*.test.ts` (new, jsdom, all required): Properties 6, 7, 11, 12, 19, 20 and 22, plus the duplicate-key DOM check for Property 21. A `THREE.PerspectiveCamera` at known distances and poses drives the behind-camera and constant-height assertions (`element.style.height` equals `RELATIONSHIP_LABEL_HEIGHT_PX`). Injected `now`, `prefersReducedMotion`, `requestFrame` and `cancelFrame` make the slot-change easing and the reduced-motion snap deterministic. Example tests cover an empty segment list (lasers toggle off) leaving no label or leader elements, behind-camera hiding, the leaders `<svg>` preceding the labels, and `pointer-events: none` on the root. The unchanged-inputs check is tested by calling `update()` twice with identical inputs and asserting that `layoutLabels` is not run again (a spy) and that the element nodes keep their identity, and by asserting that a change of the camera matrix, the `segments` reference, the `labelsById` reference or the size does re-run it. This replaces the earlier "0 versus N calls" idea: the render loop still calls the overlay about every 100 ms while idle, so what is tested is the overlay's own skip, not the number of callback calls.
- Property 20 is checked by source-level assertions in the overlay test that no transform function is imported or called in `labelLayout.ts` or `annotationOverlay.ts`; the existing `boundingBoxUtils`/`coordinateTransform` tests stay the single place the transform is tested directly.
- Timing smoke test (Requirement 10.7, optional, best-effort): run `layoutLabels` on 40 anchors 20 times and assert the median is under the CI-tolerant 5 ms bound, with a comment noting the 2 ms development-machine target.

**Existing regression coverage kept passing, unchanged in intent:**

- `queryViz.test.ts`'s `colorMapFromGroups` tests, and the `laserSegments` "only known endpoints" and "colour by target group" tests (Requirements 3.5, 4.6).
- `viewerInput.explore.test.ts`'s use of `rebuildGroundTruthOverlay` for mouse-look/picking (Requirements 12.6, 9.4).
- `laserLines.ts`'s halo/core Connector drawing (Requirement 5.2).

**Build gates (Requirement 12.7), run from `frontend/`:**

```
npx tsc -b
npx vitest --run
npm run build
```

All three must pass with no errors before this feature is considered implemented-and-verified, per the Product Steering's "honest capability claims" rule.
