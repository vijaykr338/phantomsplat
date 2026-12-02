import { useEffect, useRef, type MutableRefObject } from 'react'
import * as THREE from 'three'
import { SparkRenderer, SplatMesh } from '@sparkjsdev/spark'
import type { Anchor } from '../anchors'
import { attachKeyboardInput, attachPointerInput, MAX_PITCH } from '../engine/viewerInput'

export { MAX_PITCH }
const MAX_PIXEL_RATIO = 1.5
const SPLAT_MAX_STD_DEV = Math.sqrt(6)
const SPLAT_MIN_ALPHA = 1 / 255
/** After this long without camera movement, rendering drops to IDLE_FRAME_MS per frame. */
const IDLE_AFTER_MS = 1000
const IDLE_FRAME_MS = 100

export const START_POSITION = new THREE.Vector3(0, 1.6, 9.5)
export const START_TARGET = new THREE.Vector3(0, 1.4, 10.5)

export const lookAnglesFrom = (from: THREE.Vector3, to: THREE.Vector3) => {
  const d = to.clone().sub(from)
  const len = d.length() || 1
  return {
    yaw: Math.atan2(-d.x, -d.z),
    pitch: Math.asin(THREE.MathUtils.clamp(d.y / len, -1, 1)),
  }
}

interface UseViewerEngineOptions {
  sceneUrl: string
  rotationX: number
  /**
   * When present, both the initial camera pose and Reset_View use it verbatim. It is already in
   * viewer space, so neither rotationX nor any scene transform is applied. Omitted for every scene
   * except the Default_Scene, which keeps its automatic framing.
   */
  openingView?: Anchor
  placementLabelRef: MutableRefObject<string | null>
  groundTruthVisibleRef: MutableRefObject<boolean>
  onPlace: (position: [number, number, number], label: string) => void
  onGroundTruthSelect: (id: string) => void
  onStatus: (status: string) => void
  onSplatReady: () => void
  /** Bytes received so far and the total when the server reports one. */
  onSplatProgress?: (loaded: number, total: number | null) => void
  /** The splat could not be downloaded or decoded (an expired link, a 404, a dropped connection). */
  onSplatError?: (error: unknown) => void
}

/** Open the app with `?perf` to see frames per second and draw calls on the viewer. Pointer events pass through it. */
function createPerfReadout(container: HTMLElement) {
  const element = document.createElement('div')
  element.setAttribute('aria-hidden', 'true')
  Object.assign(element.style, {
    position: 'absolute', right: '8px', top: '8px', zIndex: '5', padding: '4px 8px', pointerEvents: 'none',
    background: 'rgba(0,0,0,0.65)', color: '#86efac', font: '11px/1.4 ui-monospace, Consolas, monospace',
    whiteSpace: 'pre', borderRadius: '6px',
  })
  container.appendChild(element)
  let frames = 0
  let since = performance.now()
  return {
    frame(now: number, renderer: THREE.WebGLRenderer) {
      frames += 1
      if (now - since < 1000) return
      const { render, memory } = renderer.info
      element.textContent =
        `${((frames * 1000) / (now - since)).toFixed(0)} fps\n${render.calls} draw calls\n` +
        `${render.triangles} triangles\n${memory.geometries} geometries`
      frames = 0
      since = now
    },
    dispose() {
      element.remove()
    },
  }
}

export function useViewerEngine({
  sceneUrl,
  rotationX,
  openingView,
  placementLabelRef,
  groundTruthVisibleRef,
  onPlace,
  onGroundTruthSelect,
  onStatus,
  onSplatReady,
  onSplatProgress,
  onSplatError,
}: UseViewerEngineOptions) {
  const containerRef = useRef<HTMLDivElement>(null)
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null)
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null)
  const splatRef = useRef<SplatMesh | null>(null)
  const sceneRef = useRef<THREE.Scene | null>(null)
  const objectPointsGroupRef = useRef<THREE.Group | null>(null)
  const registeredMarkersGroupRef = useRef<THREE.Group | null>(null)
  const groundTruthGroupRef = useRef<THREE.Group | null>(null)
  const spatialEdgesGroupRef = useRef<THREE.Group | null>(null)
  const lookRef = useRef({ yaw: 0, pitch: 0 })
  const flyToRef = useRef<((anchor: Anchor) => Promise<void>) | null>(null)
  const resetViewRef = useRef<(() => void) | null>(null)

  const callbacksRef = useRef({ onPlace, onGroundTruthSelect, onStatus, onSplatReady, onSplatProgress, onSplatError })
  useEffect(() => {
    callbacksRef.current = { onPlace, onGroundTruthSelect, onStatus, onSplatReady, onSplatProgress, onSplatError }
  }, [onGroundTruthSelect, onPlace, onSplatReady, onStatus, onSplatProgress, onSplatError])

  useEffect(() => {
    const container = containerRef.current
    if (!container) return

    const scene = new THREE.Scene()
    scene.background = new THREE.Color('#101218')
    sceneRef.current = scene

    const camera = new THREE.PerspectiveCamera(60, 1, 0.01, 1000)
    camera.rotation.order = 'YXZ'
    // Computed once per mount; the initial pose and resetView() below both read these.
    const startPosition = openingView ? new THREE.Vector3(...openingView.position) : START_POSITION
    const startTarget = openingView ? new THREE.Vector3(...openingView.target) : START_TARGET
    camera.position.copy(startPosition)
    cameraRef.current = camera
    lookRef.current = lookAnglesFrom(startPosition, startTarget)

    const renderer = new THREE.WebGLRenderer({ antialias: false, preserveDrawingBuffer: true })
    // Splat rendering is fill-rate bound: 2x on a hi-DPI screen is 4x the pixels for little visible gain.
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, MAX_PIXEL_RATIO))
    renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.domElement.style.touchAction = 'none'
    renderer.domElement.style.cursor = 'grab'
    container.appendChild(renderer.domElement)
    rendererRef.current = renderer

    scene.add(new SparkRenderer({
      renderer,
      // Cheaper splats: a tighter kernel cutoff and dropping near-invisible splats are barely visible, and the
      // sort runs at most every 33 ms instead of after every frame.
      maxStdDev: SPLAT_MAX_STD_DEV,
      minAlpha: SPLAT_MIN_ALPHA,
      minSortIntervalMs: 33,
    }))
    const splat = new SplatMesh({
      url: sceneUrl,
      onProgress: (event: ProgressEvent) => {
        callbacksRef.current.onSplatProgress?.(event.loaded, event.lengthComputable && event.total > 0 ? event.total : null)
      },
      onLoad: () => {
        callbacksRef.current.onSplatReady()
        callbacksRef.current.onStatus('Ready')
      },
    })
    splat.rotation.x = rotationX
    scene.add(splat)
    splatRef.current = splat

    const objectPointsGroup = new THREE.Group()
    objectPointsGroup.rotation.x = rotationX
    scene.add(objectPointsGroup)
    objectPointsGroupRef.current = objectPointsGroup

    const registeredMarkersGroup = new THREE.Group()
    scene.add(registeredMarkersGroup)
    registeredMarkersGroupRef.current = registeredMarkersGroup

    const groundTruthGroup = new THREE.Group()
    scene.add(groundTruthGroup)
    groundTruthGroupRef.current = groundTruthGroup

    const spatialEdgesGroup = new THREE.Group()
    scene.add(spatialEdgesGroup)
    spatialEdgesGroupRef.current = spatialEdgesGroup

    const el = renderer.domElement
    let flyToFrame: number | null = null
    let flyToResolve: (() => void) | null = null
    // The user grabbing the camera wins over an in-flight fly-to.
    const cancelFlyTo = () => {
      if (flyToFrame !== null) cancelAnimationFrame(flyToFrame)
      flyToFrame = null
      const resolve = flyToResolve
      flyToResolve = null
      resolve?.()
    }
    const detachPointer = attachPointerInput({
      el,
      camera,
      look: lookRef,
      getPlacementLabel: () => placementLabelRef.current,
      isGroundTruthVisible: () => groundTruthVisibleRef.current,
      // Only the invisible hitboxes are pickable (not wireframes or labels).
      getPickTargets: () => groundTruthGroup.children.filter((c) => c.userData.isHitbox === true),
      onPlace: (position, label) => callbacksRef.current.onPlace(position, label),
      onSelect: (id) => callbacksRef.current.onGroundTruthSelect(id),
      onStatus: (status) => callbacksRef.current.onStatus(status),
      onUserControl: cancelFlyTo,
    })
    const { pressedKeys, detach: detachKeyboard } = attachKeyboardInput(cancelFlyTo)

    const resetView = () => {
      cancelFlyTo()
      camera.position.copy(startPosition)
      lookRef.current = lookAnglesFrom(startPosition, startTarget)
      callbacksRef.current.onStatus('Ready')
    }
    resetViewRef.current = resetView

    const flyTo = (anchor: Anchor): Promise<void> => new Promise((resolve) => {
      cancelFlyTo()
      flyToResolve = resolve
      const fromPos = camera.position.clone()
      const toPos = new THREE.Vector3(...anchor.position)
      const from = { ...lookRef.current }
      const to = lookAnglesFrom(toPos, new THREE.Vector3(...anchor.target))
      const yawDelta = Math.atan2(Math.sin(to.yaw - from.yaw), Math.cos(to.yaw - from.yaw))
      const startedAt = performance.now()
      callbacksRef.current.onStatus(`Flying to ${anchor.name}…`)

      const animate = (now: number) => {
        const p = Math.min((now - startedAt) / 900, 1)
        const eased = 1 - Math.pow(1 - p, 3)
        camera.position.lerpVectors(fromPos, toPos, eased)
        lookRef.current.yaw = from.yaw + yawDelta * eased
        lookRef.current.pitch = THREE.MathUtils.clamp(
          from.pitch + (to.pitch - from.pitch) * eased,
          -MAX_PITCH,
          MAX_PITCH,
        )
        if (p < 1) flyToFrame = requestAnimationFrame(animate)
        else {
          flyToFrame = null
          flyToResolve = null
          callbacksRef.current.onStatus(`Viewing ${anchor.name}`)
          resolve()
        }
      }
      flyToFrame = requestAnimationFrame(animate)
    })
    flyToRef.current = flyTo

    const resize = () => {
      const { clientWidth, clientHeight } = container
      if (clientWidth === 0 || clientHeight === 0) return
      camera.aspect = clientWidth / clientHeight
      camera.updateProjectionMatrix()
      renderer.setSize(clientWidth, clientHeight, false)
    }
    resize()
    const resizeObserver = new ResizeObserver(resize)
    resizeObserver.observe(container)

    // Idle throttle: a still camera renders at ~10 fps (enough for splat sorting, overlay changes and loading to
    // show up) instead of 60, which frees the GPU and main thread for the chat and the rest of the page.
    const perf = new URLSearchParams(window.location.search).has('perf') ? createPerfReadout(container) : null
    const lastPose = { x: NaN, y: NaN, z: NaN, rx: NaN, ry: NaN }
    let lastMotionAt = performance.now()
    let lastRenderAt = 0
    let splatLoaded = false
    splat.initialized.then(() => { splatLoaded = true }, () => undefined)
    // Input wakes the renderer at once, so the first frame of a drag never waits out an idle gap.
    const wake = () => { lastMotionAt = performance.now() }
    const wakeEvents = ['pointerdown', 'keydown', 'wheel'] as const
    wakeEvents.forEach((name) => window.addEventListener(name, wake, { passive: true }))

    renderer.setAnimationLoop(() => {
      const now = performance.now()
      const { yaw, pitch } = lookRef.current
      camera.rotation.set(pitch, yaw, 0)
      const forward = new THREE.Vector3(-Math.sin(yaw), 0, -Math.cos(yaw))
      const right = new THREE.Vector3(Math.cos(yaw), 0, -Math.sin(yaw))
      const movement = new THREE.Vector3()
      if (pressedKeys.has('w') || pressedKeys.has('arrowup')) movement.add(forward)
      if (pressedKeys.has('s') || pressedKeys.has('arrowdown')) movement.sub(forward)
      if (pressedKeys.has('d') || pressedKeys.has('arrowright')) movement.add(right)
      if (pressedKeys.has('a') || pressedKeys.has('arrowleft')) movement.sub(right)
      if (pressedKeys.has('e')) movement.y += 1
      if (pressedKeys.has('q')) movement.y -= 1
      if (movement.lengthSq() > 0) {
        movement.normalize().multiplyScalar(0.03 * (pressedKeys.has('shift') ? 3 : 1))
        camera.position.add(movement)
      }
      const moved =
        camera.position.x !== lastPose.x || camera.position.y !== lastPose.y || camera.position.z !== lastPose.z ||
        camera.rotation.x !== lastPose.rx || camera.rotation.y !== lastPose.ry
      if (moved) {
        lastPose.x = camera.position.x; lastPose.y = camera.position.y; lastPose.z = camera.position.z
        lastPose.rx = camera.rotation.x; lastPose.ry = camera.rotation.y
        lastMotionAt = now
      }
      const idle = splatLoaded && now - lastMotionAt > IDLE_AFTER_MS
      if (idle && now - lastRenderAt < IDLE_FRAME_MS) return
      lastRenderAt = now
      renderer.render(scene, camera)
      perf?.frame(now, renderer)
    })
    splat.initialized.catch((error: unknown) => {
      callbacksRef.current.onStatus('Unable to load scene')
      callbacksRef.current.onSplatError?.(error)
    })

    return () => {
      resizeObserver.disconnect()
      perf?.dispose()
      wakeEvents.forEach((name) => window.removeEventListener(name, wake))
      cancelFlyTo()
      renderer.setAnimationLoop(null)
      detachKeyboard()
      detachPointer()
      splat.dispose()
      renderer.dispose()
      renderer.domElement.remove()
      cameraRef.current = null
      rendererRef.current = null
      splatRef.current = null
      sceneRef.current = null
      objectPointsGroupRef.current = null
      registeredMarkersGroupRef.current = null
      groundTruthGroupRef.current = null
      spatialEdgesGroupRef.current = null
      flyToRef.current = null
      resetViewRef.current = null
    }
  }, [sceneUrl])

  return {
    containerRef,
    cameraRef,
    rendererRef,
    splatRef,
    sceneRef,
    objectPointsGroupRef,
    registeredMarkersGroupRef,
    groundTruthGroupRef,
    spatialEdgesGroupRef,
    lookRef,
    flyToRef,
    resetViewRef,
  }
}
