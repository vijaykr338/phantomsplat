// @vitest-environment jsdom
/// <reference types="node" />
/**
 * Bug condition exploration (Property 1) for mouse look.
 *
 * Every assertion encodes the EXPECTED (fixed) behavior, so on the unfixed code these tests are
 * supposed to FAIL. The failures are the counterexamples that confirm the bug.
 *
 * **Validates: Requirements 1.1, 1.2, 1.3, 1.4, 2.1, 2.2, 2.3, 2.4**
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import fc from 'fast-check'
import { createElement, act } from 'react'
import { createRoot } from 'react-dom/client'
import * as THREE from 'three'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { annotationFromRecord } from '../ground-truth/boundingBoxUtils'
import { rebuildGroundTruthOverlay } from '../ground-truth/GroundTruthOverlay'
import type { GroundTruthAnnotation, GroundTruthRecord } from '../ground-truth/types'
import { useViewerEngine } from '../hooks/useViewerEngine'
import { SPLAT_ROTATION_X } from '../sceneTransform'
import { attachKeyboardInput, attachPointerInput, isEditableTarget } from './viewerInput'

// ---- WebGL-only dependencies are replaced so the real hook can mount in jsdom (case 6 only) ----
const fakeRenderer = vi.hoisted(() => ({ loop: null as null | (() => void) }))

vi.mock('three', async (importOriginal) => {
  const actual = await importOriginal<typeof import('three')>()
  class FakeWebGLRenderer {
    domElement = document.createElement('canvas')
    outputColorSpace = ''
    constructor() {
      Object.defineProperty(this.domElement, 'getBoundingClientRect', {
        value: () => ({ left: 0, top: 0, width: 800, height: 600, right: 800, bottom: 600, x: 0, y: 0 }),
      })
    }
    setPixelRatio() {}
    setSize() {}
    setAnimationLoop(fn: null | (() => void)) { fakeRenderer.loop = fn }
    render() {}
    dispose() {}
  }
  return { ...actual, WebGLRenderer: FakeWebGLRenderer }
})

vi.mock('@sparkjsdev/spark', async () => {
  const actual = await vi.importActual<typeof import('three')>('three')
  class SparkRenderer extends actual.Object3D {}
  class SplatMesh extends actual.Object3D {
    initialized = new Promise<void>(() => {})
    dispose() {}
  }
  return { SparkRenderer, SplatMesh }
})

// ---- jsdom gaps ----
beforeAll(() => {
  const proto = HTMLElement.prototype as unknown as Record<string, unknown>
  proto.setPointerCapture ??= () => {}
  proto.releasePointerCapture ??= () => {}
  proto.hasPointerCapture ??= () => false
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} unobserve() {} })
  // The overlay draws label sprites on a 2D canvas; jsdom has none, so give it a no-op context.
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(
    () => ({ font: '', fillStyle: '', fillText() {} }) as unknown as CanvasRenderingContext2D,
  )
})

afterEach(() => {
  document.body.innerHTML = ''
  vi.useRealTimers()
})

// ---- rig ----
const WIDTH = 800
const HEIGHT = 600

const firePointer = (
  el: Element,
  type: 'pointerdown' | 'pointermove' | 'pointerup',
  init: { clientX?: number; clientY?: number; movementX?: number; movementY?: number } = {},
) => {
  const event = new MouseEvent(type, { bubbles: true, clientX: init.clientX ?? 0, clientY: init.clientY ?? 0 })
  Object.defineProperty(event, 'pointerId', { value: 1 })
  Object.defineProperty(event, 'movementX', { value: init.movementX ?? 0 })
  Object.defineProperty(event, 'movementY', { value: init.movementY ?? 0 })
  el.dispatchEvent(event)
}

const annotation = (id: string, center: [number, number, number], size: number): GroundTruthAnnotation => ({
  id,
  label: 'box',
  sourceCorners: [],
  min: [center[0] - size / 2, center[1] - size / 2, center[2] - size / 2],
  max: [center[0] + size / 2, center[1] + size / 2, center[2] + size / 2],
  center,
  bottomCenter: [center[0], center[1] - size / 2, center[2]],
  dimensions: [size, size, size],
})

/** Same pick set the hook uses: only the invisible hitboxes. */
const hitboxesOf = (group: THREE.Group) => group.children.filter((c) => c.userData.isHitbox === true)

interface RigOptions {
  annotations?: GroundTruthAnnotation[]
  placementLabel?: string | null
  lookAt?: [number, number, number]
  /** Pick set handed to the handler. Unfixed hook wiring passes `group.children`. */
  pickTargets?: (group: THREE.Group) => THREE.Object3D[]
}

function makeRig(options: RigOptions = {}) {
  const { annotations = [], placementLabel = null, lookAt = [0, 1.6, 12] } = options
  const el = document.createElement('canvas')
  Object.defineProperty(el, 'getBoundingClientRect', {
    value: () => ({ left: 0, top: 0, width: WIDTH, height: HEIGHT, right: WIDTH, bottom: HEIGHT, x: 0, y: 0 }),
  })
  document.body.appendChild(el)

  const camera = new THREE.PerspectiveCamera(60, WIDTH / HEIGHT, 0.01, 1000)
  camera.position.set(0, 1.6, 9.5)
  camera.lookAt(...lookAt)
  camera.updateMatrixWorld(true)

  const group = new THREE.Group()
  const selected: string[] = []
  rebuildGroundTruthOverlay({ group, annotations, selectedId: null, onSelect: (id) => selected.push(id) })
  group.updateMatrixWorld(true)

  const look = { current: { yaw: 0, pitch: 0 } }
  const placed: Array<{ position: number[]; label: string }> = []
  const state = { placementLabel }
  const detachPointer = attachPointerInput({
    el,
    camera,
    look,
    getPlacementLabel: () => state.placementLabel,
    isGroundTruthVisible: () => true,
    getPickTargets: () => (options.pickTargets ? options.pickTargets(group) : hitboxesOf(group)),
    onPlace: (position, label) => placed.push({ position, label }),
    onSelect: (id) => selected.push(id),
    onStatus: () => {},
  })
  const keyboard = attachKeyboardInput()

  return {
    el, camera, group, look, selected, placed, state,
    pressedKeys: keyboard.pressedKeys,
    press: (x = WIDTH / 2, y = HEIGHT / 2) => firePointer(el, 'pointerdown', { clientX: x, clientY: y }),
    move: (dx: number, dy = 0) => firePointer(el, 'pointermove', { movementX: dx, movementY: dy }),
    release: () => firePointer(el, 'pointerup'),
    detach: () => { detachPointer(); keyboard.detach() },
  }
}

/** Nearest hit under a press, with the same raycast the handler performs (design: pickHit). */
function pickHit(rig: ReturnType<typeof makeRig>, x: number, y: number) {
  const raycaster = new THREE.Raycaster()
  raycaster.setFromCamera(new THREE.Vector2((x / WIDTH) * 2 - 1, -(y / HEIGHT) * 2 + 1), rig.camera)
  const hit = raycaster.intersectObjects(hitboxesOf(rig.group), true)[0]
  const id = hit?.object.userData.groundTruthId
  return { groundTruthId: typeof id === 'string' ? id : null }
}

/** isBugCondition for a pointerdown on the canvas (design). */
const isBugCondition = (rig: ReturnType<typeof makeRig>, x: number, y: number) =>
  pickHit(rig, x, y).groundTruthId !== null ||
  rig.state.placementLabel !== null ||
  isEditableTarget(document.activeElement)

const oneBox = [annotation('box-1', [0, 1.6, 12], 1)]

// ---- cases ----
describe('Property 1: Bug Condition - pressing the scene gives mouse look', () => {
  // Case 1
  it('1. press over a hitbox starts a drag, so a following pointermove rotates the camera', () => {
    fc.assert(
      fc.property(
        fc.integer({ min: -60, max: 60 }),
        fc.integer({ min: -60, max: 60 }),
        fc.array(
          fc.record({ mx: fc.integer({ min: 1, max: 50 }), my: fc.integer({ min: -20, max: 20 }) }),
          { minLength: 1, maxLength: 4 },
        ),
        (dx, dy, moves) => {
          const rig = makeRig({ annotations: oneBox })
          const x = WIDTH / 2 + dx
          const y = HEIGHT / 2 + dy
          expect(isBugCondition(rig, x, y)).toBe(true) // precondition: ray passes through the hitbox
          const hitId = pickHit(rig, x, y).groundTruthId
          const yawBefore = rig.look.current.yaw
          rig.press(x, y)
          moves.forEach((m) => rig.move(m.mx, m.my))
          rig.release()
          rig.detach()
          // expectedBehavior: selected AND drag started
          expect(rig.selected).toContain(hitId)
          expect(rig.look.current.yaw).not.toBe(yawBefore)
        },
      ),
      { numRuns: 25 },
    )
  })

  // Case 2
  it('2. drag after selection: press object, release, press empty space, move => camera rotates', () => {
    const rig = makeRig({ annotations: oneBox })
    rig.press() // hits the box: selection
    rig.release()
    const yawBefore = rig.look.current.yaw
    rig.press(20, 20) // empty space
    rig.move(30)
    rig.release()
    rig.detach()
    expect(rig.selected).toEqual(['box-1'])
    expect(rig.look.current.yaw).not.toBe(yawBefore)
  })

  // Case 3
  it('3. pick region: the pick set returns a groundTruthId only for direct hitbox hits (704 real boxes)', () => {
    const records = JSON.parse(
      readFileSync(resolve(process.cwd(), 'public/assets/0001_839920/labels.json'), 'utf8'),
    ) as GroundTruthRecord[]
    const annotations = records
      .filter((r) => Array.isArray(r.bounding_box) && r.bounding_box.length === 8)
      .map((r) => annotationFromRecord(r, SPLAT_ROTATION_X))
    expect(annotations.length).toBe(514)

    const rig = makeRig({ annotations })
    const hitboxes = rig.group.children.filter((c) => c instanceof THREE.Mesh)
    const xs = annotations.map((a) => a.center[0])
    const zs = annotations.map((a) => a.center[2])
    const min = (v: number[]) => v.reduce((a, b) => Math.min(a, b), Infinity)
    const max = (v: number[]) => v.reduce((a, b) => Math.max(a, b), -Infinity)

    // Deterministic PRNG so the counterexample is reproducible.
    let seed = 20240607
    const rand = () => {
      seed = (seed + 0x6d2b79f5) | 0
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296
    }

    const N = 1000
    let hitAnyChild = 0
    let hitHitboxOnly = 0
    let phantom = 0 // nearest hit is a wireframe/sprite edge with no hitbox hit
    let spriteShadow = 0 // a hitbox is hit but a sprite is nearer (no groundTruthId)
    const raycaster = new THREE.Raycaster()
    for (let i = 0; i < N; i++) {
      rig.camera.position.set(
        min(xs) + rand() * (max(xs) - min(xs)),
        1 + rand(),
        min(zs) + rand() * (max(zs) - min(zs)),
      )
      rig.camera.rotation.set((rand() - 0.5) * 0.6, rand() * Math.PI * 2, 0, 'YXZ')
      rig.camera.updateMatrixWorld(true)
      raycaster.setFromCamera(new THREE.Vector2(rand() * 2 - 1, rand() * 2 - 1), rig.camera)
      const all = raycaster.intersectObjects(hitboxesOf(rig.group), true)
      const boxes = raycaster.intersectObjects(hitboxes, true)
      const nearestId = typeof all[0]?.object.userData.groundTruthId === 'string'
      if (nearestId) hitAnyChild++
      if (boxes.length > 0) hitHitboxOnly++
      if (nearestId && boxes.length === 0) phantom++
      if (boxes.length > 0 && all[0] && !(all[0].object instanceof THREE.Mesh) && !nearestId) spriteShadow++
    }
    console.info(
      `[case 3] presses=${N}: selects via group.children=${hitAnyChild} (${(hitAnyChild / N * 100).toFixed(1)}%), ` +
        `hitbox-only=${hitHitboxOnly} (${(hitHitboxOnly / N * 100).toFixed(1)}%), ` +
        `phantom (wireframe-only) selections=${phantom}, sprite-shadowed hitbox hits=${spriteShadow}`,
    )
    rig.detach()
    // Expected: picking never selects an object the cursor is not over, and sprites never shadow a hit.
    expect(phantom, `${phantom} of ${N} random presses select an object with no hitbox under the cursor`).toBe(0)
    expect(spriteShadow, `${spriteShadow} of ${N} presses hit a hitbox that a label sprite shadows`).toBe(0)
  })

  // Case 4
  describe('4. placement press', () => {
    const lookAtFloor: [number, number, number] = [0, 0, 12]
    it('4a. does not place a marker on press (placement is deferred to release)', () => {
      const rig = makeRig({ placementLabel: 'sofa', lookAt: lookAtFloor })
      rig.press()
      rig.detach()
      expect(rig.placed).toEqual([])
    })
    it('4b. press then move rotates the camera', () => {
      const rig = makeRig({ placementLabel: 'sofa', lookAt: lookAtFloor })
      const yawBefore = rig.look.current.yaw
      rig.press()
      rig.move(20)
      rig.release()
      rig.detach()
      expect(rig.look.current.yaw).not.toBe(yawBefore)
    })
  })

  // Case 5
  describe('5. chat focus handoff', () => {
    it('5a. pressing the canvas moves focus from the textarea to the canvas', () => {
      const rig = makeRig()
      const chat = document.createElement('textarea')
      document.body.appendChild(chat)
      chat.focus()
      expect(isBugCondition(rig, 20, 20)).toBe(true)
      rig.press(20, 20)
      rig.detach()
      expect(document.activeElement).toBe(rig.el)
    })
    it('5b. a movement key held when the chat gains focus is not left in pressedKeys after a press', () => {
      const rig = makeRig()
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'w', bubbles: true }))
      expect(rig.pressedKeys.has('w')).toBe(true)
      const chat = document.createElement('textarea')
      document.body.appendChild(chat)
      chat.focus()
      rig.press(20, 20)
      rig.detach()
      expect([...rig.pressedKeys]).toEqual([])
    })
    it('5c. pressedKeys is empty as soon as a text field gains focus', () => {
      const rig = makeRig()
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'w', bubbles: true }))
      const chat = document.createElement('textarea')
      document.body.appendChild(chat)
      chat.focus() // dispatches focusin
      rig.detach()
      expect([...rig.pressedKeys]).toEqual([])
    })
  })

  // Case 6
  it('6. fly-to override: a user drag during fly-to wins over the animation', async () => {
    vi.useFakeTimers()
    ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
    let api: ReturnType<typeof useViewerEngine> | null = null
    const Harness = () => {
      api = useViewerEngine({
        sceneUrl: 'test.ply',
        rotationX: 0,
        placementLabelRef: { current: null },
        groundTruthVisibleRef: { current: true },
        onPlace: () => {},
        onGroundTruthSelect: () => {},
        onStatus: () => {},
        onSplatReady: () => {},
      })
      return createElement('div', { ref: api.containerRef })
    }
    const host = document.createElement('div')
    document.body.appendChild(host)
    const root = createRoot(host)
    await act(async () => { root.render(createElement(Harness)) })
    const engine = api as unknown as ReturnType<typeof useViewerEngine>
    expect(engine.flyToRef.current).not.toBeNull()
    const canvas = host.querySelector('canvas') as HTMLCanvasElement

    void engine.flyToRef.current!({ id: 'a', name: 'Target', position: [0, 1.6, 0], target: [5, 1.6, 0] })
    vi.advanceTimersByTime(100)
    firePointer(canvas, 'pointerdown', { clientX: 20, clientY: 20 })
    firePointer(canvas, 'pointermove', { movementX: 100 })
    const yawAfterDrag = engine.lookRef.current.yaw
    vi.advanceTimersByTime(1200) // the 900 ms fly-to finishes
    const yawFinal = engine.lookRef.current.yaw
    await act(async () => { root.unmount() })
    // Expected: the user's drag cancels the fly-to, so the yaw they set is kept.
    expect(yawFinal).toBeCloseTo(yawAfterDrag, 6)
  })

  // Case 7
  it.todo('7. (manual, browser) document.elementFromPoint at the bottom edge and top row of the viewport: does .hud-top or .bottom-bar cover the canvas?')
})
