import { describe, expect, it } from 'vitest'
import fc from 'fast-check'
import { buildGaussianSupport, ownerIndexOf, splatsOwnedBy, type SupportBox } from './gaussianSupport'

type P = [number, number, number]

const box = (id: string, min: P, max: P): SupportBox => ({ id, min, max })
const visitor = (points: P[]) => (visit: (i: number, x: number, y: number, z: number) => void) =>
  points.forEach(([x, y, z], i) => visit(i, x, y, z))

describe('buildGaussianSupport', () => {
  const table = box('table', [0, 0, 0], [2, 1, 2])
  const bowl = box('bowl', [0.8, 0.7, 0.8], [1.2, 1.0, 1.2]) // sits inside the table's box

  it('gives each splat to the box that contains it, and -1 to splats outside every box', () => {
    const points: P[] = [[0.2, 0.2, 0.2], [5, 5, 5], [1.9, 0.5, 1.9]]
    const support = buildGaussianSupport(points.length, visitor(points), [table])
    expect([...support.owner]).toEqual([0, -1, 0])
    expect(support.counts[0]).toBe(2)
  })

  it('gives a splat inside two boxes to the smaller one, so the table keeps only the rest', () => {
    const points: P[] = [[1.0, 0.85, 1.0], [0.1, 0.1, 0.1]]
    const support = buildGaussianSupport(points.length, visitor(points), [table, bowl])
    expect(support.objectIds).toEqual(['bowl', 'table']) // smallest first
    expect(support.objectIds[support.owner[0]]).toBe('bowl')
    expect(support.objectIds[support.owner[1]]).toBe('table')
  })

  it('ignores degenerate and non-finite boxes instead of guessing geometry for them', () => {
    const flat = box('flat', [0, 0, 0], [1, 0, 1])
    const broken = box('broken', [0, 0, 0], [Number.NaN, 1, 1])
    const support = buildGaussianSupport(1, visitor([[0.5, 0, 0.5]]), [flat, broken])
    expect(support.objectIds).toEqual([])
    expect(support.owner[0]).toBe(-1)
  })

  it('handles no boxes and no splats', () => {
    expect(buildGaussianSupport(2, visitor([[0, 0, 0], [1, 1, 1]]), []).owner).toEqual(new Int32Array([-1, -1]))
    expect(buildGaussianSupport(0, visitor([]), [table]).owner.length).toBe(0)
  })

  it('matches a brute-force scan for random boxes and points, whatever the cell size (property)', () => {
    const coordinate = fc.double({ min: -5, max: 5, noNaN: true })
    const point = fc.tuple(coordinate, coordinate, coordinate)
    const boxArb = fc
      .tuple(point, fc.tuple(fc.double({ min: 0.05, max: 3, noNaN: true }), fc.double({ min: 0.05, max: 3, noNaN: true }), fc.double({ min: 0.05, max: 3, noNaN: true })))
      .map(([min, size]): [P, P] => [min, [min[0] + size[0], min[1] + size[1], min[2] + size[2]]])
    fc.assert(
      fc.property(fc.array(boxArb, { maxLength: 12 }), fc.array(point, { maxLength: 60 }), fc.constantFrom(0.25, 0.5, 2), (rawBoxes, points, cellSize) => {
        const boxes = rawBoxes.map(([min, max], i) => box(`b${i}`, min, max))
        const support = buildGaussianSupport(points.length, visitor(points), boxes, { cellSize, padding: 0 })
        const volume = (b: SupportBox) => (b.max[0] - b.min[0]) * (b.max[1] - b.min[1]) * (b.max[2] - b.min[2])
        const ordered = [...boxes].sort((a, b) => volume(a) - volume(b) || a.id.localeCompare(b.id))
        points.forEach(([x, y, z], i) => {
          const expected = ordered.find((b) => x >= b.min[0] && x <= b.max[0] && y >= b.min[1] && y <= b.max[1] && z >= b.min[2] && z <= b.max[2])
          const actual = support.owner[i] >= 0 ? support.objectIds[support.owner[i]] : undefined
          expect(actual).toBe(expected?.id)
        })
      }),
      { numRuns: 150 },
    )
  })
})

describe('splatsOwnedBy', () => {
  it('lists the splats of the chosen objects in ascending order and honours the limit', () => {
    const points: P[] = [[0.1, 0.1, 0.1], [9, 9, 9], [1.0, 0.85, 1.0], [0.2, 0.2, 0.2], [1.1, 0.9, 1.1]]
    const support = buildGaussianSupport(points.length, visitor(points), [
      box('table', [0, 0, 0], [2, 1, 2]),
      box('bowl', [0.8, 0.7, 0.8], [1.2, 1.0, 1.2]),
    ])
    const bowl = ownerIndexOf(support, 'bowl')
    const table = ownerIndexOf(support, 'table')
    expect([...splatsOwnedBy(support, new Set([bowl]))]).toEqual([2, 4])
    expect([...splatsOwnedBy(support, new Set([table]))]).toEqual([0, 3])
    expect([...splatsOwnedBy(support, new Set([bowl, table]))]).toEqual([0, 2, 3, 4])
    expect([...splatsOwnedBy(support, new Set([bowl, table]), 2)]).toEqual([0, 2])
    expect(ownerIndexOf(support, 'missing')).toBe(-1)
  })
})