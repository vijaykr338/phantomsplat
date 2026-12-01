import { fetchSceneSummary, type SceneSummary } from './api/scenesApi'

const cache = new Map<string, Promise<SceneSummary | null>>()
const MAX_PARALLEL = 2
let running = 0
const waiting: Array<() => void> = []

/** A small queue, so opening the library does not fire a request per scene all at once. */
async function limited<T>(work: () => Promise<T>): Promise<T> {
  if (running >= MAX_PARALLEL) await new Promise<void>((resolve) => waiting.push(resolve))
  running += 1
  try {
    return await work()
  } finally {
    running -= 1
    waiting.shift()?.()
  }
}

/**
 * Object count and common labels for a scene card, computed by the backend from that scene's labels.json. Cached per
 * scene id for the session (the data of one scene never applies to another). A failure resolves null and is not
 * cached, so the card simply shows no counts and a later visit tries again.
 */
export function loadSceneSummary(sceneId: string): Promise<SceneSummary | null> {
  let pending = cache.get(sceneId)
  if (!pending) {
    pending = limited(() => fetchSceneSummary(sceneId)).catch(() => {
      cache.delete(sceneId)
      return null
    })
    cache.set(sceneId, pending)
  }
  return pending
}