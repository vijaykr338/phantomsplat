import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, describeApiError, isTransient, waitForBackend, withRetry, type BackendWaitProgress } from '../api/http'
import { assetsExpireAtMs, fetchSceneAssets, type SceneAssets } from '../api/scenesApi'

export type AssetsPhase = 'backend' | 'assets' | 'ready' | 'error'

export interface SceneAssetsState {
  phase: AssetsPhase
  assets: SceneAssets | null
  /** While waiting for the backend: which try this is, so the screen can say "waking up". */
  wait: BackendWaitProgress | null
  error: string | null
  /** Which stage failed, so the loading screen marks the right step. */
  failedAt: 'backend' | 'assets' | null
  /** False when trying again cannot help (the scene does not exist, or it is missing files). */
  canRetry: boolean
}

const REFRESH_MARGIN_MS = 60_000

function explain(error: unknown): { message: string; canRetry: boolean } {
  if (error instanceof ApiError && error.status === 404) return { message: 'This scene was not found.', canRetry: false }
  if (error instanceof ApiError && error.status === 409) return { message: describeApiError(error), canRetry: false }
  if (error instanceof ApiError && error.status === 400) return { message: 'This is not a valid scene link.', canRetry: false }
  return { message: describeApiError(error), canRetry: true }
}

/**
 * Steps 1 and 2 of loading a scene: wake and reach the backend, then ask it for short-lived download links. The big
 * splat is not fetched here; it goes straight from storage to the viewer. `ensureFresh` returns links that are still
 * valid, fetching new ones when they are about to expire, so a long session never trips over a dead link.
 */
export function useSceneAssets(sceneId: string) {
  const [state, setState] = useState<SceneAssetsState>({ phase: 'backend', assets: null, wait: null, error: null, failedAt: null, canRetry: true })
  const [attempt, setAttempt] = useState(0)
  const assetsRef = useRef<SceneAssets | null>(null)
  const inflight = useRef<Promise<SceneAssets> | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    assetsRef.current = null
    inflight.current = null
    const run = async () => {
      let stage: 'backend' | 'assets' = 'backend'
      try {
        setState({ phase: 'backend', assets: null, wait: null, error: null, failedAt: null, canRetry: true })
        await waitForBackend({
          signal: controller.signal,
          onProgress: (wait) => setState((current) => (current.phase === 'backend' ? { ...current, wait } : current)),
        })
        stage = 'assets'
        setState((current) => ({ ...current, phase: 'assets', wait: null }))
        const assets = await withRetry(() => fetchSceneAssets(sceneId, controller.signal), {
          attempts: 3,
          baseDelayMs: 1000,
          maxDelayMs: 4000,
          signal: controller.signal,
          shouldRetry: isTransient,
        })
        assetsRef.current = assets
        setState({ phase: 'ready', assets, wait: null, error: null, failedAt: null, canRetry: true })
      } catch (error) {
        if (controller.signal.aborted) return
        const { message, canRetry } = explain(error)
        setState({ phase: 'error', assets: null, wait: null, error: message, failedAt: stage, canRetry })
      }
    }
    void run()
    return () => controller.abort()
  }, [sceneId, attempt])

  const retry = useCallback(() => setAttempt((value) => value + 1), [])

  /** Links valid for at least another minute; fetches new ones when they are close to expiring or `force` is set. */
  const ensureFresh = useCallback(
    async (force = false): Promise<SceneAssets> => {
      const current = assetsRef.current
      const expiresAt = current ? assetsExpireAtMs(current) : null
      const stale = expiresAt !== null && expiresAt - Date.now() < REFRESH_MARGIN_MS
      if (current && !force && !stale) return current
      if (!inflight.current) {
        inflight.current = withRetry(() => fetchSceneAssets(sceneId), { attempts: 3, baseDelayMs: 1000, maxDelayMs: 4000 })
          .then((fresh) => {
            assetsRef.current = fresh
            setState((value) => (value.phase === 'ready' ? { ...value, assets: fresh } : value))
            return fresh
          })
          .finally(() => {
            inflight.current = null
          })
      }
      return inflight.current
    },
    [sceneId],
  )

  return { ...state, retry, ensureFresh }
}