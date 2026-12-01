import { ApiError, fetchWithTimeout } from './http'

/** A failed download of a scene file from storage. A 403 usually means the signed link has expired. */
export class AssetError extends Error {
  readonly status: number | null
  constructor(message: string, status: number | null) {
    super(message)
    this.name = 'AssetError'
    this.status = status
  }
  get expired(): boolean {
    return this.status === 403
  }
}

const SETTLED_TTL_MS = 60_000
const cache = new Map<string, { promise: Promise<unknown>; settledAt: number | null }>()

/** Forget every cached download (call when leaving a scene so no data is held for the next one). */
export function clearAssetCache(): void {
  cache.clear()
}

/**
 * Download and parse one scene JSON file. The same URL is fetched once even when several loaders ask for it at the
 * same time (labels.json feeds both the annotations and the catalogue). The key is the full signed URL, so a
 * different scene, or a refreshed link, can never be served another scene's data. Failures are not cached.
 */
export function fetchAssetJson(url: string, label: string, signal?: AbortSignal): Promise<unknown> {
  const now = Date.now()
  const hit = cache.get(url)
  if (hit && (hit.settledAt === null || now - hit.settledAt < SETTLED_TTL_MS)) return hit.promise

  const entry: { promise: Promise<unknown>; settledAt: number | null } = {
    settledAt: null,
    promise: (async () => {
      let response: Response
      try {
        response = await fetchWithTimeout(url, { signal }, 30000)
      } catch (error) {
        if (error instanceof ApiError) throw new AssetError(`Unable to load ${label}: ${error.message}`, null)
        throw error
      }
      if (!response.ok) {
        const hint = response.status === 403 ? ' (the download link has expired)' : ''
        throw new AssetError(`Unable to load ${label} (HTTP ${response.status})${hint}.`, response.status)
      }
      try {
        return (await response.json()) as unknown
      } catch {
        throw new AssetError(`${label} is not valid JSON.`, null)
      }
    })(),
  }
  entry.promise.then(
    () => { entry.settledAt = Date.now() },
    () => { if (cache.get(url) === entry) cache.delete(url) },
  )
  cache.set(url, entry)
  return entry.promise
}