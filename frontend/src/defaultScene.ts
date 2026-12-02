import type { Anchor } from './anchors'

/** Opened for `#/`, and the id the fallback guard watches. */
export const DEFAULT_SCENE_ID = '0001_839920'

/**
 * Fixed opening/reset view for the Default_Scene.
 *
 * This view is already expressed in viewer space (X right, Y up, Z forward). It must be used
 * verbatim: no source-to-viewer transform and no `rotationX` is applied to it.
 */
export const DEFAULT_SCENE_VIEW: Anchor = {
  id: 'view',
  name: 'New view',
  position: [-0.15865, 1.6, 5.89227],
  target: [0.6385, 1.47196, 5.30222],
}

/**
 * The one place that decides which opening pose a scene gets. Both the initial camera placement
 * and Reset_View read this function, never the constant directly. Returns null for every scene
 * except the Default_Scene, which keeps its automatic framing.
 */
export function openingViewFor(sceneId: string): Anchor | null {
  return sceneId === DEFAULT_SCENE_ID ? DEFAULT_SCENE_VIEW : null
}
