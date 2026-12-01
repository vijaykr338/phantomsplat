import { useCallback, useEffect, useMemo, useState } from 'react'
import { describeApiError, waitForBackend, type BackendWaitProgress } from '../api/http'
import { fetchScenes, type SceneInfo, type SceneList, type SceneSummary } from '../api/scenesApi'
import { loadSceneSummary } from '../sceneMeta'
import { LoadingScreen, type LoadStep } from './LoadingScreen'

interface SceneLibraryProps {
  lastSceneId: string | null
  onOpen: (sceneId: string, options?: { demo?: boolean }) => void
}

type ListState =
  | { phase: 'backend'; wait: BackendWaitProgress | null }
  | { phase: 'list' }
  | { phase: 'ready'; list: SceneList }
  | { phase: 'error'; message: string }

/** Wake the backend, then list the scenes. Preview links expire, so the list is fetched fresh on every visit. */
function useSceneList() {
  const [state, setState] = useState<ListState>({ phase: 'backend', wait: null })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const run = async () => {
      try {
        setState({ phase: 'backend', wait: null })
        await waitForBackend({
          signal: controller.signal,
          onProgress: (wait) => setState((current) => (current.phase === 'backend' ? { phase: 'backend', wait } : current)),
        })
        setState({ phase: 'list' })
        const list = await fetchScenes(controller.signal)
        setState({ phase: 'ready', list })
      } catch (error) {
        if (!controller.signal.aborted) setState({ phase: 'error', message: describeApiError(error) })
      }
    }
    void run()
    return () => controller.abort()
  }, [attempt])

  return { state, retry: useCallback(() => setAttempt((value) => value + 1), []) }
}

function sizeText(bytes: number | null): string {
  return bytes === null ? '' : ` · ${(bytes / (1024 * 1024)).toFixed(0)} MB`
}

function SceneCard({
  scene,
  isLast,
  isDemo,
  query,
  onOpen,
}: {
  scene: SceneInfo
  isLast: boolean
  isDemo: boolean
  query: string
  onOpen: () => void
}) {
  const [summary, setSummary] = useState<SceneSummary | null | undefined>(undefined)
  const [previewFailed, setPreviewFailed] = useState(false)
  useEffect(() => {
    let cancelled = false
    if (scene.ready) {
      void loadSceneSummary(scene.id).then((loaded) => {
        if (!cancelled) setSummary(loaded)
      })
    }
    return () => { cancelled = true }
  }, [scene.id, scene.ready])

  const haystack = `${scene.label} ${scene.id} ${(summary?.top_labels ?? []).map((item) => item.label).join(' ')}`.toLowerCase()
  if (query && !haystack.includes(query)) return null

  return (
    <li>
      <button type="button" className={`scene-card${isLast ? ' scene-card--last' : ''}`} onClick={onOpen} disabled={!scene.ready}>
        <span className="scene-card__preview">
          {scene.preview_url && !previewFailed ? (
            <img src={scene.preview_url} alt={`Floor plan of ${scene.label}`} loading="lazy" onError={() => setPreviewFailed(true)} />
          ) : (
            <span className="scene-card__nopreview">No preview</span>
          )}
          {isLast && <span className="scene-card__badge">Last opened</span>}
          {isDemo && <span className="scene-card__badge scene-card__badge--demo">Demo scene</span>}
        </span>
        <span className="scene-card__body">
          <strong>{scene.label}</strong>
          <code>{scene.id}</code>
          {!scene.ready ? (
            <span className="scene-card__meta scene-card__meta--error">Files missing in storage</span>
          ) : summary === undefined ? (
            <span className="scene-card__meta scene-card__meta--loading">Reading scene…</span>
          ) : (
            <>
              <span className="scene-card__meta">
                {summary ? `${summary.object_count} objects` : 'Object count unavailable'}
                {sizeText(scene.ply_size_bytes)}
              </span>
              {summary && summary.top_labels.length > 0 && (
                <span className="scene-card__tags">
                  {summary.top_labels.map((item) => (
                    <span key={item.label}>{item.label} {item.count}</span>
                  ))}
                </span>
              )}
            </>
          )}
        </span>
      </button>
    </li>
  )
}

/** Pick which 3DGS scene to open. Every card is a real scene in storage; nothing here is mock data. */
export function SceneLibrary({ lastSceneId, onOpen }: SceneLibraryProps) {
  const { state, retry } = useSceneList()
  const [search, setSearch] = useState('')
  const query = search.trim().toLowerCase()

  const scenes = state.phase === 'ready' ? state.list.scenes : []
  const demoScene = useMemo(() => scenes.find((scene) => scene.id === (state.phase === 'ready' ? state.list.demo_scene_id : null)) ?? null, [scenes, state])
  const last = useMemo(() => scenes.find((scene) => scene.id === lastSceneId && scene.ready) ?? null, [scenes, lastSceneId])

  if (state.phase !== 'ready') {
    const waking = state.phase === 'backend' && state.wait?.waking
    const steps: LoadStep[] = [
      {
        id: 'backend',
        label: 'Connecting to the backend',
        status: state.phase === 'backend' ? 'active' : state.phase === 'error' ? 'error' : 'done',
        detail: waking
          ? `Still waking up (try ${state.wait?.attempt} of ${state.wait?.attempts}). A free server sleeps when idle and can take about a minute.`
          : undefined,
        progress: state.phase === 'backend' ? null : undefined,
      },
      { id: 'scenes', label: 'Listing the scenes', status: state.phase === 'list' ? 'active' : state.phase === 'error' ? 'pending' : 'pending', progress: state.phase === 'list' ? null : undefined },
    ]
    return (
      <LoadingScreen
        title="Opening PhantomSplat"
        steps={steps}
        error={state.phase === 'error' ? state.message : null}
        onRetry={state.phase === 'error' ? retry : undefined}
      />
    )
  }

  return (
    <main className="library">
      <header className="library__header">
        <div className="topbar__brand">
          <span className="topbar__logo" aria-hidden="true" />
          <div>
            <h1>PhantomSplat</h1>
            <p>See beyond the scene</p>
          </div>
        </div>
        {last && (
          <button type="button" className="btn" onClick={() => onOpen(last.id)}>
            Continue with {last.label}
          </button>
        )}
      </header>

      {demoScene && (
        <section className="demo-hero" aria-label="Guided demo">
          <div>
            <h2>Try the guided demo</h2>
            <p>
              Opens {demoScene.label} with example questions: seating, objects on a table, chairs near the windows and
              the table with the most chairs. Every answer is calculated from the scene.
            </p>
          </div>
          <button type="button" className="btn primary demo-hero__start" onClick={() => onOpen(demoScene.id, { demo: true })}>
            Start the demo
          </button>
        </section>
      )}

      <section className="library__intro">
        <h2>Choose a scene</h2>
        <p>{scenes.length} captured rooms. Pick one to explore it and ask questions about what is in it.</p>
        <input
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search by scene number or object, e.g. sofa"
          aria-label="Search scenes"
        />
      </section>

      {scenes.length === 0 ? (
        <p className="library__empty">No scenes were found in storage. Upload scene folders to the bucket and refresh.</p>
      ) : (
        <ul className="library__grid">
          {scenes.map((scene) => (
            <SceneCard
              key={scene.id}
              scene={scene}
              isLast={scene.id === lastSceneId}
              isDemo={scene.id === demoScene?.id}
              query={query}
              onOpen={() => onOpen(scene.id)}
            />
          ))}
        </ul>
      )}
    </main>
  )
}