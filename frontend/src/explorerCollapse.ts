/** Persisted collapsed/expanded state of the Scene Explorer sidebar. One value applies to every scene. */

const KEY = 'phantomsplat.explorerCollapsed'

/** The slice of the Web Storage API these helpers use, so tests can pass plain fakes. */
export type ReadableStorage = { getItem(key: string): string | null }
export type WritableStorage = { setItem(key: string, value: string): void }

/**
 * Resolves the default storage lazily. Reading `window.localStorage` itself can throw (blocked
 * cookies, sandboxed iframes), so it must happen inside the callers' try blocks rather than in a
 * default parameter initialiser.
 */
function defaultStorage(): Storage {
  return window.localStorage
}

/** Only the exact string "true" means collapsed. A missing key, any other value, or a storage
 *  error all resolve to expanded (false). */
export function readExplorerCollapsed(storage?: ReadableStorage): boolean {
  try {
    return (storage ?? defaultStorage()).getItem(KEY) === 'true'
  } catch {
    return false
  }
}

/** Stores the value as "true" or "false". A storage error is ignored: the in-memory state still
 *  works for the session. */
export function writeExplorerCollapsed(value: boolean, storage?: WritableStorage): void {
  try {
    ;(storage ?? defaultStorage()).setItem(KEY, String(value))
  } catch {
    // Private mode, blocked storage or a full quota.
  }
}
