import * as THREE from 'three'
import { Line2 } from 'three/examples/jsm/lines/Line2.js'
import { LineGeometry } from 'three/examples/jsm/lines/LineGeometry.js'
import { LineMaterial } from 'three/examples/jsm/lines/LineMaterial.js'
import { makeLabelSprite } from '../ground-truth/GroundTruthOverlay'
import { midpoint, type LaserSegment } from './queryViz'

function disposeObject(object: THREE.Object3D) {
  object.traverse((node) => {
    if (node instanceof Line2) {
      node.geometry.dispose()
      node.material.dispose()
    }
    if (node instanceof THREE.Sprite) {
      node.material.map?.dispose()
      node.material.dispose()
    }
  })
}

/** Replace the contents of `group` with a glowing dashed line per segment and a badge at each flagged midpoint. */
export function rebuildLaserLines(group: THREE.Group, segments: LaserSegment[], size: THREE.Vector2): void {
  group.children.forEach(disposeObject)
  group.clear()

  for (const segment of segments) {
    const geometry = new LineGeometry()
    geometry.setPositions([...segment.from, ...segment.to])

    // A wide, faint additive line underneath gives the glow; the dashed core sits on top.
    const halo = new Line2(
      geometry,
      new LineMaterial({
        color: new THREE.Color(segment.color).getHex(),
        linewidth: 7,
        transparent: true,
        opacity: 0.18,
        depthTest: false,
        blending: THREE.AdditiveBlending,
        resolution: size,
      }),
    )
    halo.renderOrder = 40

    const core = new Line2(
      geometry.clone(),
      new LineMaterial({
        color: new THREE.Color(segment.color).getHex(),
        linewidth: 2.5,
        dashed: true,
        dashSize: 0.14,
        gapSize: 0.09,
        transparent: true,
        opacity: 0.95,
        depthTest: false,
        resolution: size,
      }),
    )
    core.computeLineDistances()
    core.renderOrder = 41
    group.add(halo, core)

    if (segment.badge) {
      const badge = makeLabelSprite(segment.label, segment.color)
      if (badge) {
        badge.position.set(...midpoint(segment.from, segment.to))
        badge.renderOrder = 42
        group.add(badge)
      }
    }
  }
}

/** Line widths are in pixels, so the materials need the current canvas size whenever it changes. */
export function setLaserResolution(group: THREE.Group, width: number, height: number): void {
  group.traverse((node) => {
    if (node instanceof Line2) node.material.resolution.set(width, height)
  })
}

export function disposeLaserLines(group: THREE.Group): void {
  group.children.forEach(disposeObject)
  group.clear()
}