import { describe, expect, it } from 'vitest'
import * as fc from 'fast-check'
import {
  readExplorerCollapsed,
  writeExplorerCollapsed,
  type ReadableStorage,
  type WritableStorage,
} from './explorerCollapse'

const KEY = 'phantomsplat.explorerCollapsed'

/** A minimal in-memory storage double. */
function fakeStorage(initial: Record<string, string> = {}) {
  const data = new Map<string, string>(Object.entries(initial))
  return {
    data,
    getItem: (key: string): string | null => (data.has(key) ? (data.get(key) as string) : null),
    setItem: (key: string, value: string): void => {
      data.set(key, value)
    },
  }
}

const throwingReader: ReadableStorage = {
  getItem: () => {
    throw new Error('storage blocked')
  },
}

const throwingWriter: WritableStorage = {
  setItem: () => {
    throw new Error('quota exceeded')
  },
}

describe('explorerCollapse persistence', () => {
  // Feature: default-scene-and-explorer-collapse, Property 7: Collapse-state persistence is total and defaults safely
  // **Validates: Requirements 7.1, 7.3, 7.4, 7.5, 9.4**
  it('reads back whatever was written to the same storage', () => {
    fc.assert(
      fc.property(fc.boolean(), (value) => {
        const storage = fakeStorage()
        writeExplorerCollapsed(value, storage)
        expect(readExplorerCollapsed(storage)).toBe(value)
      }),
    )
  })

  it('the last write wins across a sequence of writes', () => {
    fc.assert(
      fc.property(fc.array(fc.boolean(), { minLength: 1 }), (values) => {
        const storage = fakeStorage()
        for (const value of values) writeExplorerCollapsed(value, storage)
        expect(readExplorerCollapsed(storage)).toBe(values[values.length - 1])
      }),
    )
  })

  it('reads false for any stored string other than "true"', () => {
    fc.assert(
      fc.property(
        fc.string().filter((raw) => raw !== 'true'),
        (raw) => {
          expect(readExplorerCollapsed(fakeStorage({ [KEY]: raw }))).toBe(false)
        },
      ),
    )
  })

  it('does not throw when setItem throws', () => {
    fc.assert(
      fc.property(fc.boolean(), (value) => {
        expect(() => writeExplorerCollapsed(value, throwingWriter)).not.toThrow()
      }),
    )
  })

  describe('examples', () => {
    it('reads false from an empty store', () => {
      expect(readExplorerCollapsed(fakeStorage())).toBe(false)
    })

    it('reads true when "true" is stored', () => {
      expect(readExplorerCollapsed(fakeStorage({ [KEY]: 'true' }))).toBe(true)
    })

    it('reads false when "false" is stored', () => {
      expect(readExplorerCollapsed(fakeStorage({ [KEY]: 'false' }))).toBe(false)
    })

    it.each(['1', 'yes', '', 'TRUE', 'True', ' true', 'true '])(
      'reads false for the unrecognised value %j',
      (raw) => {
        expect(readExplorerCollapsed(fakeStorage({ [KEY]: raw }))).toBe(false)
      },
    )

    it('reads false when getItem throws', () => {
      expect(readExplorerCollapsed(throwingReader)).toBe(false)
    })

    it('does not throw when setItem throws', () => {
      expect(() => writeExplorerCollapsed(true, throwingWriter)).not.toThrow()
      expect(() => writeExplorerCollapsed(false, throwingWriter)).not.toThrow()
    })

    it('stores the value as the string "true" or "false" under the documented key', () => {
      const storage = fakeStorage()
      writeExplorerCollapsed(true, storage)
      expect(storage.data.get(KEY)).toBe('true')
      writeExplorerCollapsed(false, storage)
      expect(storage.data.get(KEY)).toBe('false')
    })
  })
})
