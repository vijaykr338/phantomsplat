import { requestJson } from './http'

/** Matches `SceneListItem` in backend/app/models.py. */
export interface SceneInfo {
  id: string
  label: string
  ready: boolean
  files: Record<string, number>
  ply_size_bytes: number | null
  preview_url: string | null
}

/** Matches `SceneListResponse`. */
export interface SceneList {
  storage: 'local' | 'b2'
  demo_scene_id: string | null
  scenes: SceneInfo[]
  preview_expires_in: number | null
}

/** Matches `SceneAssetsResponse`. URLs expire (`expires_in` seconds); fetch them again when they do. */
export interface SceneAssets {
  scene_id: string
  local: boolean
  urls: { ply: string; labels: string; structure: string; occupancy_json?: string; occupancy_png?: string }
  sizes: Record<string, number>
  expires_at: number | null
  expires_in: number | null
}

/** Matches `SceneSummaryResponse`. */
export interface SceneSummary {
  scene_id: string
  object_count: number
  top_labels: { label: string; count: number }[]
}

export const SCENE_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/

export function fetchScenes(signal?: AbortSignal): Promise<SceneList> {
  return requestJson<SceneList>('/api/scenes', { signal, timeoutMs: 20000 })
}

export function fetchSceneAssets(sceneId: string, signal?: AbortSignal): Promise<SceneAssets> {
  return requestJson<SceneAssets>(`/api/scenes/${encodeURIComponent(sceneId)}/assets`, { signal, timeoutMs: 20000 })
}

export function fetchSceneSummary(sceneId: string, signal?: AbortSignal): Promise<SceneSummary> {
  return requestJson<SceneSummary>(`/api/scenes/${encodeURIComponent(sceneId)}/summary`, { signal, timeoutMs: 30000 })
}

/** When the signed links stop working, in epoch milliseconds (null for local files, which never expire). */
export function assetsExpireAtMs(assets: SceneAssets): number | null {
  return assets.expires_at === null ? null : assets.expires_at * 1000
}