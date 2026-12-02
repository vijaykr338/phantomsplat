import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import * as THREE from 'three'
import { anchors } from './anchors'
import { openingViewFor } from './defaultScene'
import { SPLAT_ROTATION_X } from './sceneTransform'
import { ObjectExplorer } from './components/ObjectExplorer'
import { SceneExplorer } from './components/SceneExplorer'
import { readExplorerCollapsed, writeExplorerCollapsed } from './explorerCollapse'
import { makeLabelSprite, rebuildGroundTruthOverlay } from './ground-truth/GroundTruthOverlay'
import { loadGroundTruth } from './ground-truth/groundTruthLoader'
import type { GroundTruthAnnotation } from './ground-truth/types'
import { loadSceneCatalog } from './engine/ingest/sceneCatalog'
import { catalogJson } from './engine/ingest/buildScene'
import type { SceneCatalog } from './engine/ingest/types'
import type { LoadedSpatialIndex } from './lib/spatialData'
import { createSpatialObject, loadObjects, saveObjects } from './spatial/objectStore'
import type { SpatialObject } from './spatial/objectTypes'
import type { HighlightGroup, QueryResponse, SpatialEdge } from './api/ragApi'
import { probeBackend } from './api/ragApi'
import { captureScene, downloadBlob, downloadSnapshot, restoreCameraSnapshot, type CameraSnapshot } from './viewer/captureViews'
import { useViewerEngine, MAX_PITCH } from './hooks/useViewerEngine'
import { ControlsGuide } from './components/ControlsGuide'
import { PhantomChat } from './components/PhantomChat'
import { StageToolbar } from './components/StageToolbar'
import { useGaussianHighlights } from './hooks/useGaussianHighlights'
import { CAMERA_DISTANCE_DEFAULT, CAMERA_DISTANCE_MAX, CAMERA_DISTANCE_MIN } from './components/CameraDistanceSlider'
import { isEditableTarget } from './engine/viewerInput'
import { disposeLaserLines, rebuildLaserLines, setLaserResolution } from './viewer/laserLines'
import { colorMapFromGroups, laserSegments, type Vec3 } from './viewer/queryViz'
import { TopNav } from './components/TopNav'
import { DebugDrawer } from './components/DebugDrawer'
import { AssetError, clearAssetCache } from './api/assetFetch'
import type { SceneAssets } from './api/scenesApi'
import { LoadingScreen, type LoadStep } from './components/LoadingScreen'
import { useSceneAssets } from './hooks/useSceneAssets'
import { useDefaultSceneGuard } from './hooks/useDefaultSceneGuard'
import './styles/index.css'

const ORIENTATIONS = [
  { label: 'Y-down (COLMAP) · 180°', value: Math.PI },
  { label: 'Z-up · −90°', value: -Math.PI / 2 },
  { label: 'Z-down · +90°', value: Math.PI / 2 },
  { label: 'Already Y-up · 0°', value: 0 },
]

const CLOSE_STANDOFF = { minHeight: 0.65, minDepth: 1.2 }
const FAR_STANDOFF = { minHeight: 1.1, minDepth: 3.2, sizeFactor: 2.4, faceMargin: 0.6 }

/**
 * Camera position for flying to an object: in front of it (+Z), raised, and farther back for bigger objects.
 * `scale` is the user's camera-distance slider (1 = default framing); it only applies to the `farther` framing.
 */
function flyToPosition(annotation: GroundTruthAnnotation, farther: boolean, scale = 1): [number, number, number] {
  const [cx, cy, cz] = annotation.center
  const [, height, depth] = annotation.dimensions
  if (!farther) return [cx, cy + Math.max(height, CLOSE_STANDOFF.minHeight), cz + Math.max(depth, CLOSE_STANDOFF.minDepth)]
  const reach = Math.max(...annotation.dimensions)
  // Never closer than the object's own front face plus a margin, however small the slider goes, so the camera
  // does not end up inside the object it is looking at.
  const clearance = depth / 2 + FAR_STANDOFF.faceMargin
  return [
    cx,
    cy + Math.max(height * 0.8 + 0.6, FAR_STANDOFF.minHeight) * Math.max(scale, 0.4),
    cz + Math.max(reach * FAR_STANDOFF.sizeFactor * scale, FAR_STANDOFF.minDepth * scale, clearance),
  ]
}

const CAMERA_DISTANCE_KEY = 'phantomsplat.cameraDistance'

function readCameraDistance(): number {
  try {
    const stored = Number(window.localStorage.getItem(CAMERA_DISTANCE_KEY))
    if (Number.isFinite(stored) && stored >= CAMERA_DISTANCE_MIN && stored <= CAMERA_DISTANCE_MAX) return stored
  } catch {
    // Storage can be unavailable; the default is fine.
  }
  return CAMERA_DISTANCE_DEFAULT
}

/** What went wrong with the splat download, in words a user can act on. */
function splatFailureMessage(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error)
  const status = /\b([45]\d\d)\b/.exec(text)?.[1]
  if (status === '403') return 'The download link for this scene has expired.'
  if (status === '404') return 'The scene file was not found in storage.'
  if (status) return `The scene could not be downloaded (HTTP ${status}).`
  return 'The scene could not be downloaded. Check your connection and try again.'
}

const megabytes = (bytes: number) => `${(bytes / (1024 * 1024)).toFixed(0)} MB`

interface SceneViewProps {
  scene: { id: string; label: string }
  assets: SceneAssets
  /** Links valid for another minute at least (fetches new ones when needed). */
  ensureFresh: (force?: boolean) => Promise<SceneAssets>
  onOpenLibrary?: () => void
  /** Reload the scene with fresh download links. */
  onReload: () => void
}

function SceneView({ scene, assets, ensureFresh, onOpenLibrary, onReload }: SceneViewProps) {
  const placementLabelRef = useRef<string | null>(null)
  const groundTruthVisibleRef = useRef(false)
  const [, setStatus] = useState('Loading scene…')
  const [rotationX, setRotationX] = useState(SPLAT_ROTATION_X)
  const [selectedObjectId, setSelectedObjectId] = useState<string | null>(null)
  const [spatialIndex] = useState<LoadedSpatialIndex | null>(null)
  const [spatialError, setSpatialError] = useState<string | null>(null)
  const [splatReady, setSplatReady] = useState(false)
  const [splatLoadError, setSplatLoadError] = useState<string | null>(null)
  const [debugOpen, setDebugOpen] = useState(false)
  const [captures, setCaptures] = useState<CameraSnapshot[]>([])
  const [captureBusy, setCaptureBusy] = useState(false)
  const [registeredObjects, setRegisteredObjects] = useState<SpatialObject[]>(() => loadObjects())
  const [selectedRegisteredObjectId, setSelectedRegisteredObjectId] = useState<string | null>(null)
  const [placementLabel, setPlacementLabel] = useState<string | null>(null)
  const [groundTruth, setGroundTruth] = useState<GroundTruthAnnotation[]>([])
  const [groundTruthLoading, setGroundTruthLoading] = useState(true)
  const [groundTruthError, setGroundTruthError] = useState<string | null>(null)
  // Annotations are always shown now that the "Show" toggle is gone from SceneExplorer.
  const [groundTruthVisible] = useState(true)
  const [selectedGroundTruthId, setSelectedGroundTruthId] = useState<string | null>(null)
  const [selectedGroundTruthAnchorId, setSelectedGroundTruthAnchorId] = useState<string | null>(null)
  const [sceneCatalog, setSceneCatalog] = useState<SceneCatalog | null>(null)
  const [highlightedIds, setHighlightedIds] = useState<Set<string>>(() => new Set())
  // Answer visuals: group colours and laser-line edges come straight from the backend response.
  const [highlightGroups, setHighlightGroups] = useState<HighlightGroup[]>([])
  const [spatialEdges, setSpatialEdges] = useState<SpatialEdge[]>([])
  const [showBoxes, setShowBoxes] = useState(false) // "X-Ray": every object's box, independent of highlights
  const [showLabels, setShowLabels] = useState(true)
  const [showLasers, setShowLasers] = useState(true)
  const [splatGlow, setSplatGlow] = useState(true) // tint the splats of highlighted objects, not just their boxes
  const [manualColors, setManualColors] = useState<Record<string, string>>({})
  const [backendConnected, setBackendConnected] = useState<boolean | null>(null)
  const selectedScene = scene
  // The splat link is fixed for this mount so a refreshed link can never restart a running download; a reload remounts.
  const [plyUrl] = useState(assets.urls.ply)
  const [splatProgress, setSplatProgress] = useState<{ loaded: number; total: number | null } | null>(null)
  const [chatEpoch] = useState(0) // the chat's remount key; changing it would give the chat a clean conversation
  // Decided once per mount, so the first camera placement and Reset view always use the same pose.
  const openingView = openingViewFor(scene.id) ?? undefined
  const reloadedForExpiry = useRef(false)
  const [cameraDistance, setCameraDistance] = useState(readCameraDistance)
  // Scene Explorer collapse is a layout preference: it never touches selection, highlights or the chat.
  const [explorerCollapsed, setExplorerCollapsed] = useState(readExplorerCollapsed)
  useEffect(() => { writeExplorerCollapsed(explorerCollapsed) }, [explorerCollapsed])
  const selectedAnnotation = groundTruth.find((annotation) => annotation.id === selectedGroundTruthId) ?? null
  const splatTotal = splatProgress?.total ?? assets.sizes.ply ?? null
  const splatFraction = splatProgress && splatTotal ? Math.min(1, splatProgress.loaded / splatTotal) : null
  const splatBusy = !splatReady && splatLoadError === null
  const loadSteps: LoadStep[] = [
    { id: 'backend', label: 'Connected to the backend', status: 'done' },
    { id: 'assets', label: 'Scene links ready', status: 'done' },
    {
      id: 'splat',
      label: 'Loading the Gaussian scene',
      status: splatLoadError ? 'error' : splatReady ? 'done' : 'active',
      detail:
        splatBusy && splatProgress && splatTotal
          ? splatFraction === 1
            ? 'Preparing the scene…'
            : `${megabytes(splatProgress.loaded)} of ${megabytes(splatTotal)}`
          : splatBusy
            ? 'Starting the download…'
            : undefined,
      progress: splatBusy ? splatFraction : undefined,
    },
    {
      id: 'metadata',
      label: 'Loading objects and annotations',
      status: groundTruthError ? 'error' : groundTruthLoading ? 'active' : 'done',
      progress: groundTruthLoading && !groundTruthError ? null : undefined,
    },
    {
      id: 'ready',
      label: 'Ready',
      status: splatReady && !groundTruthLoading && !groundTruthError ? 'done' : 'pending',
    },
  ]
  const colorById = useMemo(
    () => colorMapFromGroups(highlightGroups, new Set(groundTruth.map((annotation) => annotation.id))),
    [highlightGroups, groundTruth],
  )

  const {
    containerRef,
    cameraRef,
    rendererRef,
    splatRef,
    objectPointsGroupRef,
    registeredMarkersGroupRef,
    groundTruthGroupRef,
    spatialEdgesGroupRef,
    lookRef,
    flyToRef,
    resetViewRef,
  } = useViewerEngine({
    sceneUrl: plyUrl,
    rotationX,
    openingView,
    placementLabelRef,
    groundTruthVisibleRef,
    onPlace: (position, label) => {
      setRegisteredObjects((current) => [...current, createSpatialObject(label, position, current)])
      setPlacementLabel(null)
      setStatus(`Registered ${label}`)
    },
    onGroundTruthSelect: setSelectedGroundTruthId,
    onStatus: setStatus,
    onSplatReady: () => setSplatReady(true),
    onSplatProgress: (loaded, total) => setSplatProgress({ loaded, total }),
    onSplatError: (error) => {
      setSplatLoadError(splatFailureMessage(error))
      // An expired signed link fixes itself with a fresh one; try that once before asking the user.
      if (/\b403\b/.test(error instanceof Error ? error.message : String(error)) && !reloadedForExpiry.current) {
        reloadedForExpiry.current = true
        onReload()
      }
    },
  })

  useEffect(() => { placementLabelRef.current = placementLabel }, [placementLabel])
  useEffect(() => { groundTruthVisibleRef.current = groundTruthVisible }, [groundTruthVisible])

  // Run a download with links that are still valid; if storage says a link expired anyway, fetch new ones and retry once.
  const withFreshLinks = useCallback(
    async <T,>(load: (urls: SceneAssets['urls']) => Promise<T>): Promise<T> => {
      try {
        return await load((await ensureFresh()).urls)
      } catch (error) {
        if (error instanceof AssetError && error.expired) return load((await ensureFresh(true)).urls)
        throw error
      }
    },
    [ensureFresh],
  )

  useEffect(() => {
    let cancelled = false
    withFreshLinks((urls) => loadGroundTruth(urls.labels, rotationX)).then((items) => {
      if (!cancelled) {
        setGroundTruth(items)
        setGroundTruthError(null)
      }
    }).catch((error: unknown) => {
      if (!cancelled) {
        setGroundTruthError(error instanceof Error ? error.message : 'Unable to load ground truth.')
        console.error('Failed to load ground truth:', error)
      }
    }).finally(() => {
      if (!cancelled) setGroundTruthLoading(false)
    })
    return () => { cancelled = true }
  }, [rotationX, withFreshLinks])

  useEffect(() => {
    let cancelled = false
    withFreshLinks((urls) => loadSceneCatalog(urls.labels, urls.structure, rotationX)).then((catalog) => {
      if (!cancelled) setSceneCatalog(catalog)
    }).catch((error: unknown) => {
      if (!cancelled) {
        setSpatialError(error instanceof Error ? error.message : 'Unable to build scene catalogue.')
        console.error('Failed to build scene catalogue:', error)
      }
    })
    return () => { cancelled = true }
  }, [rotationX, withFreshLinks])

  useEffect(() => {
    try { saveObjects(registeredObjects) }
    catch (error) { setSpatialError(error instanceof Error ? error.message : 'Unable to save objects.') }
  }, [registeredObjects])

  // Backend health: connected only on HTTP 200 within the probe timeout.
  useEffect(() => {
    let cancelled = false
    probeBackend().then((connected) => {
      if (!cancelled) setBackendConnected(connected)
    })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    if (splatRef.current) splatRef.current.rotation.x = rotationX
    if (objectPointsGroupRef.current) objectPointsGroupRef.current.rotation.x = rotationX
  }, [rotationX, objectPointsGroupRef, splatRef])



  useEffect(() => {
    const group = registeredMarkersGroupRef.current
    if (!group) return
    const disposeChildren = () => {
      group.children.forEach((child) => {
        if (child instanceof THREE.Mesh) {
          child.geometry.dispose()
          ;(child.material as THREE.Material).dispose()
        } else if (child instanceof THREE.Sprite) {
          child.material.map?.dispose()
          child.material.dispose()
        }
      })
      group.clear()
    }
    disposeChildren()
    registeredObjects.forEach((object) => {
      const marker = new THREE.Mesh(new THREE.SphereGeometry(0.07, 16, 12), new THREE.MeshBasicMaterial({ color: object.object_id === selectedRegisteredObjectId ? '#fef08a' : object.verified ? '#86efac' : '#c084fc', depthTest: false, transparent: true, opacity: 0.95 }))
      marker.position.set(...object.position)
      marker.renderOrder = 20
      group.add(marker)
      const label = makeLabelSprite(object.label, '#f5f7ff')
      if (!label) return
      label.position.set(object.position[0], object.position[1] + 0.2, object.position[2])
      label.renderOrder = 21
      group.add(label)
    })
    return disposeChildren
  }, [registeredObjects, selectedRegisteredObjectId, registeredMarkersGroupRef])

  useEffect(() => {
    const group = groundTruthGroupRef.current
    if (!group) return
    rebuildGroundTruthOverlay({
      group,
      annotations: groundTruthVisible ? groundTruth : [],
      selectedId: selectedGroundTruthId,
      highlightedIds,
      colorById,
      categoryColors: manualColors,
      showAll: showBoxes,
      showLabels,
      onSelect: setSelectedGroundTruthId,
    })
  }, [groundTruth, groundTruthVisible, selectedGroundTruthId, highlightedIds, colorById, manualColors, showBoxes, showLabels, groundTruthGroupRef])

  // Gaussian-level highlight: tints the splats of the answer's groups (and the selected object).
  const gaussian = useGaussianHighlights({
    splatRef,
    splatReady,
    annotations: groundTruth,
    rotationX,
    colorById,
    selectedId: selectedGroundTruthId,
    enabled: splatGlow,
  })

  // Laser lines: one dashed line per measured relation returned by the backend, between object centres.
  useEffect(() => {
    const group = spatialEdgesGroupRef.current
    if (!group) return
    if (!showLasers || spatialEdges.length === 0) {
      disposeLaserLines(group)
      return
    }
    const centers = new Map<string, Vec3>(groundTruth.map((annotation) => [annotation.id, annotation.center as Vec3]))
    const size = new THREE.Vector2(1280, 720)
    rendererRef.current?.getSize(size)
    rebuildLaserLines(group, laserSegments(spatialEdges, centers, colorById), size)

    const container = containerRef.current
    const observer = container
      ? new ResizeObserver(() => setLaserResolution(group, container.clientWidth, container.clientHeight))
      : null
    if (container) observer?.observe(container)
    return () => {
      observer?.disconnect()
      disposeLaserLines(group)
    }
  }, [spatialEdges, showLasers, groundTruth, colorById, spatialEdgesGroupRef, rendererRef, containerRef])

  // "B" toggles X-Ray, unless the user is typing.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== 'b' || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return
      if (isEditableTarget(event.target)) return
      setShowBoxes((value) => !value)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  const changeCameraDistance = (value: number) => {
    setCameraDistance(value)
    try {
      window.localStorage.setItem(CAMERA_DISTANCE_KEY, String(value))
    } catch {
      // Not persisted; the slider still works for this session.
    }
  }
  // Letting go of the slider re-frames the selected object, so the new distance can be judged straight away.
  const commitCameraDistance = (value: number) => {
    if (selectedAnnotation) flyToAnnotation(selectedAnnotation, { farther: true, scale: value })
  }

  const clearHighlights = () => {
    setHighlightedIds(new Set())
    setHighlightGroups([])
    setSpatialEdges([])
  }

  const setCategoryColor = (label: string, color: string | null) => {
    setManualColors((current) => {
      const next = { ...current }
      if (color === null) delete next[label]
      else next[label] = color
      return next
    })
  }

  // `farther` is for chat-driven moves: the camera backs off in proportion to the object's size so its surroundings
  // (chairs around a table, items on it) stay in view. Explorer clicks keep the close-up framing.
  const flyToAnnotation = (annotation: GroundTruthAnnotation, options: { farther?: boolean; scale?: number } = {}) => {
    setSelectedGroundTruthId(annotation.id)
    void flyToRef.current?.({ id: `ground-truth-${annotation.id}`, name: `${annotation.label} #${annotation.id}`, position: flyToPosition(annotation, options.farther === true, options.scale ?? cameraDistance), target: annotation.center })
  }

  // Requirement 23: process actions in order (CLEAR, HIGHLIGHT, then the first FOCUS only).
  // Object ids missing from the loaded ground truth are skipped silently.
  const applyQueryResults = (response: QueryResponse) => {
    const actions = response.actions ?? []
    const knownIds = new Set(groundTruth.map((annotation) => annotation.id))

    // 1. CLEAR
    const hasClear = actions.some((action) => action.type === 'CLEAR')
    if (hasClear) setSelectedGroundTruthId(null)

    // 2. HIGHLIGHT: the answer's colour groups when present, else every HIGHLIGHT action's known ids.
    //    `clear_previous: false` keeps what is already drawn; the backend sends true today.
    const keep = response.clear_previous === false && !hasClear
    const groups = hasClear ? [] : (response.highlight_groups ?? []).filter((group) => group.object_ids.some((id) => knownIds.has(id)))
    const highlighted = new Set<string>(keep ? highlightedIds : [])
    for (const group of groups) for (const id of group.object_ids) if (knownIds.has(id)) highlighted.add(id)
    if (groups.length === 0) {
      for (const action of actions) {
        if (action.type !== 'HIGHLIGHT') continue
        for (const id of action.object_ids ?? []) {
          if (knownIds.has(id)) highlighted.add(id)
        }
      }
    }
    setHighlightedIds(highlighted)
    setHighlightGroups(keep ? [...highlightGroups, ...groups] : groups)
    setSpatialEdges(hasClear ? [] : keep ? [...spatialEdges, ...(response.spatial_edges ?? [])] : (response.spatial_edges ?? []))

    // 3. FOCUS: the first focus id (or FOCUS action); an unknown id means no camera move.
    const focusAction = actions.find((action) => action.type === 'FOCUS')
    const focusId = response.focus_ids?.[0] ?? (focusAction && focusAction.type === 'FOCUS' ? focusAction.object_id : undefined)
    const annotation = focusId ? groundTruth.find((item) => item.id === focusId) : undefined
    if (annotation) flyToAnnotation(annotation, { farther: true })
  }

  const exportRegisteredObjects = () => {
    const blob = new Blob([JSON.stringify({ schema_version: 1, scene_id: 'living_room_001', coordinate_space: 'viewer_world_v1', reference_frame: { right: [1, 0, 0], up: [0, 1, 0], forward: [0, 0, -1] }, objects: registeredObjects }, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'objects.json'
    link.click()
    URL.revokeObjectURL(url)
    setStatus('Exported registered objects')
  }
  const exportSceneCatalog = () => {
    if (!sceneCatalog) return setSpatialError('The processed scene catalogue is not ready.')
    downloadBlob(new Blob([catalogJson(sceneCatalog)], { type: 'application/json' }), 'scene-catalog.json')
    setStatus(`Exported ${sceneCatalog.objects.length} catalogue objects`)
  }
  const captureCurrentView = async () => {
    if (!rendererRef.current || !cameraRef.current) return setSpatialError('The viewer is not ready to capture a view.')
    setCaptureBusy(true)
    try {
      const capture = await captureScene(rendererRef.current, cameraRef.current, `view-${captures.length + 1}`)
      setCaptures((current) => [...current, capture.snapshot])
      const base = `capture-${String(captures.length + 1).padStart(2, '0')}-${capture.snapshot.view_id}`
      downloadBlob(capture.image, `${base}.png`)
      downloadSnapshot(capture.snapshot, `${base}.json`)
      setStatus(`Captured ${capture.snapshot.view_id}`)
    } catch (error) { setSpatialError(error instanceof Error ? error.message : 'Unable to capture the view.') }
    finally { setCaptureBusy(false) }
  }
  const captureSavedViews = async () => {
    if (!rendererRef.current || !cameraRef.current || !flyToRef.current) return setSpatialError('The viewer is not ready to capture saved views.')
    setCaptureBusy(true)
    try {
      for (const [index, anchor] of anchors.entries()) {
        await flyToRef.current(anchor)
        await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()))
        const capture = await captureScene(rendererRef.current!, cameraRef.current!, anchor.id)
        setCaptures((current) => [...current, capture.snapshot])
        const base = `capture-${String(index + 1).padStart(2, '0')}-${anchor.id}`
        downloadBlob(capture.image, `${base}.png`)
        downloadSnapshot(capture.snapshot, `${base}.json`)
      }
      setStatus(`Captured ${anchors.length} saved views`)
    } catch (error) { setSpatialError(error instanceof Error ? error.message : 'Unable to capture saved views.') }
    finally { setCaptureBusy(false) }
  }
  const restoreSnapshot = (snapshot: CameraSnapshot) => {
    if (!cameraRef.current) return
    restoreCameraSnapshot(cameraRef.current, snapshot)
    lookRef.current = { yaw: cameraRef.current.rotation.y, pitch: THREE.MathUtils.clamp(cameraRef.current.rotation.x, -MAX_PITCH, MAX_PITCH) }
    setStatus(`Restored ${snapshot.view_id}`)
  }
  const logView = () => {
    if (!cameraRef.current) return
    const forward = new THREE.Vector3()
    cameraRef.current.getWorldDirection(forward)
    const target = cameraRef.current.position.clone().add(forward)
    const round = (value: THREE.Vector3) => value.toArray().map((item) => Number(item.toFixed(5)))
    console.log('Anchor (viewer space):', JSON.stringify({ id: 'view', name: 'New view', position: round(cameraRef.current.position), target: round(target) }, null, 2))
    setStatus('Logged new view to the console')
  }
  const beginPlacement = (label: string) => {
    const normalized = label.trim().toLowerCase()
    setPlacementLabel(normalized)
    setStatus(`Click the floor to place ${normalized}`)
  }
  const focusRegistered = (object: SpatialObject) => {
    setSelectedRegisteredObjectId(object.object_id)
    void flyToRef.current?.({ id: object.object_id, name: object.label, position: [object.position[0], object.position[1] + 0.65, object.position[2] + 1.2], target: object.position })
  }

  return (
    <main className="app-shell">
      <TopNav sceneName={selectedScene.label} backendConnected={backendConnected} splatReady={splatReady} onReset={() => resetViewRef.current?.()} onOpenLibrary={onOpenLibrary} />

      <div className={`sidebar sidebar--left${explorerCollapsed ? ' sidebar--left-collapsed' : ''}`}>
        {spatialIndex !== null && <ObjectExplorer index={spatialIndex} selectedObjectId={selectedObjectId} onSelect={(id) => { setSelectedObjectId(id); if (!id) setStatus('Ready') }} />}
        <SceneExplorer
          annotations={groundTruth}
          selectedId={selectedGroundTruthId}
          loading={groundTruthLoading}
          error={groundTruthError}
          onSelect={(id) => {
            setSelectedGroundTruthId(id)
            const annotation = groundTruth.find((item) => item.id === id)
            if (annotation) flyToAnnotation(annotation)
          }}
          onFocus={flyToAnnotation}
          categoryColors={manualColors}
          onCategoryColor={setCategoryColor}
          collapsed={explorerCollapsed}
          onToggleCollapsed={() => setExplorerCollapsed((collapsed) => !collapsed)}
        />
      </div>

      <section className="stage" aria-label="3D scene">
        <div ref={containerRef} className="stage__canvas" />
        <StageToolbar
          showBoxes={showBoxes}
          showLabels={showLabels}
          showLasers={showLasers}
          hasHighlights={highlightedIds.size > 0 || spatialEdges.length > 0}
          splatGlow={splatGlow}
          splatGlowStatus={gaussian.status}
          splatGlowDetail={gaussian.reason}
          highlightedSplats={gaussian.highlightedSplats}
          splatGlowTruncated={gaussian.truncated}
          onToggleBoxes={() => setShowBoxes((value) => !value)}
          onToggleLabels={() => setShowLabels((value) => !value)}
          onToggleLasers={() => setShowLasers((value) => !value)}
          onToggleSplatGlow={() => setSplatGlow((value) => !value)}
          onClearHighlights={clearHighlights}
        />
        <div className="stage__toasts">
          {spatialError && <div className="toast error" role="alert">Spatial index unavailable: {spatialError}</div>}
          {placementLabel && <div className="toast placement-hint" role="status">Click the floor to place <strong>{placementLabel}</strong><button type="button" className="icon-btn" onClick={() => setPlacementLabel(null)} aria-label="Cancel placement">×</button></div>}
        </div>
        <DebugDrawer
          anchors={anchors}
          open={debugOpen}
          captures={captures}
          captureBusy={captureBusy}
          rotationX={rotationX}
          orientations={ORIENTATIONS}
          registeredObjects={registeredObjects}
          selectedRegisteredObjectId={selectedRegisteredObjectId}
          sceneCatalog={sceneCatalog}
          groundTruthAnnotations={groundTruth}
          selectedGroundTruthId={selectedGroundTruthId}
          selectedGroundTruthAnchorId={selectedGroundTruthAnchorId}
          onToggle={() => setDebugOpen((value) => !value)}
          onFlyTo={(anchor) => void flyToRef.current?.(anchor)}
          onLogView={logView}
          onRotationChange={setRotationX}
          onCaptureCurrent={() => void captureCurrentView()}
          onCaptureSaved={() => void captureSavedViews()}
          onRestore={restoreSnapshot}
          onExportCatalog={exportSceneCatalog}
          onBeginPlacement={beginPlacement}
          onFocusRegistered={focusRegistered}
          onExportRegistered={exportRegisteredObjects}
          onSelectGroundTruth={setSelectedGroundTruthId}
          onSelectGroundTruthAnchor={setSelectedGroundTruthAnchorId}
        />
      </section>

      <div className="sidebar sidebar--right">
        <PhantomChat
          key={chatEpoch}
          selectedObjectId={selectedGroundTruthId}
          selectedObjectLabel={selectedAnnotation?.label ?? null}
          annotations={groundTruth}
          onResults={applyQueryResults}
          onFlyTo={(annotation) => flyToAnnotation(annotation, { farther: true })}
          sceneId={selectedScene.id}
          cameraDistance={cameraDistance}
          onCameraDistanceChange={changeCameraDistance}
          onCameraDistanceCommit={commitCameraDistance}
        />
      </div>

      <footer className="statusbar">
        <ControlsGuide />
      </footer>

      {(splatLoadError !== null || groundTruthError !== null || !splatReady || groundTruthLoading) && (
        <LoadingScreen
          overlay
          title={`Opening ${selectedScene.label}`}
          steps={loadSteps}
          error={splatLoadError ?? groundTruthError}
          onRetry={onReload}
          onBack={onOpenLibrary}
        />
      )}
    </main>
  )
}

const sceneLabel = (sceneId: string) => {
  const head = sceneId.split('_')[0]
  return /^\d+$/.test(head) ? `Scene ${head}` : sceneId
}

const noop = () => {}

interface ViewerProps {
  sceneId: string
  /** True when this is the default scene, which may send the user to the library if it cannot be opened. */
  guardDefaultScene: boolean
  /** True only for the root route (`#/`), where the scene list is checked before the scene opens. */
  isRootRoute: boolean
  /** Opens the scene library (`#/scenes`). */
  onOpenLibrary?: () => void
  /** The default scene is missing, not ready, or failed with an error that retrying cannot fix. */
  onDefaultSceneUnavailable?: () => void
}

/**
 * Opens one scene: wakes the backend, fetches the download links, then mounts the viewer (which loads the splat and
 * the annotations). Everything the user sees while waiting comes from the same five-step LoadingScreen.
 */
export function Viewer({ sceneId, guardDefaultScene, isRootRoute, onOpenLibrary, onDefaultSceneUnavailable }: ViewerProps) {
  const loader = useSceneAssets(sceneId)
  useDefaultSceneGuard({
    enabled: guardDefaultScene,
    isRootRoute,
    sceneId,
    assetsPhase: loader.phase,
    assetsCanRetry: loader.canRetry,
    onUnavailable: onDefaultSceneUnavailable ?? noop,
  })
  const [generation, setGeneration] = useState(0)
  // Leaving a scene drops its cached downloads, so nothing from it can reach the next one.
  useEffect(() => () => clearAssetCache(), [sceneId])

  const reload = useCallback(() => {
    loader.ensureFresh(true).then(
      () => setGeneration((value) => value + 1),
      () => loader.retry(),
    )
  }, [loader])

  if (loader.phase !== 'ready' || !loader.assets) {
    const failed = loader.phase === 'error'
    const waking = loader.wait?.waking === true
    const steps: LoadStep[] = [
      {
        id: 'backend',
        label: 'Connecting to the backend',
        status: failed && loader.failedAt === 'backend' ? 'error' : loader.phase === 'backend' ? 'active' : 'done',
        detail: waking
          ? `Still waking up (try ${loader.wait?.attempt} of ${loader.wait?.attempts}). A free server sleeps when idle and can take about a minute.`
          : undefined,
        progress: loader.phase === 'backend' && !failed ? null : undefined,
      },
      {
        id: 'assets',
        label: 'Fetching the scene links',
        status: failed && loader.failedAt === 'assets' ? 'error' : loader.phase === 'assets' ? 'active' : 'pending',
        progress: loader.phase === 'assets' ? null : undefined,
      },
      { id: 'splat', label: 'Loading the Gaussian scene', status: 'pending' },
      { id: 'metadata', label: 'Loading objects and annotations', status: 'pending' },
      { id: 'ready', label: 'Ready', status: 'pending' },
    ]
    return (
      <LoadingScreen
        title={`Opening ${sceneLabel(sceneId)}`}
        steps={steps}
        error={loader.error}
        onRetry={loader.canRetry ? loader.retry : undefined}
        onBack={onOpenLibrary}
      />
    )
  }

  return (
    <SceneView
      key={generation}
      scene={{ id: sceneId, label: sceneLabel(sceneId) }}
      assets={loader.assets}
      ensureFresh={loader.ensureFresh}
      onOpenLibrary={onOpenLibrary}
      onReload={reload}
    />
  )
}
