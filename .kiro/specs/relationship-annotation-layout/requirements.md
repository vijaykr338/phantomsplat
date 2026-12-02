# Requirements Document

## Introduction

PhantomSplat draws spatial relationship annotations over the 3D Gaussian Splatting scene. Each returned spatial edge is rendered as a laser connector with an optional label pill (for example `seated_at` or `on_surface`), and ground-truth bounding boxes are drawn as 1px wireframes. In dense results, label pills for different edges are drawn at the same connector midpoint and stack exactly on top of each other. The edge label rule hides relation labels when more than 8 edges are returned. Label pills have a fixed world-space height, so they appear very large close to the camera. All bounding boxes share the same line weight, so large group-spanning boxes clutter the scene and hide the reconstruction.

This feature improves the layout and styling of those annotations in the frontend only. It adds a screen-space label layout with collision avoidance and leader lines, includes the target in each edge label, applies role-based bounding box styling, and keeps the layout stable during camera movement. It preserves every existing label, colour, connector and bounding box, and does not change the backend, geometry calculations, selection, highlighting, camera interaction or the Spark renderer.

This feature is implemented-and-verified only when the regression tests and the build commands listed in Requirement 12 pass.

## Glossary

- **Annotation_Layer**: The frontend viewer code that draws laser connectors, relationship labels, object-name labels and ground-truth bounding boxes over the splat scene (`viewer/laserLines.ts`, `viewer/queryViz.ts`, `ground-truth/GroundTruthOverlay.ts`).
- **Label_Layout_Engine**: A pure TypeScript module that computes screen-space positions for relationship labels from projected anchor points and label sizes, with no dependency on Three.js scene objects.
- **Relationship_Label**: A compact pill of text attached to one spatial edge, containing the predicate name, the target object, and the metre distance where the backend returned one.
- **Spatial_Edge**: A backend-returned relation with a source ID, target ID, predicate, optional distance and label.
- **Laser_Segment**: The frontend representation of one Spatial_Edge, comprising a connector between two object centres, a colour, a key and a label.
- **Connector**: The pair of lines (halo and dashed core) drawn between the source and target centres of a Laser_Segment.
- **Connector_Midpoint**: The point halfway between the source centre and the target centre of a Laser_Segment, in viewer-world coordinates.
- **Leader_Line**: A thin line drawn in the Connector colour from a displaced Relationship_Label back to its Connector_Midpoint.
- **Anchor**: The screen-space projection of a Connector_Midpoint.
- **Bounding_Box_Wireframe**: The wireframe box drawn for a ground-truth annotation.
- **Box_Role**: One of `selected`, `reference`, `related`, `group` or `background`, assigned to a Bounding_Box_Wireframe from existing selection, highlight and group state.
- **Group_Box**: A Bounding_Box_Wireframe that spans a set of objects (for example a table-and-chairs group) and whose extent is at least 3 times the largest extent of any single member object. A Group_Box only receives the Box_Role `group` while it is not selected, not a reference, not highlighted, not coloured and not a query match.
- **Catalogue_Label**: The object label for an object ID taken from the loaded scene annotations.
- **Reduced_Motion_Preference**: The browser `prefers-reduced-motion: reduce` media setting.
- **Labels_Fit**: The condition that the Relationship_Label rectangles can be arranged inside the viewer canvas without overlap and with the minimum gap. It is tested conservatively by deterministic shelf packing: labels sorted by Laser_Segment key are placed left to right in rows whose pitch is the tallest label height plus the 4 CSS pixel gap, with the 4 CSS pixel gap between neighbours, and every label ends up inside the canvas. A set can fit physically while Labels_Fit is false; the guarantees below make no claim for such sets.
- **Label_Height**: The constant on-screen height of a Relationship_Label, defined by the single named constant `RELATIONSHIP_LABEL_HEIGHT_PX` (16 CSS pixels), clamped to between 14 and 20 CSS pixels.
- **Viewer**: The React/Three.js workspace in `Viewer.tsx` that owns selection and visualisation state.

## Requirements

### Requirement 1: Label collision avoidance

**User Story:** As a demo user, I want relationship labels that never sit on top of each other, so that I can read every relation in the scene.

#### Acceptance Criteria

1. WHEN Labels_Fit holds, THE Label_Layout_Engine SHALL assign each Relationship_Label a screen position so that no two label rectangles overlap, including when several Relationship_Labels have overlapping rectangles at their Anchors.
2. WHEN Labels_Fit holds and two or more Relationship_Labels have identical Anchors, THE Label_Layout_Engine SHALL assign them distinct non-overlapping screen positions.
3. WHEN Labels_Fit holds, THE Label_Layout_Engine SHALL keep a minimum gap of 4 CSS pixels between every pair of Relationship_Label rectangles, whether or not either one was displaced.
4. THE Label_Layout_Engine SHALL keep each Relationship_Label rectangle fully inside the viewer canvas bounds. THE Label_Layout_Engine SHALL clamp each candidate rectangle into the canvas before testing it against the other rectangles, so that clamping never creates an overlap or a gap violation that the search did not account for, and SHALL decide whether a label is displaced only after clamping.
5. IF Labels_Fit does not hold or no collision-free position exists for a label, THEN THE Label_Layout_Engine SHALL still return every Relationship_Label, SHALL prefer positions that keep the 4 CSS pixel gap where physically possible, and SHALL NOT produce a total overlap area larger than the total overlap area of centring every label on its Anchor.
6. THE Label_Layout_Engine SHALL process Relationship_Labels in a deterministic order derived from the layout key of the Laser_Segment, so that identical inputs produce identical positions.

### Requirement 2: Leader lines

**User Story:** As a demo user, I want a clear visual link from each displaced label to its connector, so that I can tell which relation each label describes.

#### Acceptance Criteria

1. WHEN the Label_Layout_Engine displaces a Relationship_Label from its Anchor, THE Annotation_Layer SHALL draw a Leader_Line from the Relationship_Label to the Connector_Midpoint of the same Laser_Segment.
2. THE Annotation_Layer SHALL draw each Leader_Line in the colour of the Connector of the same Laser_Segment.
3. THE Annotation_Layer SHALL draw each Leader_Line thinner than the Connector core line, with a width of at most 1.5 CSS pixels.
4. THE Annotation_Layer SHALL end each Leader_Line exactly at the Anchor of the same Laser_Segment.
5. WHEN a Relationship_Label is not displaced from its Anchor, THE Annotation_Layer SHALL omit the Leader_Line for that Relationship_Label.
6. THE Annotation_Layer SHALL draw Relationship_Labels above Leader_Lines and Leader_Lines above Connectors.
7. THE Annotation_Layer SHALL move each Leader_Line together with its Relationship_Label in the same frame, including during a placement slot change animation, so that the label end of the Leader_Line stays on the label rectangle and the two never separate.

### Requirement 3: Every relation keeps a label

**User Story:** As a demo user, I want every relation to keep its own label, so that no spatial information is hidden to reduce clutter.

#### Acceptance Criteria

1. WHEN the number of Laser_Segments is greater than 8, THE Annotation_Layer SHALL draw one Relationship_Label for every Laser_Segment.
2. THE Annotation_Layer SHALL draw one Relationship_Label per Laser_Segment regardless of the number of Laser_Segments, replacing the existing limits of 8 edges for all labels and 10 badges for metre labels.
3. WHEN two Spatial_Edges share the same predicate, THE Annotation_Layer SHALL keep a separate Relationship_Label for each Spatial_Edge and SHALL NOT merge or drop either one.
4. WHILE the lasers toggle in the StageToolbar is off, THE Annotation_Layer SHALL hide all Relationship_Labels and Leader_Lines together with the Connectors.
5. THE Annotation_Layer SHALL keep the existing rule that a Spatial_Edge whose source or target is not in the loaded scene produces no Laser_Segment.
6. WHEN two or more Laser_Segments have the same key string, THE Annotation_Layer SHALL derive a unique layout key for each of them by appending a deterministic occurrence suffix (`#2`, `#3`, and so on, in segment order) to every occurrence after the first, so that each Laser_Segment keeps its own layout entry, DOM element and Relationship_Label. The Laser_Segment key format itself stays unchanged.

### Requirement 4: Target-aware label text

**User Story:** As a demo user, I want each label to name its target object, so that identical relations are distinguishable.

#### Acceptance Criteria

1. THE Annotation_Layer SHALL compose Relationship_Label text as the predicate name, a separator ` → `, the Catalogue_Label of the target object, a space, and `#` followed by the target ID, for example `on_surface → vase #12`.
2. WHERE the backend returns a metre distance for the Spatial_Edge, THE Annotation_Layer SHALL include the existing metre-distance text in the Relationship_Label.
3. IF the Catalogue_Label for the target ID is missing, THEN THE Annotation_Layer SHALL compose the Relationship_Label text as the predicate name plus the existing metre suffix when one is present, without a generated target name or target ID.
4. THE Annotation_Layer SHALL build Relationship_Label text only from the returned predicate, the returned target ID, the Catalogue_Label and the returned distance.
5. THE Annotation_Layer SHALL keep the predicate name in every Relationship_Label.
6. THE Annotation_Layer SHALL keep the existing Laser_Segment key format `source>target:predicate` unchanged.

### Requirement 5: Preserved colours and connectors

**User Story:** As a demo user, I want labels and connectors to keep their meaning and colours, so that the existing visual language is preserved.

#### Acceptance Criteria

1. THE Annotation_Layer SHALL colour each Relationship_Label border and each Leader_Line with the existing Laser_Segment colour, which is the colour assigned to the target ID or the match colour when no target colour exists.
2. THE Annotation_Layer SHALL keep the existing Connector halo and dashed core lines for every Laser_Segment.
3. THE Annotation_Layer SHALL keep the existing selection, match, muted and manual swatch colours unchanged.
4. THE Annotation_Layer SHALL keep the existing object-name labels in the form `label · #id` for selected and highlighted objects.

### Requirement 6: Constant on-screen label size

**User Story:** As a demo user, I want compact labels that stay the same readable size at any camera distance, so that close-up views are not covered by large pills.

#### Acceptance Criteria

1. THE Annotation_Layer SHALL render Relationship_Labels at a constant on-screen height in CSS pixels, independent of the camera distance to the Connector_Midpoint.
2. THE Annotation_Layer SHALL render Relationship_Labels at the Label_Height, which is `RELATIONSHIP_LABEL_HEIGHT_PX` (16 CSS pixels) clamped to between 14 and 20 CSS pixels, with label text between 11 and 12 CSS pixels tall, so that labels stay compact and readable.
3. IF the Connector_Midpoint is behind the camera, THEN THE Annotation_Layer SHALL hide the Relationship_Label and Leader_Line for that Laser_Segment until the Connector_Midpoint is in front of the camera.
4. WHEN the Connector_Midpoint is outside the viewer canvas but in front of the camera, THE Label_Layout_Engine SHALL clamp the Relationship_Label rectangle inside the canvas and keep its Leader_Line anchored to the projected Connector_Midpoint.
5. THE Annotation_Layer SHALL take the label height used by the layout, the DOM elements and the tests from the single named constant `RELATIONSHIP_LABEL_HEIGHT_PX`, so that changing that one constant retunes every consumer.

### Requirement 7: Stable layout during camera movement

**User Story:** As a demo user, I want annotation positions to stay stable while I move the camera, so that labels do not jitter or flicker.

#### Acceptance Criteria

1. FOR EACH Relationship_Label whose Anchor moved by less than 8 CSS pixels since the previous frame, THE Label_Layout_Engine SHALL keep that label in the same relative placement slot with respect to its Anchor as in the previous frame, independently of how far the Anchors of other Relationship_Labels moved.
2. WHEN a Relationship_Label stays in the same relative placement slot, THE Label_Layout_Engine SHALL move the Relationship_Label by the same displacement as its Anchor, so that the Relationship_Label moves smoothly with the scene.
3. THE Label_Layout_Engine SHALL change the placement slot of a Relationship_Label only when keeping the previous slot would cause an overlap with, or a gap violation against, another Relationship_Label placed earlier in the same pass, or would not fit inside the canvas.
4. WHEN the camera is stationary, THE Label_Layout_Engine SHALL produce identical positions on consecutive frames.
5. WHEN a Relationship_Label changes placement slot, THE Annotation_Layer SHALL keep the visibility of every other Relationship_Label unchanged.
6. WHILE the Reduced_Motion_Preference is set, THE Annotation_Layer SHALL move Relationship_Labels and their Leader_Lines to their new positions without animated transitions.
7. WHILE the Reduced_Motion_Preference is not set, THE Annotation_Layer SHALL animate a Relationship_Label only when it changes placement slot, over no more than 200 ms, and SHALL NOT delay or ease the position changes that follow the camera, so that labels do not lag behind the scene.
8. WHEN the Anchor of a Relationship_Label moved by 8 CSS pixels or more since the previous frame, THE Label_Layout_Engine SHALL search for its position again in the same deterministic order, trying the previous placement slot first and keeping it whenever it is still collision-free.

### Requirement 8: Role-based bounding box styling

**User Story:** As a demo user, I want bounding boxes styled by role, so that related objects stay distinguishable without hiding the reconstruction.

#### Acceptance Criteria

1. THE Annotation_Layer SHALL assign each Bounding_Box_Wireframe exactly one Box_Role from the existing selection, highlight, group and background state, using the precedence `selected`, `reference`, `related` (coloured, highlighted or a query match), `group`, `background`, and SHALL NOT change that state.
2. THE Annotation_Layer SHALL draw Bounding_Box_Wireframes with the Box_Role `selected` or `reference` at a higher line weight and a higher opacity than Bounding_Box_Wireframes with the Box_Role `related`.
3. THE Annotation_Layer SHALL draw Bounding_Box_Wireframes with the Box_Role `related` at a higher opacity than Bounding_Box_Wireframes with the Box_Role `group`.
4. THE Annotation_Layer SHALL draw each Bounding_Box_Wireframe with the Box_Role `group` at an opacity no greater than 0.35 of the opacity of a `selected` box.
5. THE Annotation_Layer SHALL keep every existing Bounding_Box_Wireframe and its existing colour for every Box_Role.
6. THE Annotation_Layer SHALL apply the Box_Role styling in one function that maps a Box_Role to a line weight and an opacity, so that the mapping is testable without a WebGL context.
7. WHILE the boxes toggle in the StageToolbar is off, THE Annotation_Layer SHALL hide all Bounding_Box_Wireframes as it does today.
8. THE Annotation_Layer SHALL assign the Box_Role `group` only to a Group_Box that is not selected, not a reference, not highlighted, not coloured and not a query match. A selected, reference, highlighted, coloured or matched Group_Box, such as a large box matched by a "find tables" query, SHALL keep the Box_Role `selected`, `reference` or `related` and its opacity.

### Requirement 9: Bounding box depth cue

**User Story:** As a demo user, I want boxes with a subtle depth cue, so that the splat shows through and I can judge depth.

#### Acceptance Criteria

1. THE Annotation_Layer SHALL render a translucent depth cue on each Bounding_Box_Wireframe, such that Bounding_Box_Wireframe edges behind splat content are drawn at a lower opacity than edges in front of splat content, or an equivalent per-role translucency.
2. THE Annotation_Layer SHALL keep the depth cue opacity low enough that the Gaussian splat remains visible through every Bounding_Box_Wireframe face region.
3. THE Annotation_Layer SHALL NOT render opaque filled faces for any Bounding_Box_Wireframe.
4. THE Annotation_Layer SHALL keep the existing invisible hitboxes used for picking unchanged.

### Requirement 10: Performance and motion preferences

**User Story:** As a demo user, I want the annotation pass to be cheap and to respect my motion settings, so that the viewer stays smooth.

#### Acceptance Criteria

1. WHEN the camera or the Laser_Segment set changes, THE Annotation_Layer SHALL run the Label_Layout_Engine once per rendered frame at most.
2. WHILE the camera matrix, the projection, the Laser_Segment list, the Catalogue_Label lookup and the viewer size are all unchanged since the previous overlay update, THE Annotation_Layer SHALL skip projection, layout and DOM writes and keep the previous label positions. The render loop may still call the overlay about every 100 ms while it is idle, so this unchanged-input check, not the render loop, is what keeps the idle pass cheap.
3. THE Annotation_Layer SHALL draw all Leader_Lines for the current Laser_Segments in one SVG element that holds one pooled line element per displaced label, and SHALL NOT create new label or leader elements on a frame for a key that already has one.
4. THE Annotation_Layer SHALL keep the Bounding_Box_Wireframes in no more than the existing merged draw calls plus one draw call per additional Box_Role.
5. THE Annotation_Layer SHALL reuse the DOM element of each Relationship_Label across frames, SHALL update its text only when the text changes, and SHALL cache text-width measurements per distinct text and font.
6. WHEN the Laser_Segment set is replaced or cleared, THE Annotation_Layer SHALL remove, or return to the element pool, the label and leader elements of every key no longer present. WHEN the Viewer unmounts, THE Annotation_Layer SHALL remove the overlay elements, cancel any pending animation frame and clear its caches.
7. THE Label_Layout_Engine SHALL complete a run for 40 Relationship_Labels in less than 5 ms, measured as the median of 20 runs. This CI-tolerant bound is what the automated timing check asserts, and the check is optional. A median under 2 ms on the development machine is the best-effort target and is not an acceptance gate.

### Requirement 11: Frontend-only scope

**User Story:** As a maintainer, I want the change confined to frontend annotation drawing, so that spatial reasoning and interactions are not affected.

#### Acceptance Criteria

1. THE Annotation_Layer SHALL leave all files under `backend/` unchanged, including `viewer_payload.py`.
2. THE Annotation_Layer SHALL leave the geometry calculations, selection logic, highlighting logic, camera interaction logic and Spark renderer integration unchanged in behaviour.
3. THE Annotation_Layer SHALL apply the source-to-viewer coordinate transform zero additional times, and SHALL use viewer-world coordinates for Connector_Midpoint and Anchor projection.
4. THE Label_Layout_Engine SHALL contain no spatial reasoning and SHALL position labels only in screen space from given anchors and sizes.
5. THE Annotation_Layer SHALL derive every Relationship_Label, Leader_Line and Connector from returned Spatial_Edge IDs and measurements and SHALL NOT draw a relation that the backend did not return.
6. THE Annotation_Layer SHALL keep TypeScript interfaces for the existing API response fields unchanged.

### Requirement 12: Regression tests and builds

**User Story:** As a maintainer, I want regression tests and passing builds, so that the layout behaviour stays verified.

#### Acceptance Criteria

1. THE Annotation_Layer SHALL include unit tests for the Label_Layout_Engine covering: no overlaps when Labels_Fit holds, identical-anchor separation, the 4 CSS pixel gap, determinism for identical inputs, stability under camera movements below 8 CSS pixels, previous-slot preference for movements of 8 CSS pixels or more, canvas clamping with the displaced flag decided after clamping, Leader_Line endpoints equal to the Anchor, the shelf fallback for crowded labels that still fit, and the overflow case of Requirement 1.5.
2. THE Annotation_Layer SHALL include property-based or randomised tests for the Label_Layout_Engine that use a seeded random generator and at least 100 generated cases per property. The generators for the no-overlap and minimum-gap properties SHALL produce only inputs for which Labels_Fit holds.
3. THE Annotation_Layer SHALL include tests in `queryViz.test.ts` for Relationship_Label text composition, including the missing Catalogue_Label fallback, the preserved metre-distance text, and the rule that one Relationship_Label exists per Laser_Segment for 1, 8, 9 and 40 edges.
4. THE Annotation_Layer SHALL include tests for the Box_Role to line weight and opacity mapping, covering the ordering required by Requirements 8.2, 8.3 and 8.4.
5. THE Annotation_Layer SHALL include a test that two Spatial_Edges with the same predicate and different targets produce two Relationship_Labels with different text and different keys.
6. THE Annotation_Layer SHALL include a test that calling `rebuildGroundTruthOverlay` still succeeds for the existing `viewerInput.explore.test.ts` cases.
7. WHEN the frontend verification is run, THE Annotation_Layer SHALL pass `tsc -b`, `vitest --run` and `npm run build` in the `frontend` directory with no errors.
8. THE Annotation_Layer SHALL include required jsdom tests for the annotation overlay covering: an empty segment list (lasers toggle off) leaving no label or leader elements, behind-camera hiding, constant label height equal to `RELATIONSHIP_LABEL_HEIGHT_PX` at different camera distances, label and leader colours, removal of stale elements, DOM order of leaders below labels, `pointer-events: none`, the unchanged-input check, labels that follow the camera without easing, slot-change easing with the leader staying attached to the label, and snapping under the Reduced_Motion_Preference.
9. THE Annotation_Layer SHALL include a test that a Group_Box which is highlighted, coloured or matched (the "find tables" case) keeps the Box_Role `related` and the `related` opacity, and that only an unmatched, unselected, non-reference Group_Box receives the Box_Role `group`.
10. THE Annotation_Layer SHALL include a test that duplicate Laser_Segment keys receive deterministic unique layout keys and that each duplicate still produces its own Relationship_Label.
