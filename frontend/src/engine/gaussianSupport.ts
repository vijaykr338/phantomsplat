import type { Vec3 } from '../spatial/objectTypes'

/**
 * Which Gaussians (splats) belong to which annotated object.
 *
 * There is no precomputed `gaussian_supports.bin` in this repository, so the index is derived from the splat array
 * the viewer is actually rendering: the Gaussian index IS Spark's own index, which removes any risk of an offline
 * file listing indices in a different order than the loaded PLY.
 *
 * Membership rule (disclosed in the UI): a splat belongs to the annotation whose box contains its centre. A splat
 * inside several boxes goes to the SMALLEST one, so a bowl on a table owns its own splats and the table keeps the
 * rest. Every splat has at most one owner, so two highlighted objects can never fight over a colour.
 * This is a rendering mask for visualisation only; it never feeds a spatial answer.
 */
export interface SupportBox {
  id: string
  min: Vec3
  max: Vec3
}

export interface GaussianSupport {
  numSplats: number
  /** Object ids, ordered from the smallest box to the largest. `owner` values index into this array. */
  objectIds: string[]
  /** For each splat, the index into `objectIds` of its owner, or -1 when no annotation contains it. */
  owner: Int32Array
  /** Splats owned by each object. */
  counts: Uint32Array
}

type VisitCentre = (index: number, x: number, y: number, z: number) => void

const MAX_CELLS = 2_000_000

export function buildGaussianSupport(
  numSplats: number,
  forEachCentre: (visit: VisitCentre) => void,
  boxes: SupportBox[],
  options: { padding?: number; cellSize?: number } = {},
): GaussianSupport {
  const padding = options.padding ?? 0.02
  const volume = (box: SupportBox) => (box.max[0] - box.min[0]) * (box.max[1] - box.min[1]) * (box.max[2] - box.min[2])
  const usable = boxes
    .filter((box) => [...box.min, ...box.max].every(Number.isFinite) && volume(box) > 0)
    .sort((a, b) => volume(a) - volume(b) || a.id.localeCompare(b.id))

  const owner = new Int32Array(numSplats).fill(-1)
  const counts = new Uint32Array(usable.length)
  const objectIds = usable.map((box) => box.id)
  if (usable.length === 0 || numSplats === 0) return { numSplats, objectIds, owner, counts }

  // Padded bounds, flat for speed.
  const lo = new Float64Array(usable.length * 3)
  const hi = new Float64Array(usable.length * 3)
  usable.forEach((box, b) => {
    for (let axis = 0; axis < 3; axis += 1) {
      lo[b * 3 + axis] = box.min[axis] - padding
      hi[b * 3 + axis] = box.max[axis] + padding
    }
  })

  // Uniform grid over the union of the boxes; each cell lists the boxes touching it, smallest box first.
  const origin = [Infinity, Infinity, Infinity]
  const far = [-Infinity, -Infinity, -Infinity]
  for (let b = 0; b < usable.length; b += 1) {
    for (let axis = 0; axis < 3; axis += 1) {
      origin[axis] = Math.min(origin[axis], lo[b * 3 + axis])
      far[axis] = Math.max(far[axis], hi[b * 3 + axis])
    }
  }
  let cell = options.cellSize ?? 0.5
  const dimsFor = (size: number) => origin.map((start, axis) => Math.max(1, Math.ceil((far[axis] - start) / size)))
  let dims = dimsFor(cell)
  while (dims[0] * dims[1] * dims[2] > MAX_CELLS) {
    cell *= 1.5
    dims = dimsFor(cell)
  }
  const [dx, dy, dz] = dims
  const cells: Array<number[] | undefined> = new Array(dx * dy * dz)
  const clamp = (value: number, max: number) => Math.min(max - 1, Math.max(0, value))
  for (let b = 0; b < usable.length; b += 1) {
    const [x0, y0, z0] = [0, 1, 2].map((axis) => clamp(Math.floor((lo[b * 3 + axis] - origin[axis]) / cell), dims[axis]))
    const [x1, y1, z1] = [0, 1, 2].map((axis) => clamp(Math.floor((hi[b * 3 + axis] - origin[axis]) / cell), dims[axis]))
    for (let z = z0; z <= z1; z += 1) {
      for (let y = y0; y <= y1; y += 1) {
        for (let x = x0; x <= x1; x += 1) {
          const key = x + dx * (y + dy * z)
          const list = cells[key]
          if (list) list.push(b)
          else cells[key] = [b]
        }
      }
    }
  }

  forEachCentre((index, x, y, z) => {
    const ix = Math.floor((x - origin[0]) / cell)
    const iy = Math.floor((y - origin[1]) / cell)
    const iz = Math.floor((z - origin[2]) / cell)
    if (ix < 0 || iy < 0 || iz < 0 || ix >= dx || iy >= dy || iz >= dz) return
    const list = cells[ix + dx * (iy + dy * iz)]
    if (!list) return
    for (let i = 0; i < list.length; i += 1) {
      const b = list[i]
      const o = b * 3
      if (x >= lo[o] && x <= hi[o] && y >= lo[o + 1] && y <= hi[o + 1] && z >= lo[o + 2] && z <= hi[o + 2]) {
        owner[index] = b
        counts[b] += 1
        return
      }
    }
  })
  return { numSplats, objectIds, owner, counts }
}

/** Splat indices owned by any of `ownerIndexes`, in ascending order, at most `limit` of them. */
export function splatsOwnedBy(support: GaussianSupport, ownerIndexes: ReadonlySet<number>, limit = Infinity): Uint32Array {
  let total = 0
  for (const index of ownerIndexes) total += support.counts[index] ?? 0
  const out = new Uint32Array(Math.min(total, limit))
  let written = 0
  for (let i = 0; i < support.owner.length && written < out.length; i += 1) {
    if (ownerIndexes.has(support.owner[i])) out[written++] = i
  }
  return out
}

export function ownerIndexOf(support: GaussianSupport, objectId: string): number {
  return support.objectIds.indexOf(objectId)
}