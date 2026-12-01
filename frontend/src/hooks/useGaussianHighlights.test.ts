// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import * as THREE from 'three'
import { PackedSplats } from '@sparkjsdev/spark'
import { layoutIsSane, wordsPerSplat } from './useGaussianHighlights'

/** Real Spark `PackedSplats` (no WebGL needed to encode/decode): checks the assumptions the tint/restore relies on. */
function makeSplats(count: number): PackedSplats {
  const packed = new PackedSplats({ maxSplats: count })
  const rotation = new THREE.Quaternion()
  for (let i = 0; i < count; i += 1) {
    packed.pushSplat(
      new THREE.Vector3(i * 0.01, (i % 7) * 0.1, -i * 0.02),
      new THREE.Vector3(0.02, 0.03, 0.01),
      rotation,
      0.4 + (i % 5) * 0.1,
      new THREE.Color(0.2 + (i % 3) * 0.2, 0.5, 0.8),
    )
  }
  return packed
}

describe('Spark packed splat layout', () => {
  it('stores each splat in a fixed number of words and edits only that splat', () => {
    const packed = makeSplats(5000)
    const stride = wordsPerSplat(packed)
    expect(stride).not.toBeNull()
    expect(layoutIsSane(packed, stride as number)).toBe(true)
  })

  it('restores tinted splats exactly by putting their words back', () => {
    const packed = makeSplats(3000)
    const stride = wordsPerSplat(packed) as number
    const array = packed.packedArray as Uint32Array
    const original = array.slice()

    const indices = [3, 17, 18, 1500, 2999]
    const backup = new Uint32Array(indices.length * stride)
    indices.forEach((index, n) => {
      backup.set(array.subarray(index * stride, index * stride + stride), n * stride)
      const splat = packed.getSplat(index)
      packed.setSplat(index, splat.center, splat.scales, splat.quaternion, 1, new THREE.Color(1, 0, 0))
    })
    expect(array).not.toEqual(original) // the tint really changed the data

    indices.forEach((index, n) => array.set(backup.subarray(n * stride, n * stride + stride), index * stride))
    expect(array).toEqual(original) // and putting the words back restores every bit
  })
})