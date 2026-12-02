// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import * as fc from 'fast-check'
import { SCENE_ID_PATTERN } from './api/scenesApi'
import { DEFAULT_SCENE_ID } from './defaultScene'
import { libraryHash, parseHash, sceneHash, useSceneRoute } from './useSceneRoute'

const ID_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-'

/** Ids matching SCENE_ID_PATTERN: 1 to 64 characters from [A-Za-z0-9_-]. */
const sceneIdArb = fc.string({ unit: fc.constantFrom(...ID_CHARS), minLength: 1, maxLength: 64 })

/** No query string, the legacy demo flags, and arbitrary text after a '?'. */
const queryArb = fc.oneof(
  fc.constant(''),
  fc.constant('?demo=1'),
  fc.constant('?demo=0'),
  fc.string().map((text) => `?${text}`),
)

/** Independent restatement of "well-formed" from the design, used only to filter generated hashes. */
function isWellFormed(hash: string): boolean {
  const path = hash.split('?')[0]
  if (path === libraryHash()) return true
  const match = path.match(/^#\/scene\/([^/?#]+)$/)
  if (!match) return false
  try {
    return SCENE_ID_PATTERN.test(decodeURIComponent(match[1]))
  } catch {
    return false
  }
}

function isRootPath(hash: string): boolean {
  const path = hash.split('?')[0]
  return path === '' || path === '#' || path === '#/'
}

/** Arbitrary strings plus strings biased toward the route prefixes, so the fallback branches get real coverage. */
const arbitraryHashArb = fc
  .oneof(
    fc.string(),
    fc.string().map((text) => `#/scene/${text}`),
    fc.string().map((text) => `#/scenes${text}`),
    fc.constantFrom('', '#', '#/').chain((root) => queryArb.map((query) => `${root}${query}`)),
  )
  .filter((hash) => !isWellFormed(hash))

describe('parseHash properties', () => {
  // Feature: default-scene-and-explorer-collapse, Property 1: Scene and library hash round trip
  it('round-trips every valid scene id through sceneHash and the library hash through parseHash', () => {
    /** **Validates: Requirements 1.3, 1.4, 1.8** */
    fc.assert(
      fc.property(sceneIdArb, (id) => {
        expect(parseHash(sceneHash(id))).toEqual({ sceneId: id, isRootRoute: false })
      }),
    )
    expect(parseHash(libraryHash())).toEqual({ sceneId: null, isRootRoute: false })
  })

  // Feature: default-scene-and-explorer-collapse, Property 2: Fallback totality
  it('resolves every hash that is not a well-formed library or scene hash to the default scene', () => {
    /** **Validates: Requirements 1.1, 1.5, 1.6** */
    fc.assert(
      fc.property(arbitraryHashArb, (hash) => {
        expect(parseHash(hash)).toEqual({ sceneId: DEFAULT_SCENE_ID, isRootRoute: isRootPath(hash) })
      }),
    )
  })

  // Feature: default-scene-and-explorer-collapse, Property 3: Query strings never change the resolved route
  it('ignores any query string appended to a scene hash', () => {
    /** **Validates: Requirements 4.6, 4.12** */
    fc.assert(
      fc.property(sceneIdArb, queryArb, (id, query) => {
        expect(parseHash(`${sceneHash(id)}${query}`)).toEqual(parseHash(sceneHash(id)))
      }),
    )
  })
})

describe('parseHash examples', () => {
  it.each(['', '#', '#/'])('resolves the Root_Route %j to the default scene', (hash) => {
    /** **Validates: Requirements 1.2** */
    expect(parseHash(hash)).toEqual({ sceneId: DEFAULT_SCENE_ID, isRootRoute: true })
  })

  it.each([
    ['dot segments', '#/scene/..'],
    ['an encoded slash', '#/scene/a%2Fb'],
    ['an encoded space', '#/scene/a%20b'],
    ['a literal space', '#/scene/a b'],
    ['a 65-character id', `#/scene/${'a'.repeat(65)}`],
    ['malformed percent-encoding', '#/scene/%E0%A4%A'],
    ['a lone percent sign', '#/scene/%'],
  ])('resolves an invalid scene id (%s) to the default scene', (_name, hash) => {
    /** **Validates: Requirements 1.6** */
    expect(parseHash(hash)).toEqual({ sceneId: DEFAULT_SCENE_ID, isRootRoute: false })
  })

  it('accepts a 64-character id', () => {
    const id = 'a'.repeat(64)
    expect(parseHash(sceneHash(id))).toEqual({ sceneId: id, isRootRoute: false })
  })
})

describe('useSceneRoute hook', () => {
  type RouteApi = ReturnType<typeof useSceneRoute>
  let container: HTMLElement
  let root: Root
  let api: RouteApi

  function Probe() {
    api = useSceneRoute()
    return null
  }

  function resetLocation() {
    window.history.replaceState(null, '', '/')
    window.localStorage.clear()
  }

  beforeEach(() => {
    ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
    resetLocation()
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
  })

  afterEach(() => {
    act(() => root.unmount())
    container.remove()
    resetLocation()
  })

  function mount() {
    act(() => root.render(createElement(Probe)))
  }

  /** Sets the hash, then dispatches `hashchange` ourselves so the test does not depend on jsdom's async event. */
  function navigate(hash: string) {
    act(() => {
      window.history.replaceState(null, '', `/${hash}`)
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
  }

  it('resolves the initial Root_Route to the default scene', () => {
    /** **Validates: Requirements 1.2** */
    mount()
    expect(api.sceneId).toBe(DEFAULT_SCENE_ID)
    expect(api.isRootRoute).toBe(true)
  })

  it('openLibrary sets the hash to #/scenes', () => {
    /** **Validates: Requirements 2.2** */
    mount()
    act(() => api.openLibrary())
    expect(window.location.hash).toBe('#/scenes')
  })

  it('open(id) sets a scene hash with no query string', () => {
    /** **Validates: Requirements 2.4** */
    mount()
    act(() => api.open('0002_839955'))
    expect(window.location.hash).toBe('#/scene/0002_839955')
    expect(window.location.hash).not.toContain('?')
    expect(window.location.search).toBe('')
  })

  it('re-resolves the route when a hashchange event fires', () => {
    /** **Validates: Requirements 1.7** */
    mount()
    expect(api.sceneId).toBe(DEFAULT_SCENE_ID)

    navigate('#/scenes')
    expect(api.sceneId).toBeNull()
    expect(api.isRootRoute).toBe(false)

    navigate(sceneHash('0003_839989'))
    expect(api.sceneId).toBe('0003_839989')

    navigate('#/scene/..')
    expect(api.sceneId).toBe(DEFAULT_SCENE_ID)
    expect(api.isRootRoute).toBe(false)
  })

  it('replaceLibrary keeps history.length, sets #/scenes and updates the route', () => {
    /** **Validates: Requirements 3.6, 9.3** */
    mount()
    const lengthBefore = window.history.length
    act(() => api.replaceLibrary())
    expect(window.history.length).toBe(lengthBefore)
    expect(window.location.hash).toBe('#/scenes')
    expect(api.sceneId).toBeNull()
  })
})
