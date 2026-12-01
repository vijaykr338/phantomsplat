import { describe, expect, it } from 'vitest'
import fc from 'fast-check'
import type { HighlightGroup, SpatialEdge } from '../api/ragApi'
import { colorMapFromGroups, laserSegments, MATCH_COLOR, type Vec3 } from './queryViz'

const group = (group_id: HighlightGroup['group_id'], color: string, object_ids: string[]): HighlightGroup => ({
  group_id,
  label: group_id,
  color,
  object_ids,
})

const edge = (source_id: string, target_id: string, label = 'near', distance_m: number | null = null): SpatialEdge => ({
  source_id,
  target_id,
  predicate: 'near',
  distance_m,
  label,
})

describe('colorMapFromGroups', () => {
  it('colours known ids, ignores unknown ones, and keeps the first group that claims an object', () => {
    const colors = colorMapFromGroups(
      [group('reference', '#a', ['1', 'ghost']), group('matches', '#b', ['1', '2'])],
      new Set(['1', '2']),
    )
    expect([...colors]).toEqual([['1', '#a'], ['2', '#b']])
  })

  it('never colours an id outside the loaded scene (property)', () => {
    fc.assert(
      fc.property(fc.array(fc.string(), { maxLength: 20 }), fc.array(fc.string(), { maxLength: 20 }), (ids, known) => {
        const knownSet = new Set(known)
        const colors = colorMapFromGroups([group('matches', '#c', ids)], knownSet)
        return [...colors.keys()].every((id) => knownSet.has(id))
      }),
    )
  })
})

describe('laserSegments', () => {
  const centers = new Map<string, Vec3>([['w', [0, 1, 0]], ['c1', [2, 0, 0]], ['c2', [0, 0, 4]]])

  it('draws only edges whose both endpoints are in the scene', () => {
    const segments = laserSegments([edge('w', 'c1'), edge('w', 'missing'), edge('nope', 'c2')], centers)
    expect(segments.map((s) => s.key)).toEqual(['w>c1:near'])
    expect(segments[0].from).toEqual([0, 1, 0])
    expect(segments[0].to).toEqual([2, 0, 0])
  })

  it('colours a line by the group of its target, defaulting to the match colour', () => {
    const colors = new Map([['c1', '#34d399']])
    const [first, second] = laserSegments([edge('w', 'c1'), edge('w', 'c2')], centers, colors)
    expect(first.color).toBe('#34d399')
    expect(second.color).toBe(MATCH_COLOR)
  })

  it('badges every line when there are few, and only metre badges (at most 10) when there are many', () => {
    const few = laserSegments([edge('w', 'c1', '0.42 m', 0.42), edge('w', 'c2', 'on_surface')], centers)
    expect(few.every((s) => s.badge)).toBe(true)

    const many = Array.from({ length: 30 }, (_, i) => ({ id: `c${i}`, centre: [i, 0, 0] as Vec3 }))
    const bigCenters = new Map<string, Vec3>([['w', [0, 0, 0]], ...many.map((m) => [m.id, m.centre] as [string, Vec3])])
    const edges = many.map((m, i) => (i % 2 === 0 ? edge('w', m.id, `${i}.00 m`, i) : edge('w', m.id, 'on_surface')))
    const segments = laserSegments(edges, bigCenters)
    const badged = segments.filter((s) => s.badge)
    expect(badged.length).toBeLessThanOrEqual(10)
    expect(badged.every((s) => s.label.endsWith(' m'))).toBe(true)
  })
})