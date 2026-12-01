import { useCallback, useEffect, useState } from 'react'
import { SCENE_ID_PATTERN } from './api/scenesApi'

const LAST_SCENE_KEY = 'phantomsplat.lastScene'

export interface Route {
  sceneId: string | null
  demo: boolean
}

/** `#/` is the scene library; `#/scene/<id>` opens a scene; `?demo=1` starts it in demo mode. */
export function parseHash(hash: string): Route {
  const match = hash.match(/^#\/scene\/([^/?#]+)(?:\?([^#]*))?/)
  if (!match) return { sceneId: null, demo: false }
  let id: string
  try {
    id = decodeURIComponent(match[1])
  } catch {
    return { sceneId: null, demo: false }
  }
  if (!SCENE_ID_PATTERN.test(id)) return { sceneId: null, demo: false }
  return { sceneId: id, demo: new URLSearchParams(match[2] ?? '').get('demo') === '1' }
}

export function sceneHash(sceneId: string, demo: boolean): string {
  return `#/scene/${encodeURIComponent(sceneId)}${demo ? '?demo=1' : ''}`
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

  const open = useCallback((id: string, options: { demo?: boolean } = {}) => {
    window.location.hash = sceneHash(id, options.demo === true)
  }, [])
  const openLibrary = useCallback(() => {
    window.location.hash = '#/'
  }, [])

  // Read on every render: while a scene is open it is the last one, and in the library it is the previous one.
  return { sceneId: route.sceneId, demo: route.demo, lastSceneId: readLastScene(), open, openLibrary }
}