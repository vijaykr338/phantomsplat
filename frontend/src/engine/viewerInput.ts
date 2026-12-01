import * as THREE from 'three'

export const MAX_PITCH = THREE.MathUtils.degToRad(85)
/** A press-and-release that moves less than this many pixels counts as a click. */
export const CLICK_MOVE_THRESHOLD_PX = 4

const MOVEMENT_KEYS = new Set([
  'w', 'a', 's', 'd', 'q', 'e', 'shift', 'arrowup', 'arrowleft', 'arrowdown', 'arrowright',
])

export function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return (
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement ||
    target.isContentEditable
  )
}

export interface PointerInputDeps {
  el: HTMLCanvasElement
  camera: THREE.PerspectiveCamera
  look: { current: { yaw: number; pitch: number } }
  getPlacementLabel: () => string | null
  isGroundTruthVisible: () => boolean
  /** Objects to raycast for selection (hitboxes only). */
  getPickTargets: () => THREE.Object3D[]
  onPlace: (position: [number, number, number], label: string) => void
  onSelect: (id: string) => void
  onStatus: (status: string) => void
  /** Called when the user takes control of the camera (drag, wheel). */
  onUserControl?: () => void
  /** Called when text focus is dropped because the scene was pressed. */
  onReleaseFocus?: () => void
}

function raycastAt(
  el: HTMLElement,
  camera: THREE.Camera,
  clientX: number,
  clientY: number,
): THREE.Raycaster {
  const rect = el.getBoundingClientRect()
  const ndc = new THREE.Vector2(
    ((clientX - rect.left) / rect.width) * 2 - 1,
    -((clientY - rect.top) / rect.height) * 2 + 1,
  )
  const raycaster = new THREE.Raycaster()
  raycaster.setFromCamera(ndc, camera)
  return raycaster
}

export function attachPointerInput(deps: PointerInputDeps): () => void {
  const { el, camera, look } = deps
  let dragging = false
  let pending: { x: number; y: number; label: string } | null = null

  const onPointerDown = (event: PointerEvent) => {
    // Hand keyboard focus back to the scene so typing stops and look/move works.
    const active = document.activeElement
    if (active instanceof HTMLElement && active !== document.body && active !== el) {
      active.blur()
      deps.onReleaseFocus?.()
    }
    el.focus({ preventScroll: true })

    deps.onUserControl?.()
    const label = deps.getPlacementLabel()
    if (label) {
      pending = { x: event.clientX, y: event.clientY, label }
    } else if (deps.isGroundTruthVisible()) {
      const raycaster = raycastAt(el, camera, event.clientX, event.clientY)
      const hit = raycaster.intersectObjects(deps.getPickTargets(), true)[0]
      const id = hit?.object.userData.groundTruthId
      if (typeof id === 'string') {
        deps.onSelect(id)
        deps.onStatus(`Selected ground truth #${id}`)
      }
    }
    // Always start the drag, so selecting or placing never kills mouse look.
    dragging = true
    el.setPointerCapture(event.pointerId)
    el.style.cursor = 'grabbing'
  }

  const onPointerMove = (event: PointerEvent) => {
    if (!dragging) return
    look.current.yaw -= event.movementX * 0.003
    look.current.pitch = THREE.MathUtils.clamp(
      look.current.pitch - event.movementY * 0.003,
      -MAX_PITCH,
      MAX_PITCH,
    )
  }

  const onPointerUp = (event: PointerEvent) => {
    dragging = false
    if (el.hasPointerCapture(event.pointerId)) el.releasePointerCapture(event.pointerId)
    el.style.cursor = 'grab'

    const placement = pending
    pending = null
    // Place only on a stationary click; a drag is for looking around.
    if (
      placement &&
      event.type === 'pointerup' &&
      deps.getPlacementLabel() === placement.label &&
      Math.hypot(event.clientX - placement.x, event.clientY - placement.y) <= CLICK_MOVE_THRESHOLD_PX
    ) {
      const raycaster = raycastAt(el, camera, event.clientX, event.clientY)
      const hit = new THREE.Vector3()
      if (raycaster.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), hit)) {
        deps.onPlace(hit.toArray() as [number, number, number], placement.label)
      }
    }
  }

  const onWheel = (event: WheelEvent) => {
    event.preventDefault()
    deps.onUserControl?.()
    const forward = new THREE.Vector3()
    camera.getWorldDirection(forward)
    camera.position.addScaledVector(forward, -event.deltaY * 0.002)
  }

  el.tabIndex = -1
  el.style.outline = 'none'
  el.addEventListener('pointerdown', onPointerDown)
  el.addEventListener('pointermove', onPointerMove)
  el.addEventListener('pointerup', onPointerUp)
  el.addEventListener('pointercancel', onPointerUp)
  el.addEventListener('wheel', onWheel, { passive: false })

  return () => {
    el.removeEventListener('pointerdown', onPointerDown)
    el.removeEventListener('pointermove', onPointerMove)
    el.removeEventListener('pointerup', onPointerUp)
    el.removeEventListener('pointercancel', onPointerUp)
    el.removeEventListener('wheel', onWheel)
  }
}

export function attachKeyboardInput(onMoveKey?: () => void) {
  const pressedKeys = new Set<string>()

  const handleKeyDown = (event: KeyboardEvent) => {
    if (isEditableTarget(event.target)) return
    if (event.ctrlKey || event.metaKey || event.altKey) return
    const key = event.key.toLowerCase()
    if (MOVEMENT_KEYS.has(key)) {
      event.preventDefault()
      pressedKeys.add(key)
      if (key !== 'shift') onMoveKey?.()
    }
  }
  const handleKeyUp = (event: KeyboardEvent) => {
    pressedKeys.delete(event.key.toLowerCase())
  }
  const clear = () => pressedKeys.clear()
  // Moving into a text field must not leave movement keys stuck.
  const handleFocusIn = (event: FocusEvent) => {
    if (isEditableTarget(event.target)) pressedKeys.clear()
  }

  window.addEventListener('keydown', handleKeyDown)
  window.addEventListener('keyup', handleKeyUp)
  window.addEventListener('blur', clear)
  window.addEventListener('focusin', handleFocusIn)

  return {
    pressedKeys,
    detach: () => {
      window.removeEventListener('keydown', handleKeyDown)
      window.removeEventListener('keyup', handleKeyUp)
      window.removeEventListener('blur', clear)
      window.removeEventListener('focusin', handleFocusIn)
    },
  }
}
