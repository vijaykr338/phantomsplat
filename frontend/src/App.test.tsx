// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { DEFAULT_SCENE_ID } from './defaultScene'

// Latest props handed to the mocked children, so tests can read them and invoke their callbacks.
const mocks = vi.hoisted(() => ({
  viewerProps: null as null | {
    sceneId: string
    guardDefaultScene: boolean
    isRootRoute: boolean
    onOpenLibrary: () => void
    onDefaultSceneUnavailable: () => void
  },
  libraryProps: null as null | {
    lastSceneId: string | null
    onOpen: (sceneId: string) => void
    defaultUnavailable?: boolean
  },
}))

vi.mock('./Viewer', () => ({
  Viewer: (props: NonNullable<typeof mocks.viewerProps>) => {
    mocks.viewerProps = props
    return <div data-testid="viewer" data-scene-id={props.sceneId} />
  },
}))

vi.mock('./components/SceneLibrary', () => ({
  SceneLibrary: (props: NonNullable<typeof mocks.libraryProps>) => {
    mocks.libraryProps = props
    return <div data-testid="library" data-default-unavailable={String(props.defaultUnavailable)} />
  },
}))

describe('App routing and default-scene fallback', () => {
  let container: HTMLElement
  let root: Root

  function resetLocation() {
    window.history.replaceState(null, '', '/')
    window.localStorage.clear()
  }

  beforeEach(() => {
    ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
    resetLocation()
    mocks.viewerProps = null
    mocks.libraryProps = null
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
  })

  afterEach(() => {
    act(() => root.unmount())
    container.remove()
    resetLocation()
  })

  const viewer = () => container.querySelector('[data-testid="viewer"]')
  const library = () => container.querySelector('[data-testid="library"]')
  const flag = () => library()?.getAttribute('data-default-unavailable')

  function mount() {
    act(() => root.render(createElement(App)))
  }

  /** Sets the hash, then dispatches `hashchange` ourselves so the test does not depend on jsdom's async event. */
  function navigate(hash: string) {
    act(() => {
      window.history.replaceState(null, '', `/${hash}`)
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
  }

  /** Simulates the library calling `onOpen`, which sets the hash, then delivers the resulting `hashchange`. */
  function openFromLibrary(sceneId: string) {
    act(() => {
      mocks.libraryProps!.onOpen(sceneId)
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
  }

  /** Mounts at the Root_Route and triggers the default-scene fallback from the mocked Viewer. */
  function mountAndFallBack() {
    mount()
    act(() => mocks.viewerProps!.onDefaultSceneUnavailable())
  }

  it('renders the Viewer for the default scene at the root hash, not the library', () => {
    /** **Validates: Requirements 1.2** */
    mount()
    expect(viewer()).not.toBeNull()
    expect(viewer()!.getAttribute('data-scene-id')).toBe(DEFAULT_SCENE_ID)
    expect(DEFAULT_SCENE_ID).toBe('0001_839920')
    expect(library()).toBeNull()
    expect(mocks.viewerProps).toMatchObject({ guardDefaultScene: true, isRootRoute: true })
  })

  it('unmounts the Viewer and renders the library when the hash changes to #/scenes', () => {
    /** **Validates: Requirements 2.6** */
    mount()
    expect(viewer()).not.toBeNull()

    navigate('#/scenes')
    expect(viewer()).toBeNull()
    expect(library()).not.toBeNull()
  })

  it('opens the library via the Viewer onOpenLibrary callback', () => {
    /** **Validates: Requirements 2.6** */
    mount()
    act(() => {
      mocks.viewerProps!.onOpenLibrary()
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
    expect(window.location.hash).toBe('#/scenes')
    expect(viewer()).toBeNull()
    expect(library()).not.toBeNull()
  })

  it('shows the library with defaultUnavailable true and replaces the hash when the default scene is unavailable', () => {
    /** **Validates: Requirements 3.5, 3.6** */
    mount()
    const lengthBefore = window.history.length

    act(() => mocks.viewerProps!.onDefaultSceneUnavailable())

    expect(viewer()).toBeNull()
    expect(library()).not.toBeNull()
    expect(flag()).toBe('true')
    expect(mocks.libraryProps!.defaultUnavailable).toBe(true)
    expect(window.location.hash).toBe('#/scenes')
    expect(window.history.length).toBe(lengthBefore)
  })

  it('clears the flag when scene 0001_839920 is opened from the library after a fallback, and keeps it clear on return', () => {
    /** **Validates: Requirements 3.8** */
    mountAndFallBack()
    expect(flag()).toBe('true')

    openFromLibrary(DEFAULT_SCENE_ID)
    expect(window.location.hash).toBe(`#/scene/${DEFAULT_SCENE_ID}`)
    expect(viewer()).not.toBeNull()
    expect(viewer()!.getAttribute('data-scene-id')).toBe(DEFAULT_SCENE_ID)
    expect(library()).toBeNull()
    // Opened from a card, not from the root, so the availability guard must not treat it as the root route.
    expect(mocks.viewerProps!.isRootRoute).toBe(false)

    navigate('#/scenes')
    expect(library()).not.toBeNull()
    expect(flag()).toBe('false')
    expect(mocks.libraryProps!.defaultUnavailable).toBe(false)
  })

  it('clears the flag when a different scene is opened after a fallback', () => {
    /** **Validates: Requirements 3.8** */
    mountAndFallBack()
    expect(flag()).toBe('true')

    openFromLibrary('0002_839955')
    expect(viewer()!.getAttribute('data-scene-id')).toBe('0002_839955')

    navigate('#/scenes')
    expect(flag()).toBe('false')
  })

  it('has defaultUnavailable false when the library is opened directly with no fallback', () => {
    /** **Validates: Requirements 3.8** */
    window.history.replaceState(null, '', '/#/scenes')
    mount()
    expect(library()).not.toBeNull()
    expect(flag()).toBe('false')

    // Visiting a scene and coming back without any fallback also leaves the flag false.
    openFromLibrary('0002_839955')
    navigate('#/scenes')
    expect(flag()).toBe('false')
  })
})
