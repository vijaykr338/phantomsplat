# Implementation Plan: Relationship Annotation Layout

## Overview

Frontend-only change (TypeScript, React, Three.js, Vitest + fast-check). The plan builds the pure modules first (`queryViz.ts` helpers, `viewer/labelLayout.ts`, `ground-truth/boxRoles.ts`), then the scene-side changes (`laserLines.ts`, `GroundTruthOverlay.ts`), then the DOM overlay (`viewer/annotationOverlay.ts`, `overlays.css`), the render-loop callback (`useViewerEngine.ts`), and finally the wiring in `Viewer.tsx`. Nothing under `backend/` changes, and no change is made to the Spark renderer setup, selection logic, or camera input.

Conventions for every task below (all paths relative to `frontend/src/`):

- Tests use Vitest and fast-check with a seeded generator and `numRuns >= 100` for property tests, following `viewerInput.explore.test.ts`.
- Overlay tests run under jsdom, as the existing config allows.
- Tests that implement Requirement 12 are required (no `*`). Only extra coverage beyond Requirement 12 is marked optional.
- Test files are split so that every file is edited by one task per wave (see the dependency graph).

## Tasks

- [ ] 1. Relationship label text and per-edge labels in `viewer/queryViz.ts`
  - [ ] 1.1 Add label helpers and remove the badge limits in `viewer/queryViz.ts`
    - Add `catalogueLabelsById(annotations)`, `referenceIdsFrom(groups)` (ids of the `HighlightGroup` whose `group_id === 'reference'`) and `relationshipLabelText(edge, labelsById)` as specified in the design.
    - Text format: `predicate → label #id`, plus ` · <metre text>` when `distance_m !== null` and `edge.label` ends with ` m`. If the catalogue label is missing, return `predicate` plus the metre suffix, with no `→` and no `#id`.
    - Remove `badge` from `LaserSegment`, and remove `MAX_BADGES`, `BADGE_ALL_UP_TO` and the badge logic from `laserSegments`. Keep the key format `source>target:predicate`, the colour rule, and the rule that edges with an unknown endpoint produce no segment.
    - Do not change any existing API TypeScript interface.
    - _Requirements: 3.1, 3.2, 3.3, 3.5, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 5.1, 11.5, 11.6_

  - [ ] 1.2 Reduce `viewer/laserLines.ts` to Connector-only drawing
    - Remove the `segment.badge` branch and the `makeLabelSprite` sprite creation (and the now-unused imports) from `rebuildLaserLines`.
    - Keep the halo and dashed core lines, `setLaserResolution`, and `disposeLaserLines` unchanged in behaviour.
    - _Requirements: 3.2, 5.2, 10.6, 11.2_

  - [ ] 1.3 Update `viewer/queryViz.test.ts` for per-edge labels
    - Replace the obsolete "badges every line..." test, which reads `segment.badge`.
    - Add unit tests for `relationshipLabelText`: catalogue label present, label missing (predicate only, no `→`, no `#id`), and preserved metre text.
    - Add a test that `laserSegments` returns exactly one segment, and therefore one label, per usable edge for 1, 8, 9 and 40 edges.
    - Add a test that two edges with the same predicate and different targets produce two segments with different keys and different label text.
    - Keep the existing `colorMapFromGroups`, "only known endpoints" and "colour by target group" tests passing.
    - _Requirements: 3.1, 3.2, 3.3, 3.5, 4.1, 4.2, 4.3, 4.6, 12.3, 12.5_

  - [ ] 1.4 Write property test for per-segment labels
    - Add to `viewer/queryViz.test.ts`.
    - **Property 8: Every Laser_Segment keeps its own distinct Relationship_Label**
    - **Validates: Requirements 3.1, 3.2, 3.3, 12.3, 12.5**

  - [ ] 1.5 Write property test for label text composition
    - Add to `viewer/queryViz.test.ts`.
    - **Property 9: Relationship_Label text names the target and keeps the predicate and distance**
    - **Validates: Requirements 4.1, 4.2, 4.5, 12.3**

  - [ ] 1.6 Write property test for the missing-label fallback
    - Add to `viewer/queryViz.test.ts`.
    - **Property 10: Relationship_Label fallback keeps the predicate without a generated target name**
    - **Validates: Requirements 4.3, 4.5, 12.3**

- [ ] 2. Pure screen-space layout engine in `viewer/labelLayout.ts`
  - [ ] 2.1 Implement `viewer/labelLayout.ts`
    - Export `LayoutAnchor`, `LayoutOptions`, `PlacedLabel` and `layoutLabels(anchors, options)`.
    - Implement the design algorithm: sort by `key`; a 17-candidate slot ring (slot 0 centred, then 8 compass offsets at `height * 1.1` and `height * 2.2`); a `gapPx` default of 4; 8 px hysteresis that reuses `previous.slotIndex` when it is still valid; first-fit, then least-overlap-area overflow; final clamp into the viewport.
    - Return exactly one `PlacedLabel` per input, with `displaced` and the unclamped `anchorX`/`anchorY` carried through.
    - Import nothing from Three.js, the DOM or the camera, and contain no spatial reasoning.
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 6.4, 7.1, 7.2, 7.3, 7.4, 11.4_

  - [ ] 2.2 Write example unit tests in `viewer/labelLayout.test.ts`
    - Cover every case listed in Requirement 12.1: no overlaps when space allows, two identical anchors separated, determinism for identical inputs, stability for camera movement under 8 px, clamping of off-canvas anchors, leader endpoints (`anchorX`/`anchorY`) equal to the input anchor with `displaced` false for an undisplaced label, and the overflow case (for example 40 labels in a tiny viewport: every label returned, none dropped).
    - _Requirements: 1.1, 1.2, 1.4, 1.5, 1.6, 2.4, 2.5, 6.4, 7.1, 7.2, 12.1_

  - [ ] 2.3 Write property test for no overlap when space allows
    - New file `viewer/labelLayout.packing.property.test.ts`.
    - **Property 1: No overlap when space allows, including identical anchors**
    - **Validates: Requirements 1.1, 1.2, 12.2**

  - [ ] 2.4 Write property test for the minimum gap
    - Add to `viewer/labelLayout.packing.property.test.ts`.
    - **Property 2: Minimum gap between displaced labels**
    - **Validates: Requirements 1.3, 12.2**

  - [ ] 2.5 Write property test for canvas containment
    - Add to `viewer/labelLayout.packing.property.test.ts`. Include anchors outside the viewport and assert the returned `anchorX`/`anchorY` stay unclamped.
    - **Property 3: Labels always stay inside the canvas**
    - **Validates: Requirements 1.4, 6.4, 12.2**

  - [ ] 2.6 Write property test for overflow behaviour
    - Add to `viewer/labelLayout.packing.property.test.ts`.
    - **Property 4: Overflow preserves every label and minimises overlap**
    - **Validates: Requirements 1.5, 12.2**

  - [ ] 2.7 Write property test for input-order independence
    - New file `viewer/labelLayout.stability.property.test.ts`.
    - **Property 5: Deterministic layout independent of input order**
    - **Validates: Requirements 1.6, 12.2**

  - [ ] 2.8 Write property test for stability under small camera movement
    - Add to `viewer/labelLayout.stability.property.test.ts`.
    - **Property 13: Stability under small camera movement**
    - **Validates: Requirements 7.1, 7.2, 7.3, 12.2**

  - [ ] 2.9 Write property test for repeatability
    - Add to `viewer/labelLayout.stability.property.test.ts`.
    - **Property 14: Identical input yields identical output across repeated calls**
    - **Validates: Requirements 7.4, 12.2**

  - [ ] 2.10 Write property test for slot-change isolation
    - Add to `viewer/labelLayout.stability.property.test.ts`.
    - **Property 15: A slot change for one label never changes another label's visibility**
    - **Validates: Requirements 7.5, 12.2**

  - [ ]* 2.11 Write timing smoke test for 40 labels
    - Add to `viewer/labelLayout.test.ts`.
    - Run `layoutLabels` on 40 anchors 20 times and assert the median is under 5 ms. Add a comment that 2 ms is the Requirement 10.7 target.
    - _Requirements: 10.7_

- [ ] 3. Box roles in `ground-truth/boxRoles.ts`
  - [ ] 3.1 Implement `ground-truth/boxRoles.ts`
    - Export `BoxRole`, `BoxRoleStyle`, `boxRoleStyle(role)` with the design table (selected and reference 3 px at opacity 1; related 2 px at 0.6; group 1.5 px at 0.35; background 1 px at 0.3), `isGroupBox(annotation, all)` and `deriveBoxRole(params)`.
    - Keep these functions pure, with no Three.js or WebGL dependency.
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.6, 9.2_

  - [ ] 3.2 Write tests for the Box_Role style mapping in `ground-truth/boxRoles.test.ts`
    - Table-driven checks over all five roles for the ordering required by Requirements 8.2, 8.3 and 8.4: selected and reference are at least related in line weight and opacity; related is strictly above group; group opacity is at most 0.35 times selected opacity.
    - Include `isGroupBox` cases: a box of at least 3 times the median extent, an empty list returning false, and a typical-size box returning false.
    - **Property 16: Box role styling is correctly ordered**
    - **Validates: Requirements 8.2, 8.3, 8.4, 12.4**

  - [ ]* 3.3 Write property test for role assignment totality
    - Add to `ground-truth/boxRoles.test.ts`, using `fc.assert` over the four boolean flags with `numRuns >= 100`.
    - **Property 17: Box role assignment is a pure, total function of existing state**
    - **Validates: Requirements 8.1**

- [ ] 4. Per-role wireframes in `ground-truth/GroundTruthOverlay.ts`
  - [ ] 4.1 Switch wireframe drawing to per-role `LineSegments2`/`LineMaterial`
    - Replace the `strong`/`dim` `LineBasicMaterial` batches with one batch per `BoxRole` actually present, each drawn as `LineSegmentsGeometry` + `LineSegments2` + `LineMaterial({ vertexColors: true, linewidth, opacity, transparent: true, depthTest: false, resolution })`. The width and opacity come from `boxRoleStyle`. Keep `renderOrder = 30`.
    - Add the optional parameter `referenceIds?: ReadonlySet<string>`, defaulting to an empty set. Derive each role with `deriveBoxRole` from the existing `isSelected`, `isHighlighted`, `manualColor`, `groupColor` and `showAll` locals, the reference ids and `isGroupBox(annotation, annotations)`.
    - Keep the invisible hitboxes (`visible = false`, `userData.isHitbox`, `onGroundTruthSelect`), the existing set of boxes drawn, the per-vertex colours, the object-name labels (`label · #id`) and `makeLabelSprite` exactly as they are today. Never create a visible filled mesh.
    - Update `disposeChildren` so the new `LineSegments2` geometry and material are disposed (they extend `Mesh`, so confirm they are covered).
    - Export `setGroundTruthResolution(group, width, height)` that updates every `LineMaterial.resolution`, mirroring `setLaserResolution`.
    - Existing callers that omit the new parameters must keep working.
    - _Requirements: 5.3, 5.4, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 9.1, 9.2, 9.3, 9.4, 10.4, 11.2_

  - [ ] 4.2 Write regression tests in `ground-truth/GroundTruthOverlay.test.ts`
    - Test that `rebuildGroundTruthOverlay({ group, annotations, selectedId: null, onSelect })` still succeeds with the same call shape that `engine/viewerInput.explore.test.ts` uses, and still adds one invisible hitbox per annotation with `userData.isHitbox`, `userData.groundTruthId` and `userData.onGroundTruthSelect` set.
    - Test that the number of wireframe batches equals the number of distinct roles present, and that no wireframe is drawn when no box is selected, highlighted or coloured and `showAll` is false.
    - Run the unchanged `engine/viewerInput.explore.test.ts` and confirm it passes.
    - _Requirements: 8.7, 9.4, 10.4, 12.6_

  - [ ]* 4.3 Write property test for no filled wireframe faces
    - Add to `ground-truth/GroundTruthOverlay.test.ts`, using `fc`-generated annotations and selection, highlight and group state.
    - Assert that every `THREE.Mesh` that is not a `LineSegments2` is an invisible hitbox, and that every visible object is a line primitive.
    - **Property 18: No Bounding_Box_Wireframe is ever rendered as an opaque filled face**
    - **Validates: Requirements 9.3**

- [ ] 5. Checkpoint - Pure modules and scene-side changes
  - From `frontend`, run `npx tsc -b` and `npx vitest --run`. Ensure all tests pass, ask the user if questions arise.

- [ ] 6. Screen-space annotation overlay
  - [ ] 6.1 Implement `viewer/annotationOverlay.ts`
    - Export `AnnotationOverlayHandle` and `createAnnotationOverlay(container)` with `update({ camera, segments, labelsById, width, height })` and `dispose()`.
    - In `update`: skip segments whose Connector_Midpoint has positive camera-space Z; project the others with `Vector3.project` into CSS pixels; build text with `relationshipLabelText`; measure width with a cached 2D canvas, falling back to a character-count estimate when no 2D context exists; use a fixed label height of 22 px; call `layoutLabels` with the previous result map.
    - Reconcile one `<svg>` by segment key: a `<g class="leaders">` first, containing one thin (1.5 px at most) `<path>` per displaced label from the anchor to the label, in the segment colour. A `<g class="labels">` follows, with one `relationship-label` group (`<rect>` and `<text>`) per visible segment, with its border and text in the segment colour. Remove nodes for keys no longer present and prune the text-measurement cache.
    - Skip the layout and DOM work when the camera matrix, the `segments` and `labelsById` references, and the size are unchanged since the last call.
    - Use the existing viewer-world midpoint from the segment. Do not call any source-to-viewer transform.
    - Set `pointer-events: none` on the root, and make `dispose()` remove the svg and clear the caches.
    - _Requirements: 1.6, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.1, 3.2, 3.4, 4.1, 5.1, 6.1, 6.2, 6.3, 6.4, 10.1, 10.2, 10.3, 10.5, 10.6, 11.3, 11.4, 11.5_

  - [ ] 6.2 Add overlay styles to `styles/overlays.css`
    - Add `.annotation-overlay` (absolute, `inset: 0`, `z-index: 2`, `pointer-events: none`), `.annotation-overlay svg`, `.relationship-label rect` and `.relationship-label text`.
    - Add `transition: transform 200ms ease, opacity 150ms ease` for `.relationship-label`, with a `@media (prefers-reduced-motion: reduce)` rule setting `transition: none`.
    - Keep colours consistent with the existing pill look (`rgba(12, 12, 20, 0.82)` fill).
    - _Requirements: 6.1, 6.2, 7.6, 7.7, 11.2_

  - [ ]* 6.3 Write property test for leader lines
    - New file `viewer/annotationOverlay.layout.test.ts` (jsdom).
    - **Property 6: Leader lines exist exactly when a label is displaced, and end at the anchor**
    - **Validates: Requirements 2.1, 2.4, 2.5**

  - [ ]* 6.4 Write property test for label and leader colours
    - Add to `viewer/annotationOverlay.layout.test.ts`.
    - **Property 7: Leader and label colour match the Laser_Segment colour**
    - **Validates: Requirements 2.2, 5.1**

  - [ ]* 6.5 Write property test for stale node removal
    - Add to `viewer/annotationOverlay.layout.test.ts`, using sequences of `update()` calls with growing, shrinking and empty segment sets.
    - **Property 19: Disposal removes exactly the stale nodes**
    - **Validates: Requirements 10.6**

  - [ ]* 6.6 Write property test for constant label height
    - New file `viewer/annotationOverlay.camera.test.ts` (jsdom), using `THREE.PerspectiveCamera` poses at known distances.
    - **Property 11: Constant on-screen label height independent of camera distance**
    - **Validates: Requirements 6.1, 6.2**

  - [ ]* 6.7 Write property test for behind-camera hiding
    - Add to `viewer/annotationOverlay.camera.test.ts`.
    - **Property 12: Labels and leaders are hidden exactly when their anchor is behind the camera**
    - **Validates: Requirements 6.3**

  - [ ]* 6.8 Write property test for transform-free midpoints
    - New file `viewer/annotationOverlay.invariants.test.ts`. Assert that the Anchor is derived only from the segment's viewer-world endpoints, and that the module sources import no source-to-viewer transform.
    - **Property 20: The source-to-viewer transform is applied exactly as many times as before**
    - **Validates: Requirements 11.3**

  - [ ]* 6.9 Write example tests for overlay behaviour
    - Add to `viewer/annotationOverlay.invariants.test.ts`: a repeated `update()` with an unchanged camera and inputs does not re-run layout (spy on `layoutLabels` or compare node identity); the leaders group precedes the labels group in the svg; an empty segment list (lasers off) leaves no label or leader nodes; the root has `pointer-events: none`.
    - _Requirements: 2.6, 3.4, 10.1, 10.2_

- [ ] 7. Render-loop callback in `hooks/useViewerEngine.ts`
  - [ ] 7.1 Add the optional `onAnnotationFrame` callback
    - Add `onAnnotationFrame?: (camera: THREE.PerspectiveCamera, width: number, height: number) => void` to the hook's props and to `callbacksRef` (including the sync effect and its dependency list).
    - Invoke it in `renderer.setAnimationLoop` immediately after `perf?.frame(now, renderer)`, so it runs only on frames that actually rendered.
    - Make no other change: leave the `SparkRenderer`/`SplatMesh` setup, the pointer and keyboard input wiring, and the idle throttle unchanged.
    - _Requirements: 10.1, 10.2, 11.2_

- [ ] 8. Wire everything together in `Viewer.tsx`
  - [ ] 8.1 Wire box roles into `Viewer.tsx`
    - Compute `referenceIdsFrom(highlightGroups)` in a `useMemo` next to `colorById`, and pass it as `referenceIds` to `rebuildGroundTruthOverlay`. Add it to that effect's dependency list.
    - Call `setGroundTruthResolution(group, width, height)` on the groundTruth group from the existing container resize handling, and once after each rebuild using the renderer size (as the laser effect does).
    - Leave selection, highlight, grouping and camera logic unchanged.
    - _Requirements: 8.1, 8.5, 8.7, 11.2_

  - [ ] 8.2 Wire the relationship label overlay into `Viewer.tsx`
    - Add `<div ref={annotationOverlayRef} className="annotation-overlay" aria-hidden="true" />` inside `.stage`, as a sibling of `.stage__canvas`.
    - Create the overlay with `createAnnotationOverlay` in an effect on mount and call `dispose()` on cleanup.
    - Compute `catalogueLabelsById(groundTruth)` in a `useMemo`. Keep the current laser segments and labels in an `annotationInputsRef`, as with `placementLabelRef`, using `showLasers ? laserSegments(spatialEdges, centers, colorById) : []` so the lasers toggle hides labels and leaders together with the Connectors.
    - Pass `onAnnotationFrame` to `useViewerEngine`, calling `overlay.update` with the camera, the segments and labels from the ref, and the width and height.
    - Also call `update` once from the effect that rebuilds the laser lines, using the last camera, so a change of segments appears immediately while the render loop is idle.
    - Keep the existing laser-line effect and the StageToolbar props unchanged.
    - _Requirements: 3.1, 3.2, 3.4, 3.5, 10.1, 10.2, 10.6, 11.2, 11.5_

- [ ] 9. Final checkpoint - Verification and scope
  - Run from `frontend`: `npx tsc -b`, `npx vitest --run`, and `npm run build`. All three must finish with no errors.
  - Run `git status` and `git diff --stat`, and confirm that no file under `backend/` changed.
  - Confirm that no change touched the Spark renderer setup, the selection logic or the camera input code. In particular, `hooks/useViewerEngine.ts` must differ only by the `onAnnotationFrame` addition, and `engine/viewerInput.ts` and `engine/` must be unchanged.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 11.1, 11.2, 11.3, 11.6, 12.7_

## Notes

- Tasks marked with `*` are optional extra coverage. Every test sub-task that implements Requirement 12 (12.1 to 12.6) is required.
- Property tests are split across files (`labelLayout.packing.property.test.ts`, `labelLayout.stability.property.test.ts`, `annotationOverlay.*.test.ts`) so that independent properties can run in parallel waves. Tasks sharing a file sit in different waves.
- Each property task references its numbered property from `design.md`.
- Task 8.2 adds an explicit `update` call because the idle render throttle can delay the next rendered frame after a result arrives.
- Honest-status rule: the feature counts as implemented-and-verified only after task 9 passes.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1", "3.1", "7.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "2.2", "2.3", "2.7", "3.2", "4.1", "6.1", "6.2"] },
    { "id": 2, "tasks": ["1.4", "2.4", "2.8", "2.11", "3.3", "4.2", "6.3", "6.6", "6.8", "8.1"] },
    { "id": 3, "tasks": ["1.5", "2.5", "2.9", "4.3", "6.4", "6.7", "6.9", "8.2"] },
    { "id": 4, "tasks": ["1.6", "2.6", "2.10", "6.5"] }
  ]
}
```
