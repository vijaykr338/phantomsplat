# Requirements Document

## Introduction

This feature changes how the PhantomSplat frontend (`frontend/src`) opens and what it shows:

1. The site opens scene `0001_839920` directly. The scenes library moves from `#/` to `#/scenes`.
2. Scene `0001_839920` opens at a fixed camera view, and that same view is the target of "Reset view".
3. All demo markings and demo behaviour are removed from the frontend.
4. The Scene Explorer (left sidebar) can be collapsed to a slim rail, and the collapsed state persists across reloads.

Constraints that apply to every requirement: the Gaussian Splatting renderer (Spark `SplatMesh`) is unchanged, the backend contract is unchanged, and `tsc`, `vitest` and the production build continue to pass. The camera view for scene 0001 is already expressed in viewer space (X right, Y up, Z forward) and receives no source-to-viewer transform.

Current behaviour this feature replaces, as found in the code: `useSceneRoute.ts` treats `#/` as the library and `#/scene/<id>?demo=1` as demo mode. `Viewer.tsx` hides `DebugDrawer` when `demo` is set. `TopNav.tsx` shows "Reset demo" when `onResetDemo` is passed. `SceneLibrary.tsx` shows a "Demo scene" badge and a "Try the guided demo" section. `PhantomChat.tsx` labels its example questions "Demo questions" in demo mode. `useViewerEngine.ts` resets to `START_POSITION` / `START_TARGET` for every scene.

## Glossary

- **Frontend**: The React and TypeScript application under `frontend/src`.
- **Router**: The hash-based routing logic in `useSceneRoute.ts`, including `parseHash`, `sceneHash`, `open` and `openLibrary`.
- **Default_Scene**: The scene with id `0001_839920`.
- **Scene_Library**: The page rendered by `SceneLibrary.tsx` that lists available scenes.
- **Library_Route**: The hash `#/scenes`.
- **Scene_Route**: A hash of the form `#/scene/<id>` where `<id>` matches `SCENE_ID_PATTERN`.
- **Root_Route**: An empty hash, `#`, or `#/`.
- **Legacy_Demo_Link**: A Scene_Route carrying the query `?demo=1`.
- **Viewer**: The `Viewer.tsx` workspace that hosts the 3DGS scene, Scene_Explorer, PhantomChat and TopNav.
- **TopNav**: The top navigation component in `components/TopNav.tsx`.
- **PhantomChat**: The conversational query panel in `components/PhantomChat.tsx`.
- **Scene_Explorer**: The left sidebar (`.sidebar--left` in `Viewer.tsx`) containing the object explorer and the annotated-object explorer.
- **Explorer_Rail**: The slim collapsed form of the Scene_Explorer.
- **Explorer_Toggle**: The button that collapses the Scene_Explorer or expands it from the Explorer_Rail.
- **Explorer_Collapsed_State**: The boolean collapsed/expanded state of the Scene_Explorer, persisted in `window.localStorage`.
- **Default_View**: The camera anchor `{"id":"view","name":"New view","position":[-0.15865,1.6,5.89227],"target":[0.6385,1.47196,5.30222]}` in viewer space.
- **Reset_View**: The existing action that returns the camera to the scene overview, triggered by the TopNav reset control through `resetViewRef`.
- **Automatic_Framing**: The camera pose currently used for scenes other than the Default_Scene, which is `START_POSITION` and `START_TARGET` in `hooks/useViewerEngine.ts`.
- **Demo_Marking**: Any user-visible label, badge, section, button, mode, query parameter, prop, or style that identifies a guided demo, as enumerated in Requirement 4.
- **DebugDrawer**: The developer tools drawer in `components/DebugDrawer.tsx`.
- **Scene_List**: The response of the scenes API (`SceneList` in `api/scenesApi.ts`), whose entries carry an `id` and a `ready` flag.
- **Reduced_Motion_Preference**: The user's `prefers-reduced-motion: reduce` media setting.

## Requirements

### Requirement 1: Default scene on open

**User Story:** As a visitor, I want the site to open scene 0001 immediately, so that I land in the 3D scene without choosing from a library first.

#### Acceptance Criteria

1. WHEN the Frontend loads with a Root_Route, THE Router SHALL resolve the route to the Default_Scene.
2. WHEN the Router resolves a Root_Route to the Default_Scene, THE Frontend SHALL render the Viewer for the Default_Scene without rendering the Scene_Library.
3. WHEN the Frontend loads with the Library_Route, THE Router SHALL resolve the route to the Scene_Library.
4. WHEN the Frontend loads with a Scene_Route whose id matches `SCENE_ID_PATTERN`, THE Router SHALL resolve the route to that scene.
5. IF the hash is not a Root_Route, a Library_Route or a valid Scene_Route, THEN THE Router SHALL resolve the route to the Default_Scene.
6. IF a Scene_Route id is not percent-decodable or does not match `SCENE_ID_PATTERN`, THEN THE Router SHALL resolve the route to the Default_Scene.
7. WHEN the hash changes while the Frontend is open, THE Router SHALL re-resolve the route from the new hash.
8. THE Router SHALL expose a hash builder that returns `#/scenes` for the library and `#/scene/<encoded id>` for a scene, and `parseHash` applied to each built hash SHALL return the route that was built.

### Requirement 2: Return to the scenes page

**User Story:** As a user, I want to go back to the scenes page from any scene, so that I can open a different scene.

#### Acceptance Criteria

1. WHEN the user activates the TopNav "Scenes" button, THE Frontend SHALL set the hash to `#/scenes`.
2. WHEN `openLibrary` is called, THE Router SHALL set the hash to `#/scenes`.
3. WHEN the user activates the back control of the Viewer loading or error screen, THE Frontend SHALL set the hash to `#/scenes`.
4. WHEN the user opens a scene card in the Scene_Library, THE Frontend SHALL set the hash to `#/scene/<encoded id>` with no query string.
5. WHILE the Scene_Library is displayed, THE Frontend SHALL keep the "Last opened" badge on the card of the scene stored under `phantomsplat.lastScene`.
6. WHEN the hash changes from the Default_Scene route to the Library_Route, THE Frontend SHALL unmount the Viewer and render the Scene_Library.

### Requirement 3: Fallback when the default scene is unavailable

**User Story:** As a visitor, I want the site to recover when scene 0001 cannot be opened, so that I am never left on a blank or broken page.

#### Acceptance Criteria

1. IF the Scene_List loaded for the Root_Route contains no entry with the id of the Default_Scene, THEN THE Frontend SHALL replace the current route with the Library_Route.
2. IF the Scene_List entry for the Default_Scene has `ready` set to false, THEN THE Frontend SHALL replace the current route with the Library_Route.
3. IF the asset request for the Default_Scene fails with a non-retryable error (`canRetry` false in `useSceneAssets`), THEN THE Frontend SHALL replace the current route with the Library_Route.
4. IF the asset request for the Default_Scene fails with a retryable error, THEN THE Viewer SHALL show its existing error state with a retry control and a control that navigates to the Library_Route.
5. WHEN the Frontend replaces the route because the Default_Scene is unavailable, THE Frontend SHALL show a visible message on the Scene_Library stating that the default scene could not be opened.
6. WHEN the Frontend replaces the route with the Library_Route, THE Frontend SHALL replace the history entry so that the browser back button does not return to the unavailable Default_Scene.
7. IF the Scene_List request fails, THEN THE Frontend SHALL still render the Viewer for the Default_Scene and rely on the asset request outcome defined in criteria 3 and 4.
8. WHEN the route resolves to any scene, THE Frontend SHALL clear the Default_Scene-unavailable message state, so that the message shows only on the Scene_Library reached by the fallback and does not reappear when the user later returns to the Scene_Library after opening a scene.

### Requirement 4: Remove demo markings

**User Story:** As a product owner, I want every demo marking removed, so that the product presents itself as a single spatial intelligence workspace.

#### Acceptance Criteria

1. THE Scene_Library SHALL render no "Demo scene" badge (`scene-card__badge--demo`).
2. THE Scene_Library SHALL render no "Try the guided demo" section (`demo-hero`) and no "Start the demo" button.
3. THE TopNav SHALL render no "Reset demo" button and SHALL accept no `onResetDemo` prop.
4. THE Viewer SHALL define no `resetDemo` function and SHALL accept no `demo` prop.
5. THE Router SHALL return no `demo` field from `parseHash` or `useSceneRoute`, and `sceneHash` SHALL accept no demo argument.
6. THE Frontend SHALL contain no `?demo=1` marker in any built hash, link, or `open` call in non-test source.
7. THE Frontend SHALL contain no CSS rule whose selector begins with `.demo-hero` or equals `.scene-card__badge--demo`.
8. THE PhantomChat SHALL accept no `demo` prop and SHALL label its example questions group "Example questions" in every state.
9. THE PhantomChat SHALL keep rendering its example question chips.
10. THE Viewer SHALL render the DebugDrawer in every state.
11. THE Frontend SHALL keep the `demo_scene_id` field in the `SceneList` type in `api/scenesApi.ts` and SHALL NOT read that field in any UI component.
12. WHEN a Legacy_Demo_Link is loaded, THE Router SHALL open the scene named in the link with no demo behaviour and SHALL ignore the `demo` query parameter.
13. WHEN a Legacy_Demo_Link is loaded, THE Viewer SHALL render that scene with no demo badge, demo label or demo button.
14. THE Frontend SHALL contain no user-visible text, code comment, or documentation in `frontend/src` and `frontend/docs` that refers to a guided demo or demo mode, excluding test files (`*.test.ts` and `*.test.tsx`, which assert legacy-link handling and removal and so legitimately mention `?demo=1`, "Reset demo" and `.demo-hero`), the `demo_scene_id` field, and the internal test title "finds the splats of the demo table" in `engine/gaussianSupport.scene.test.ts`.

### Requirement 5: Default camera view for scene 0001

**User Story:** As a visitor, I want scene 0001 to open at a good camera view, so that the room is framed well on arrival.

#### Acceptance Criteria

1. WHEN the Viewer opens the Default_Scene, THE Viewer SHALL place the camera at position `[-0.15865, 1.6, 5.89227]` looking at target `[0.6385, 1.47196, 5.30222]`.
2. THE Frontend SHALL apply the Default_View in viewer space with no source-to-viewer transform and no rotation from the scene rotation setting.
3. WHEN the user activates Reset_View while the Default_Scene is open, THE Viewer SHALL move the camera to the Default_View position and target.
4. WHEN the user activates the return-to-overview action while the Default_Scene is open, THE Viewer SHALL move the camera to the Default_View position and target.
5. WHEN the Viewer opens a scene other than the Default_Scene, THE Viewer SHALL use the Automatic_Framing as the opening camera pose.
6. WHEN the user activates Reset_View while a scene other than the Default_Scene is open, THE Viewer SHALL return the camera to the Automatic_Framing.
7. THE Frontend SHALL define the Default_View once, as a named constant keyed by the Default_Scene id, and the opening view and Reset_View SHALL both read that constant.
8. WHEN the camera is set to the Default_View, THE Viewer SHALL derive yaw and pitch from the position and target so that the camera faces the target.
9. THE Frontend SHALL leave the existing `anchors` list in `anchors.ts` available to the saved views panel.

### Requirement 6: Collapsible Scene Explorer

**User Story:** As a user, I want to minimise the Scene Explorer, so that the 3D viewer gets more room.

#### Acceptance Criteria

1. THE Scene_Explorer SHALL render an Explorer_Toggle in its header.
2. WHEN the user activates the Explorer_Toggle while the Scene_Explorer is expanded, THE Viewer SHALL collapse the Scene_Explorer to the Explorer_Rail.
3. WHILE the Scene_Explorer is collapsed, THE Viewer SHALL render the Explorer_Rail with an Explorer_Toggle that expands the Scene_Explorer.
4. WHILE the Scene_Explorer is collapsed, THE Viewer SHALL set the width of the left grid column to the Explorer_Rail width, which SHALL be at most 48 px.
5. WHILE the Scene_Explorer is collapsed, THE Viewer SHALL widen the 3D stage to occupy the freed width.
6. WHEN the Scene_Explorer is collapsed or expanded, THE Viewer SHALL resize the renderer canvas to the new stage size so that the scene is not stretched.
7. WHEN the user activates the Explorer_Toggle on the Explorer_Rail, THE Viewer SHALL restore the Scene_Explorer to its expanded width.
8. WHEN the Scene_Explorer is collapsed, THE Viewer SHALL keep the selected object, highlights and PhantomChat conversation unchanged.
9. WHILE the Scene_Explorer is collapsed, THE Viewer SHALL keep selection and highlight state reachable through PhantomChat result chips and viewer clicks.

### Requirement 7: Persisted collapse state

**User Story:** As a user, I want my collapse choice remembered, so that the layout is the same after I reload the page.

#### Acceptance Criteria

1. WHEN the Explorer_Collapsed_State changes, THE Frontend SHALL write the new value to `window.localStorage` under a single key prefixed `phantomsplat.`.
2. WHEN the Viewer mounts, THE Frontend SHALL read the stored Explorer_Collapsed_State and apply it before the first paint of the Viewer layout.
3. IF no value is stored, THEN THE Frontend SHALL start with the Scene_Explorer expanded.
4. IF the stored value is not a recognised boolean value, THEN THE Frontend SHALL start with the Scene_Explorer expanded.
5. IF `window.localStorage` throws on read or write, THEN THE Frontend SHALL keep the in-memory Explorer_Collapsed_State working and continue without raising an error to the user.
6. THE Frontend SHALL apply one Explorer_Collapsed_State to every scene, so that switching scenes keeps the same collapsed or expanded layout.

### Requirement 8: Accessible collapse control

**User Story:** As a keyboard or assistive-technology user, I want the collapse control to be operable and announced, so that I can use it without a mouse.

#### Acceptance Criteria

1. THE Explorer_Toggle SHALL be a `button` element with `type="button"`.
2. THE Explorer_Toggle SHALL expose `aria-expanded` set to `true` while the Scene_Explorer is expanded and `false` while the Scene_Explorer is collapsed.
3. THE Explorer_Toggle SHALL expose an `aria-label` of "Collapse Scene Explorer" while expanded and "Expand Scene Explorer" while collapsed.
4. THE Explorer_Toggle SHALL expose `aria-controls` referencing the id of the Scene_Explorer content region.
5. WHEN the Explorer_Toggle is activated with the Enter key or the Space key, THE Viewer SHALL change the Explorer_Collapsed_State.
6. WHEN the Explorer_Collapsed_State changes by Explorer_Toggle activation, THE Viewer SHALL keep keyboard focus on the Explorer_Toggle that is rendered in the new state.
7. WHILE the Scene_Explorer is collapsed, THE Viewer SHALL remove the hidden Scene_Explorer content from the tab order and from the accessibility tree.
8. WHILE the Reduced_Motion_Preference is set, THE Viewer SHALL change the Scene_Explorer width with no transition.
9. WHILE the Reduced_Motion_Preference is not set, THE Viewer SHALL animate the Scene_Explorer width change for at most 250 ms.
10. THE Explorer_Toggle SHALL have a visible focus indicator and a pointer target of at least 32 px by 32 px.

### Requirement 9: Tests and quality gates

**User Story:** As a maintainer, I want the changes covered by tests and the existing quality gates, so that regressions are caught.

#### Acceptance Criteria

1. THE Frontend SHALL update `useSceneRoute.test.ts` to cover Root_Route, Library_Route, valid Scene_Route, invalid Scene_Route, Legacy_Demo_Link, and the `sceneHash` round trip, with no `demo` field in any expectation.
2. THE Frontend SHALL include a test showing that `parseHash` returns the same scene for `#/scene/0001_839920` and `#/scene/0001_839920?demo=1`.
3. THE Frontend SHALL include a test showing that `openLibrary` sets `window.location.hash` to `#/scenes`.
4. THE Frontend SHALL include tests for reading and writing the Explorer_Collapsed_State, covering an empty store, a stored true, a stored false, an unrecognised value, and a throwing `localStorage`.
5. THE Frontend SHALL include a test of the Explorer_Toggle showing the `aria-expanded` and `aria-label` values in both states.
6. THE Frontend SHALL include a test showing that the Default_View is selected for the Default_Scene id and the Automatic_Framing is selected for any other scene id.
7. WHEN `tsc` runs on the Frontend, THE Frontend SHALL complete with zero type errors.
8. WHEN `vitest --run` runs on the Frontend, THE Frontend SHALL complete with zero failing tests.
9. WHEN the production build runs on the Frontend, THE Frontend SHALL complete without errors.
10. THE Frontend SHALL leave the Gaussian Splatting renderer integration and the backend API contract unchanged.
