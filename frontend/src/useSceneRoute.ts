import { useCallback, useEffect, useState } from 'react'
import { SCENE_ID_PATTERN } from './api/scenesApi'
import { DEFAULT_SCENE_ID } from './defaultScene'

const LAST_SCENE_KEY = 'phantomsplat.lastScene'

export interface Route {
  /** null means the scene library. */
  sceneId: string | null
  /** True only for the empty hash, '#', or '#/'. The default-scene availability guard uses it. */
  isRootRoute: boolean
}

export function libraryHash(): string {
  return '#/scenes'
}

export function sceneHash(sceneId: string): string {
  return `#/scene/${encodeURIComponent(sceneId)}`
}

/**
 * `#/scenes` is the scene library and `#/scene/<id>` opens a scene. Any other hash, including the
 * root hash and malformed or invalid scene ids, resolves to the default scene. A `?query` suffix is
 * ignored, so query flags never change which scene opens.
 */
export function parseHash(hash: string): Route {
  const path = hash.split('?')[0]
  const isRootRoute = path === '' || path === '#' || path === '#/'
  if (path === libraryHash()) return { sceneId: null, isRootRoute: false }

  const match = path.match(/^#\/scene\/([^/?#]+)$/)
  if (match) {
    try {
      const id = decodeURIComponent(match[1])
      if (SCENE_ID_PATTERN.test(id)) return { sceneId: id, isRootRoute: false }
    } catch {
      // Malformed percent-encoding: fall through to the default scene.
    }
  }
  return { sceneId: DEFAULT_SCENE_ID, isRootRoute }
}

function readLastScene(): string | null {
  try {
    const id = window.localStorage.getItem(LAST_SCENE_KEY)
    return id && SCENE_ID_PATTERN.test(id) ? id : null
  } catch {
    return null
  }
}

/** Hash routing without a router dependency. The scene id is only checked for shape here; the backend decides if it exists. */
export function useSceneRoute() {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash))

  useEffect(() => {
    const onHashChange = () => setRoute(parseHash(window.location.hash))
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  useEffect(() => {
    if (!route.sceneId) return
    try {
      window.localStorage.setItem(LAST_SCENE_KEY, route.sceneId)
    } catch {
      // Private mode: the "continue" shortcut is optional.
    }
  }, [route.sceneId])

  const open = useCallback((id: string) => {
    window.location.hash = sceneHash(id)
  }, [])
  const openLibrary = useCallback(() => {
    window.location.hash = libraryHash()
  }, [])
  // replaceState fires no hashchange, so the hook state is updated directly.
  const replaceLibrary = useCallback(() => {
    const url = new URL(window.location.href)
    url.hash = libraryHash()
    window.history.replaceState(null, '', url)
    setRoute(parseHash(libraryHash()))
  }, [])

  // Read on every render: while a scene is open it is the last one, and in the library it is the previous one.
  return {
    sceneId: route.sceneId,
    isRootRoute: route.isRootRoute,
    lastSceneId: readLastScene(),
    open,
    openLibrary,
    replaceLibrary,
  }
}
