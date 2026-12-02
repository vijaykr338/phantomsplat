import { describe, expect, it } from 'vitest'
import fc from 'fast-check'
import {
  clampSuggestionsHeight,
  readSuggestionsHeight,
  SUGGESTIONS_HEIGHT_DEFAULT,
  SUGGESTIONS_HEIGHT_MAX,
  SUGGESTIONS_HEIGHT_MIN,
  writeSuggestionsHeight,
} from './chatLayout'

const store = (initial?: string) => {
  const data = new Map<string, string>()
  if (initial !== undefined) data.set('phantomsplat.suggestionsHeight', initial)
  return {
    data,
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
  }
}

describe('clampSuggestionsHeight', () => {
  it('always lands inside [min, max] as a whole number', () => {
    fc.assert(
      fc.property(fc.double({ noNaN: true, min: -1e6, max: 1e6 }), (value) => {
        const result = clampSuggestionsHeight(value)
        expect(result).toBeGreaterThanOrEqual(SUGGESTIONS_HEIGHT_MIN)
        expect(result).toBeLessThanOrEqual(SUGGESTIONS_HEIGHT_MAX)
        expect(Number.isInteger(result)).toBe(true)
      }),
    )
  })
  it('keeps in-range values and falls back for non-finite ones', () => {
    expect(clampSuggestionsHeight(120)).toBe(120)
    expect(clampSuggestionsHeight(Number.NaN)).toBe(SUGGESTIONS_HEIGHT_DEFAULT)
    expect(clampSuggestionsHeight(Number.POSITIVE_INFINITY)).toBe(SUGGESTIONS_HEIGHT_DEFAULT)
  })
})

describe('suggestions height storage', () => {
  it('round-trips a written value', () => {
    const s = store()
    writeSuggestionsHeight(150, s)
    expect(readSuggestionsHeight(s)).toBe(150)
  })
  it('clamps what it stores and what it reads', () => {
    const s = store()
    writeSuggestionsHeight(9999, s)
    expect(s.data.get('phantomsplat.suggestionsHeight')).toBe(String(SUGGESTIONS_HEIGHT_MAX))
    expect(readSuggestionsHeight(store('1'))).toBe(SUGGESTIONS_HEIGHT_MIN)
  })
  it('uses the default for a missing, empty or malformed value', () => {
    for (const raw of [undefined, '', '   ', 'tall', 'NaN']) {
      expect(readSuggestionsHeight(store(raw))).toBe(SUGGESTIONS_HEIGHT_DEFAULT)
    }
  })
  it('survives storage that throws', () => {
    const broken = {
      getItem: () => { throw new Error('blocked') },
      setItem: () => { throw new Error('blocked') },
    }
    expect(readSuggestionsHeight(broken)).toBe(SUGGESTIONS_HEIGHT_DEFAULT)
    expect(() => writeSuggestionsHeight(100, broken)).not.toThrow()
  })
})