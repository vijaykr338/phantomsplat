import { SceneLibrary } from './components/SceneLibrary'
import { useSceneRoute } from './useSceneRoute'
import { Viewer } from './Viewer'
import './styles/index.css'

function App() {
  const { sceneId, demo, lastSceneId, open, openLibrary } = useSceneRoute()
  // `key` remounts the viewer for each scene, so selection, highlights and the splat itself start clean.
  return sceneId ? (
    <Viewer key={`${sceneId}:${demo ? 'demo' : 'free'}`} sceneId={sceneId} demo={demo} onOpenLibrary={openLibrary} />
  ) : (
    <SceneLibrary lastSceneId={lastSceneId} onOpen={open} />
  )
}

export default App