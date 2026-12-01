import type { HighlightGroup, SpatialEdge } from '../api/ragApi'

/** Selected object and primary reference (violet), query matches (cyan), resting on a surface (emerald), ambiguity (amber). */
export const SELECTED_COLOR = '#a78bfa'
export const MATCH_COLOR = '#22d3ee'
export const MUTED_COLOR = '#8b91ab'
export const MANUAL_SWATCHES = ['#a78bfa', '#22d3ee', '#34d399', '#fbbf24', '#f87171', '#e9ebf6'] as const

export const MAX_LABELLED_OBJECTS = 40
const MAX_BADGES = 10
/** With more edges than this, only metre badges are drawn so the scene stays readable. */
const BADGE_ALL_UP_TO = 8

/** Object id -> group colour, for ids that exist in the loaded scene. An object keeps the first group that claims it. */
export function colorMapFromGroups(groups: HighlightGroup[], knownIds: ReadonlySet<string>): Map<string, string> {
  const colors = new Map<string, string>()
  for (const group of groups) {
    for (const id of group.object_ids) {
      if (knownIds.has(id) && !colors.has(id)) colors.set(id, group.color)
    }
  }
  return colors
}

export type Vec3 = [number, number, number]

export interface LaserSegment {
  key: string
  from: Vec3
  to: Vec3
  label: string
  predicate: string
  color: string
  /** Whether a floating badge is drawn at the midpoint. */
  badge: boolean
}

/**
 * Turn backend edges into drawable segments between object centres. An edge whose endpoint is not in the
 * loaded scene is dropped (never guessed), so every line corresponds to a returned, measured relation.
 */
export function laserSegments(
  edges: SpatialEdge[],
  centers: ReadonlyMap<string, Vec3>,
  colorById: ReadonlyMap<string, string> = new Map(),
): LaserSegment[] {
  const usable = edges.filter((edge) => centers.has(edge.source_id) && centers.has(edge.target_id))
  const showAllBadges = usable.length <= BADGE_ALL_UP_TO
  let metreBadges = 0
  return usable.map((edge) => {
    const isMetres = edge.distance_m !== null && edge.label.endsWith(' m')
    let badge = showAllBadges
    if (!badge && isMetres && metreBadges < MAX_BADGES) badge = true
    if (badge && isMetres) metreBadges += 1
    return {
      key: `${edge.source_id}>${edge.target_id}:${edge.predicate}`,
      from: centers.get(edge.source_id) as Vec3,
      to: centers.get(edge.target_id) as Vec3,
      label: edge.label,
      predicate: edge.predicate,
      color: colorById.get(edge.target_id) ?? MATCH_COLOR,
      badge,
    }
  })
}

export function midpoint(a: Vec3, b: Vec3): Vec3 {
  return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2]
}