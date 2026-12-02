import { useEffect, useRef } from 'react'
import { fetchScenes, type SceneList } from '../api/scenesApi'
import type { AssetsPhase } from './useSceneAssets'

/** True only when the list has an entry with this id and that entry is ready to open. */
export function isDefaultSceneAvailable(list: Pick<SceneList, 'scenes'>, sceneId: string): boolean {
  return list.scenes.some((scene) => scene.id === sceneId && scene.ready === true)
}

export interface DefaultSceneGuardOptions {
  /** True when the route resolved to the Default_Scene. */
  enabled: boolean
  /** True only for the Root_Route; the Scene_List pre-check runs for no other route. */
  isRootRoute: boolean
  sceneId: string
  assetsPhase: AssetsPhase
  assetsCanRetry: boolean
  onUnavailable: () => void
}

/**
 * Sends the user to the library when the default scene cannot be opened. Two independent checks:
 * a one-time Scene_List check on the Root_Route, and a watch for a non-retryable asset failure.
 * A failed Scene_List request is ignored; the asset outcome decides in that case.
 */
export function useDefaultSceneGuard({
  enabled,
  isRootRoute,
  sceneId,
  assetsPhase,
  assetsCanRetry,
  onUnavailable,
}: DefaultSceneGuardOptions): void {
  // Latest callback, so a new function identity from the parent never re-runs the effects.
  const onUnavailableRef = useRef(onUnavailable)
  useEffect(() => {
    onUnavailableRef.current = onUnavailable
  }, [onUnavailable])

  // Scene id for which the callback already fired, so both checks together notify at most once.
  const notifiedFor = useRef<string | null>(null)
  const notify = (id: string) => {
    if (notifiedFor.current === id) return
    notifiedFor.current = id
    onUnavailableRef.current()
  }

  useEffect(() => {
    if (!enabled || !isRootRoute) return
    const controller = new AbortController()
    fetchScenes(controller.signal)
      .then((list) => {
        if (controller.signal.aborted) return
        if (!isDefaultSceneAvailable(list, sceneId)) notify(sceneId)
      })
      .catch(() => {
        // The asset request decides when the list cannot be loaded.
      })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- notify only touches refs
  }, [enabled, isRootRoute, sceneId])

  useEffect(() => {
    if (!enabled) return
    if (assetsPhase === 'error' && !assetsCanRetry) notify(sceneId)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- notify only touches refs
  }, [enabled, sceneId, assetsPhase, assetsCanRetry])
}
