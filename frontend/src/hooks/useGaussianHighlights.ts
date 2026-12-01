import { useEffect, useMemo, useRef, useState, type MutableRefObject } from 'react'
import * as THREE from 'three'
import type { PackedSplats, SplatMesh } from '@sparkjsdev/spark'
import { buildGaussianSupport, splatsOwnedBy, type GaussianSupport } from '../engine/gaussianSupport'
import type { GroundTruthAnnotation } from '../ground-truth/types'
import { SELECTED_COLOR } from '../viewer/queryViz'

export type GaussianStatus = 'off' | 'waiting' | 'indexing' | 'ready' | 'unavailable'

export interface GaussianHighlightState {
  status: GaussianStatus
  /** Why highlighting is unavailable, for the tooltip. */
  reason: string | null
  indexedSplats: number
  /** Splats tinted right now. */
  highlightedSplats: number
  /** True when the tint budget cut a very large selection short. */
  truncated: boolean
}

interface Options {
  splatRef: MutableRefObject<SplatMesh | null>
  splatReady: boolean
  annotations: GroundTruthAnnotation[]
  rotationX: number
  /** Object id -> `#rrggbb` from the answer's highlight groups. */
  colorById: ReadonlyMap<string, string>
  selectedId: string | null
  enabled: boolean
}

/** Tinting more splats than this per update would stall the page, so a larger selection is cut off and flagged. */
const MAX_TINTED_SPLATS = 400_000
const TINT_STRENGTH = 0.55
const INDEX_DELAY_MS = 600

/** `#rrggbb` as the raw 0..1 sRGB numbers Spark stores (no colour-space conversion). */
function rawColor(hex: string): THREE.Color {
  const value = Number.parseInt(hex.replace('#', ''), 16)
  return new THREE.Color().setRGB(((value >> 16) & 255) / 255, ((value >> 8) & 255) / 255, (value & 255) / 255, THREE.LinearSRGBColorSpace)
}

/** Words of `packedArray` per splat, or null when the layout is not the simple one this code can restore exactly. */
export function wordsPerSplat(packed: PackedSplats): number | null {
  const array = packed.packedArray
  if (!array || !packed.maxSplats) return null
  const stride = array.length / packed.maxSplats
  return Number.isInteger(stride) && stride >= 1 && stride <= 8 ? stride : null
}

/**
 * Prove that splat `index` lives in words [index*stride, index*stride+stride) by editing one splat and checking that
 * nothing else in the array changed. The splat is put back word for word.
 */
export function layoutIsSane(packed: PackedSplats, stride: number): boolean {
  const array = packed.packedArray
  const count = packed.getNumSplats()
  if (!array || count === 0) return false
  const index = Math.floor(count / 2)
  const before = array.slice()
  const splat = packed.getSplat(index)
  packed.setSplat(index, splat.center, splat.scales, splat.quaternion, splat.opacity < 0.5 ? 0.9 : 0.1, splat.color)
  let changed = 0
  let outside = 0
  for (let i = 0; i < array.length; i += 1) {
    if (array[i] === before[i]) continue
    changed += 1
    if (i < index * stride || i >= index * stride + stride) outside += 1
  }
  array.set(before)
  return changed > 0 && outside === 0
}

/**
 * Gaussian-level highlighting: tints the splats that belong to the highlighted / selected objects.
 * Pure visualisation of ids the backend already returned; it does not decide which objects match.
 */
export function useGaussianHighlights({
  splatRef,
  splatReady,
  annotations,
  rotationX,
  colorById,
  selectedId,
  enabled,
}: Options): GaussianHighlightState {
  const [support, setSupport] = useState<GaussianSupport | null>(null)
  const [indexing, setIndexing] = useState(false)
  const [unavailable, setUnavailable] = useState<string | null>(null)
  const [tinted, setTinted] = useState({ count: 0, truncated: false })
  const strideRef = useRef<number | null>(null)

  // 1. Index: which splat belongs to which annotation. Built once the splat and the annotations are both there.
  useEffect(() => {
    if (!enabled || !splatReady || annotations.length === 0) return
    let cancelled = false
    const timer = window.setTimeout(async () => {
      const mesh = splatRef.current
      try {
        if (!mesh) return
        await mesh.initialized
        const packed = mesh.packedSplats
        if (cancelled || !packed) return
        const stride = wordsPerSplat(packed)
        if (stride === null || !layoutIsSane(packed, stride)) {
          setUnavailable('This splat encoding cannot be edited and restored safely.')
          return
        }
        setIndexing(true)
        await new Promise((resolve) => window.setTimeout(resolve, 30)) // let the "indexing" state paint first
        mesh.updateMatrixWorld(true)
        const e = mesh.matrixWorld.elements
        const built = buildGaussianSupport(
          packed.getNumSplats(),
          (visit) =>
            packed.forEachSplat((index, centre) => {
              const { x, y, z } = centre
              visit(
                index,
                e[0] * x + e[4] * y + e[8] * z + e[12],
                e[1] * x + e[5] * y + e[9] * z + e[13],
                e[2] * x + e[6] * y + e[10] * z + e[14],
              )
            }),
          annotations.map((a) => ({ id: a.id, min: a.min, max: a.max })),
        )
        if (cancelled) return
        strideRef.current = stride
        setSupport(built)
        setUnavailable(null)
      } catch (error) {
        console.warn('Gaussian support index failed:', error)
        if (!cancelled) setUnavailable('The splat index could not be built.')
      } finally {
        if (!cancelled) setIndexing(false)
      }
    }, INDEX_DELAY_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [enabled, splatReady, annotations, rotationX, splatRef])

  // Object -> tint colour. The selected object is violet; answer groups use the colour the boxes use.
  const targets = useMemo(() => {
    const map = new Map<string, string>(colorById)
    if (selectedId) map.set(selectedId, SELECTED_COLOR)
    return map
  }, [colorById, selectedId])

  // 2. Tint, and put every touched splat back word for word when the highlight changes or clears.
  useEffect(() => {
    const mesh = splatRef.current
    const packed = mesh?.packedSplats
    const array = packed?.packedArray
    const stride = strideRef.current
    if (!enabled || !support || !mesh || !packed || !array || stride === null || targets.size === 0) return

    const colours = new Map<number, THREE.Color>()
    for (const [id, hex] of targets) {
      const index = support.objectIds.indexOf(id)
      if (index >= 0) colours.set(index, rawColor(hex))
    }
    if (colours.size === 0) return

    const indices = splatsOwnedBy(support, new Set(colours.keys()), MAX_TINTED_SPLATS)
    const wasTruncated = [...colours.keys()].reduce((sum, index) => sum + support.counts[index], 0) > indices.length
    const backup = new Uint32Array(indices.length * stride)
    const mixed = new THREE.Color()
    indices.forEach((splatIndex, n) => {
      backup.set(array.subarray(splatIndex * stride, splatIndex * stride + stride), n * stride)
      const splat = packed.getSplat(splatIndex)
      const target = colours.get(support.owner[splatIndex]) as THREE.Color
      mixed.copy(splat.color).lerp(target, TINT_STRENGTH)
      packed.setSplat(splatIndex, splat.center, splat.scales, splat.quaternion, Math.min(1, splat.opacity * 1.15), mixed)
    })
    packed.needsUpdate = true
    mesh.updateVersion()
    // Report what is on screen right now (an effect result, not derived state).
    queueMicrotask(() => setTinted({ count: indices.length, truncated: wasTruncated }))

    return () => {
      if (mesh.packedSplats?.packedArray === array) {
        indices.forEach((splatIndex, n) => {
          array.set(backup.subarray(n * stride, n * stride + stride), splatIndex * stride)
        })
        packed.needsUpdate = true
        mesh.updateVersion()
      }
      queueMicrotask(() => setTinted({ count: 0, truncated: false }))
    }
  }, [enabled, support, targets, splatRef])

  const status: GaussianStatus = !enabled
    ? 'off'
    : unavailable
      ? 'unavailable'
      : support
        ? 'ready'
        : indexing
          ? 'indexing'
          : 'waiting'
  return {
    status,
    reason: unavailable,
    indexedSplats: support ? support.owner.reduce((sum, value) => sum + (value >= 0 ? 1 : 0), 0) : 0,
    highlightedSplats: tinted.count,
    truncated: tinted.truncated,
  }
}