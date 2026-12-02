/** Height of the example-questions area in PhantomChat. The user drags it taller or shorter; one value applies to every scene. */

const KEY = 'phantomsplat.suggestionsHeight'

export const SUGGESTIONS_HEIGHT_DEFAULT = 76
export const SUGGESTIONS_HEIGHT_MIN = 36
export const SUGGESTIONS_HEIGHT_MAX = 260
/** Pixels moved by one arrow-key press on the resize handle. */
export const SUGGESTIONS_HEIGHT_STEP = 16

export type ReadableStorage = { getItem(key: string): string | null }
export type WritableStorage = { setItem(key: string, value: string): void }

function defaultStorage(): Storage {
  return window.localStorage
}

/** Rounds to a whole pixel and keeps the value inside [min, max]. A non-finite value gives the default. */
export function clampSuggestionsHeight(value: number): number {
  if (!Number.isFinite(value)) return SUGGESTIONS_HEIGHT_DEFAULT
  return Math.min(SUGGESTIONS_HEIGHT_MAX, Math.max(SUGGESTIONS_HEIGHT_MIN, Math.round(value)))
}

/** The stored height, clamped. A missing, malformed or unreadable value gives the default. */
export function readSuggestionsHeight(storage?: ReadableStorage): number {
  try {
    const raw = (storage ?? defaultStorage()).getItem(KEY)
    if (raw === null || raw.trim() === '') return SUGGESTIONS_HEIGHT_DEFAULT
    const parsed = Number(raw)
    return Number.isFinite(parsed) ? clampSuggestionsHeight(parsed) : SUGGESTIONS_HEIGHT_DEFAULT
  } catch {
    return SUGGESTIONS_HEIGHT_DEFAULT
  }
}

/** Stores the clamped height. A storage error is ignored: the in-memory value still works for the session. */
export function writeSuggestionsHeight(value: number, storage?: WritableStorage): void {
  try {
    ;(storage ?? defaultStorage()).setItem(KEY, String(clampSuggestionsHeight(value)))
  } catch {
    // Private mode, blocked storage or a full quota.
  }
}
