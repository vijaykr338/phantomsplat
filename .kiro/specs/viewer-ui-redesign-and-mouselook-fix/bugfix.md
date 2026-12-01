# Bugfix Requirements Document

## Introduction

The 3DGS viewer has two mouse-look defects and several UI defects. Mouse look (drag to rotate the camera) stops working after the user interacts with the Phantom Chat panel, and again after the user clicks an object in the scene. The "Scene Library / Choose a 3DGS file" panel is unwanted and must be removed. The Scene Explorer panel clips its text and overlaps neighbouring panels. More broadly, the floating panels (header, Scene Explorer, settings/debug, Object Inspector, Phantom Chat, controls guide, Reset view) overlap each other and the 3D labels are cluttered. The user has asked for the styling to be rebuilt from scratch as a clean, modern, non-overlapping layout, while keeping all existing functionality: chat, object inspector, focus, debug tools, ground-truth overlay, log view, export catalogue and controls guide.

## Bug Analysis

### Current Behavior (Defect)

1.1 WHEN the user has interacted with the Phantom Chat panel (for example by clicking or typing in its input) and then drags on the 3D scene THEN the system does not rotate the camera, because input focus stays with the chat and mouse look is not restored.

1.2 WHEN the user has interacted with the Phantom Chat panel and then presses movement keys (W, A, S, D, Q, E, arrows, Shift) after returning to the scene THEN the system does not move the camera, because the focused chat input keeps capturing keyboard input.

1.3 WHEN the user clicks an object in the scene (selecting it, for example a ground-truth box or a marker) THEN the system selects the object but does not start a camera drag for that press, so mouse look does not work from that point.

1.4 WHEN an object has been selected, whether by clicking in the scene or from a list, and the user drags on the 3D scene THEN the system does not rotate the camera and mouse look stays unresponsive until the page is reloaded or the selection is cleared.

1.5 WHEN the viewer is shown THEN the system displays a "Scene Library" panel with the "Choose a 3DGS file" heading, an asset count and a "+" button, which overlaps the "PhantomSplat" header and the status line.

1.6 WHEN the Scene Explorer lists objects (for example "door x 3, window x 5, chair x 44") THEN the system cuts off the list text at the bottom of the panel, and the panel overlaps other panels instead of scrolling or resizing inside its own bounds.

1.7 WHEN the viewer is shown THEN the system renders the header, Scene Explorer, settings/debug panel, Object Inspector, Phantom Chat, controls guide and Reset view button as floating panels that overlap each other, with cluttered 3D labels and a status line that renders as "connectedready" with no separation between its parts.

### Expected Behavior (Correct)

2.1 WHEN the user has interacted with the Phantom Chat panel and then presses the pointer on the 3D scene THEN the system SHALL release input focus from the chat, return pointer and keyboard control to the viewer, and rotate the camera as the user drags.

2.2 WHEN the user has interacted with the Phantom Chat panel and then returns to the scene THEN the system SHALL accept movement keys for camera movement, and SHALL NOT leave any movement key stuck as pressed after the chat is focused or blurred.

2.3 WHEN the user presses the pointer on an object in the scene THEN the system SHALL select the object and SHALL also start the camera drag for the same press, so the user can keep dragging to look around.

2.4 WHEN an object is selected, by any means, and the user drags on the 3D scene THEN the system SHALL rotate the camera with mouse look, without requiring the selection to be cleared or the page to be reloaded.

2.5 WHEN the viewer is shown THEN the system SHALL NOT render the "Scene Library / Choose a 3DGS file" panel, its asset count, or its "+" toggle, and the "PhantomSplat" header and status line SHALL display without that panel.

2.6 WHEN the Scene Explorer lists objects THEN the system SHALL show every entry's full text without clipping, and SHALL keep the list inside the panel's own bounds, with scrolling for overflow and no overlap with other panels.

2.7 WHEN the viewer is shown at common desktop viewport sizes THEN the system SHALL present a freshly styled, modern layout, with styling written from scratch for the whole UI, in which the header, Scene Explorer, settings/debug controls, Object Inspector, Phantom Chat, controls guide and Reset view button each occupy their own region without overlapping one another. The status line SHALL show its parts separated and readable, and 3D labels SHALL be uncluttered and legible.

### Unchanged Behavior (Regression Prevention)

3.1 WHEN the user drags on the 3D scene without having interacted with the chat or selected an object THEN the system SHALL CONTINUE TO rotate the camera with mouse look.

3.2 WHEN the user presses W, A, S, D, Q, E, the arrow keys or Shift while the scene has input focus THEN the system SHALL CONTINUE TO move the camera as before, and the scroll wheel SHALL CONTINUE TO move the camera forward and back.

3.3 WHEN the user types in the chat input or in any other text field THEN the system SHALL CONTINUE TO receive the typed characters without triggering camera movement. Enter SHALL CONTINUE TO submit and Shift+Enter SHALL CONTINUE TO insert a newline.

3.4 WHEN the user sends a question in Phantom Chat or picks a suggestion chip THEN the system SHALL CONTINUE TO show the chat history, send the query and display the answer.

3.5 WHEN the user selects an object THEN the system SHALL CONTINUE TO show its details in the Object Inspector (ID, dimensions, centre, room), and the Focus and Clear actions SHALL CONTINUE TO fly the camera to the object and clear the selection.

3.6 WHEN the user picks an entry in the Scene Explorer or ground-truth list THEN the system SHALL CONTINUE TO select that object and fly the camera to it.

3.7 WHEN the user uses the debug tools, including the Debug tools toggle, "Log this view", "Export processed catalogue", the registration toolbar and the ground-truth overlay, THEN the system SHALL CONTINUE TO perform the same actions as before.

3.8 WHEN the user presses Reset view THEN the system SHALL CONTINUE TO return the camera to its start position and orientation.

3.9 WHEN the viewer loads THEN the system SHALL CONTINUE TO load and render the default 3DGS scene, show its loading status, and show the controls guide (Drag: look, WASD move, Q/E down/up, Scroll: forward/back, Shift: fast).

3.10 WHEN the viewer is shown THEN the system SHALL CONTINUE TO use a dark theme with a purple accent.
