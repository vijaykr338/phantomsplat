import { useCallback, useState } from 'react'
import { SceneLibrary } from './components/SceneLibrary'
import { DEFAULT_SCENE_ID } from './defaultScene'
import { useSceneRoute } from './useSceneRoute'
import { Viewer } from './Viewer'
import { Analytics } from "@vercel/analytics/next"
import './styles/index.css'

function App() {
  const { sceneId, isRootRoute, lastSceneId, open, openLibrary, replaceLibrary } = useSceneRoute()
  const [defaultUnavailable, setDefaultUnavailable] = useState(false)

  // Clear the fallback notice whenever the route resolves to a scene (including 0001 opened from a
  // card), so it only shows on the library reached by the fallback. This adjusts state during render
  // (guarded, so it settles after one extra pass). The fallback sets the flag and moves the route to
  // the library (sceneId null) in one batched callback, so the flag it just set is not cleared.
  if (sceneId !== null && defaultUnavailable) setDefaultUnavailable(false)

  const onDefaultSceneUnavailable = useCallback(() => {
    setDefaultUnavailable(true)
    replaceLibrary()
  }, [replaceLibrary])

  // `key` remounts the viewer for each scene, so selection, highlights and the splat itself start clean.
  return sceneId ? (
    <Viewer
      key={sceneId}
      sceneId={sceneId}
      guardDefaultScene={sceneId === DEFAULT_SCENE_ID}
      isRootRoute={isRootRoute}
      onOpenLibrary={openLibrary}
      onDefaultSceneUnavailable={onDefaultSceneUnavailable}
    />
  ) : (
    <SceneLibrary lastSceneId={lastSceneId} onOpen={open} defaultUnavailable={defaultUnavailable} />
  )
}

export default App
