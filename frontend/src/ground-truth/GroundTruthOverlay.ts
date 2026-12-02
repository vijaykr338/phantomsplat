import * as THREE from 'three'
import { MATCH_COLOR, MAX_LABELLED_OBJECTS, MUTED_COLOR, SELECTED_COLOR } from '../viewer/queryViz'
import type { GroundTruthAnnotation } from './types'

export interface GroundTruthOverlayOptions {
  group: THREE.Group
  annotations: GroundTruthAnnotation[]
  selectedId: string | null
  /** Ids highlighted without a group colour (the plain HIGHLIGHT action); drawn in the match colour. */
  highlightedIds?: Set<string>
  /** Per-object colour from the answer's highlight groups. Wins over everything but selection. */
  colorById?: ReadonlyMap<string, string>
  /** Manual colour per category label (set from the Scene Explorer swatches). */
  categoryColors?: Readonly<Record<string, string>>
  /** X-ray: draw every object's box, not just selected / highlighted / manually coloured ones. */
  showAll?: boolean
  /** Draw name labels on selected and highlighted objects. */
  showLabels?: boolean
  onSelect: (id: string) => void
}

function disposeChildren(group: THREE.Group) {
  group.children.forEach((child) => {
    child.traverse((node) => {
      if (node instanceof THREE.Mesh || node instanceof THREE.LineSegments) {
        node.geometry.dispose()
        if (Array.isArray(node.material)) node.material.forEach((material) => material.dispose())
        else node.material.dispose()
      }
      if (node instanceof THREE.Sprite) {
        node.material.map?.dispose()
        node.material.dispose()
      }
    })
  })
  group.clear()
}

/** The 12 edges of an axis-aligned box as 24 vertices (xyz triples), appended to `out`. */
function pushBoxEdges(out: number[], min: readonly number[], max: readonly number[]) {
  const [x0, y0, z0] = min
  const [x1, y1, z1] = max
  const corner = (i: number): [number, number, number] => [i & 1 ? x1 : x0, i & 2 ? y1 : y0, i & 4 ? z1 : z0]
  // Two corners share an edge when their indices differ in exactly one bit.
  for (let a = 0; a < 8; a += 1) {
    for (let bit = 1; bit < 8; bit <<= 1) {
      const b = a | bit
      if (b !== a && (a & bit) === 0) out.push(...corner(a), ...corner(b))
    }
  }
}

interface WireBatch {
  positions: number[]
  colors: number[]
}

function pushWire(batch: WireBatch, annotation: GroundTruthAnnotation, color: THREE.Color) {
  const before = batch.positions.length
  pushBoxEdges(batch.positions, annotation.min, annotation.max)
  for (let i = before; i < batch.positions.length; i += 3) batch.colors.push(color.r, color.g, color.b)
}

function wireMesh(batch: WireBatch, opacity: number): THREE.LineSegments | null {
  if (batch.positions.length === 0) return null
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(batch.positions, 3))
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(batch.colors, 3))
  const lines = new THREE.LineSegments(
    geometry,
    new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity, depthTest: false }),
  )
  lines.renderOrder = 30
  return lines
}

export function rebuildGroundTruthOverlay({
  group,
  annotations,
  selectedId,
  highlightedIds = new Set(),
  colorById = new Map(),
  categoryColors = {},
  showAll = false,
  showLabels = true,
  onSelect,
}: GroundTruthOverlayOptions): void {
  disposeChildren(group)
  let labelled = 0
  // Every visible box goes into one of two merged line meshes (two draw calls however many objects there are).
  const strong: WireBatch = { positions: [], colors: [] } // selected, highlighted, manually coloured
  const dim: WireBatch = { positions: [], colors: [] } // the X-ray background

  annotations.forEach((annotation) => {
    const size = new THREE.Vector3(
      annotation.max[0] - annotation.min[0],
      annotation.max[1] - annotation.min[1],
      annotation.max[2] - annotation.min[2],
    )
    const center = new THREE.Vector3(
      (annotation.max[0] + annotation.min[0]) / 2,
      (annotation.max[1] + annotation.min[1]) / 2,
      (annotation.max[2] + annotation.min[2]) / 2,
    )
    const isSelected = annotation.id === selectedId
    const groupColor = colorById.get(annotation.id)
    const isHighlighted = !isSelected && (groupColor !== undefined || highlightedIds.has(annotation.id))
    const manualColor = categoryColors[annotation.label]

    // Hitboxes exist only for picking. They are never drawn (visible = false), but three's raycaster still tests
    // them, so every object stays clickable without paying a transparent draw call per object per frame.
    const hitbox = new THREE.Mesh(new THREE.BoxGeometry(size.x, size.y, size.z), new THREE.MeshBasicMaterial())
    hitbox.visible = false
    hitbox.position.copy(center)
    hitbox.userData.groundTruthId = annotation.id
    hitbox.userData.isHitbox = true
    hitbox.userData.onGroundTruthSelect = onSelect
    group.add(hitbox)

    const emphasised = isSelected || isHighlighted || manualColor !== undefined
    if (!showAll && !emphasised) return

    const color = isSelected
      ? SELECTED_COLOR
      : (groupColor ?? (highlightedIds.has(annotation.id) ? MATCH_COLOR : (manualColor ?? MUTED_COLOR)))
    pushWire(emphasised ? strong : dim, annotation, new THREE.Color(color))

    // Only selected and highlighted objects are labelled; labelling every box buries the scene.
    if (!showLabels || !(isSelected || isHighlighted) || labelled >= MAX_LABELLED_OBJECTS) return
    const label = makeLabelSprite(`${annotation.label} · #${annotation.id}`, color)
    if (!label) return
    label.position.set(annotation.center[0], annotation.max[1] + 0.2, annotation.center[2])
    label.renderOrder = 31
    group.add(label)
    labelled += 1
  })

  const dimLines = wireMesh(dim, 0.35)
  const strongLines = wireMesh(strong, 1)
  if (dimLines) group.add(dimLines)
  if (strongLines) group.add(strongLines)
}
/** Rounded dark pill with light text, sized to fit the text. Returns null without a 2D canvas. */
export function makeLabelSprite(text: string, color: string): THREE.Sprite | null {
  const scale = 2
  const fontPx = 28 * scale
  const padX = 14 * scale
  const height = 44 * scale
  const probe = document.createElement('canvas').getContext('2d')
  if (!probe) return null
  const font = `600 ${fontPx}px Inter, system-ui, sans-serif`
  probe.font = font
  const width = Math.ceil(probe.measureText(text).width + padX * 2)

  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext('2d')
  if (!context) return null
  context.fillStyle = 'rgba(12, 12, 20, 0.82)'
  context.beginPath()
  context.roundRect(0, 0, width, height, height / 2)
  context.fill()
  context.strokeStyle = color
  context.lineWidth = 2 * scale
  context.stroke()
  context.font = font
  context.fillStyle = color
  context.textBaseline = 'middle'
  context.fillText(text, padX, height / 2 + scale)

  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
    map: new THREE.CanvasTexture(canvas),
    transparent: true,
    depthTest: false,
  }))
  const worldHeight = 0.11
  sprite.scale.set(worldHeight * (width / height), worldHeight, 1)
  return sprite
}