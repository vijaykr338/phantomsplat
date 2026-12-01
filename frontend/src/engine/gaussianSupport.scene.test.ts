import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { annotationFromRecord } from '../ground-truth/boundingBoxUtils'
import type { GroundTruthRecord } from '../ground-truth/types'
import { SPLAT_ROTATION_X } from '../sceneTransform'
import { buildGaussianSupport } from './gaussianSupport'

const SCENE = resolve(process.cwd(), 'public/assets/0001_839920')
const PLY = resolve(SCENE, '3dgs_compressed.ply')
const LABELS = resolve(SCENE, 'labels.json')

/**
 * Decode the splat centres of a SuperSplat "compressed PLY" (the format the scene files use): 256-splat chunks with
 * per-chunk min/max, and an 11-10-11 bit packed position per splat. Spark needs a Web Worker to do this, so the test
 * reads the file directly. Splat order is file order, the same order Spark indexes them in.
 */
function readCentres(file: Buffer): Float32Array {
  const marker = 'end_header\n'
  const headerEnd = file.indexOf(marker) + marker.length
  const header = file.subarray(0, headerEnd).toString('ascii')
  const chunks = Number(/element chunk (\d+)/.exec(header)?.[1])
  const count = Number(/element vertex (\d+)/.exec(header)?.[1])
  const chunkFloats = (header.match(/property float/g) ?? []).length
  const view = new DataView(file.buffer, file.byteOffset, file.byteLength)
  const vertexBase = headerEnd + chunks * chunkFloats * 4
  const centres = new Float32Array(count * 3)
  for (let i = 0; i < count; i += 1) {
    const chunk = headerEnd + (i >> 8) * chunkFloats * 4
    const [minX, minY, minZ, maxX, maxY, maxZ] = [0, 1, 2, 3, 4, 5].map((k) => view.getFloat32(chunk + k * 4, true))
    const packed = view.getUint32(vertexBase + i * 16, true)
    centres[i * 3] = minX + ((packed >>> 21) / 2047) * (maxX - minX)
    centres[i * 3 + 1] = minY + (((packed >>> 11) & 1023) / 1023) * (maxY - minY)
    centres[i * 3 + 2] = minZ + ((packed & 2047) / 2047) * (maxZ - minZ)
  }
  return centres
}

describe.skipIf(!existsSync(PLY) || !existsSync(LABELS))('Gaussian support on the Milano scene (0001_839920)', () => {
  const centres = readCentres(readFileSync(PLY))
  const count = centres.length / 3
  const records = JSON.parse(readFileSync(LABELS, 'utf8')) as GroundTruthRecord[]
  const annotations = records
    .filter((record) => Array.isArray(record.bounding_box) && record.bounding_box.length === 8)
    .map((record) => annotationFromRecord(record, SPLAT_ROTATION_X))
  // The viewer rotates the splat mesh about X by SPLAT_ROTATION_X.
  const cos = Math.cos(SPLAT_ROTATION_X)
  const sin = Math.sin(SPLAT_ROTATION_X)
  const support = buildGaussianSupport(
    count,
    (visit) => {
      for (let i = 0; i < count; i += 1) {
        const x = centres[i * 3]
        const y = centres[i * 3 + 1]
        const z = centres[i * 3 + 2]
        visit(i, x, y * cos - z * sin, y * sin + z * cos)
      }
    },
    annotations.map((a) => ({ id: a.id, min: a.min, max: a.max })),
  )

  it('lines the annotation boxes up with the rendered splats', () => {
    // A wrong transform or a wrong splat order would leave the boxes nearly empty.
    const owned = support.owner.reduce((sum, value) => sum + (value >= 0 ? 1 : 0), 0)
    expect(owned / count).toBeGreaterThan(0.3)
  })

  it('finds the splats of the demo table, and gives every splat at most one owner', () => {
    const table = support.objectIds.indexOf('141')
    expect(support.counts[table]).toBeGreaterThan(1000)
    expect(support.counts.reduce((sum, n) => sum + n, 0)).toBe(support.owner.filter((value) => value >= 0).length)
  })

  it('leaves splats well away from every annotation unowned', () => {
    const far = support.owner.some((owner, i) => owner < 0 && Math.abs(centres[i * 3]) < 1e6)
    expect(far).toBe(true)
  })
})