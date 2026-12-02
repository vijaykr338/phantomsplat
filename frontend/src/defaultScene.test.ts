import { describe, expect, it } from 'vitest'
import * as fc from 'fast-check'
import { DEFAULT_SCENE_ID, DEFAULT_SCENE_VIEW, openingViewFor } from './defaultScene'

describe('openingViewFor', () => {
  // Feature: default-scene-and-explorer-collapse, Property 5: Opening-view selection is total and exclusive
  // **Validates: Requirements 5.1, 5.5, 5.6, 5.7, 9.6**
  it('returns null for every scene id other than the default scene', () => {
    fc.assert(
      fc.property(
        fc.string().filter((id) => id !== DEFAULT_SCENE_ID),
        (id) => {
          expect(openingViewFor(id)).toBeNull()
        },
      ),
    )
  })

  it('returns DEFAULT_SCENE_VIEW for DEFAULT_SCENE_ID', () => {
    expect(openingViewFor(DEFAULT_SCENE_ID)).toBe(DEFAULT_SCENE_VIEW)
  })

  it('returns the view if and only if the id is the default scene id', () => {
    fc.assert(
      fc.property(fc.oneof(fc.string(), fc.constant(DEFAULT_SCENE_ID)), (id) => {
        const view = openingViewFor(id)
        expect(view === DEFAULT_SCENE_VIEW).toBe(id === DEFAULT_SCENE_ID)
        expect(view === null).toBe(id !== DEFAULT_SCENE_ID)
      }),
    )
  })

  it('DEFAULT_SCENE_VIEW matches the Requirement 5.1 position and target', () => {
    expect(DEFAULT_SCENE_ID).toBe('0001_839920')
    expect(DEFAULT_SCENE_VIEW.position).toEqual([-0.15865, 1.6, 5.89227])
    expect(DEFAULT_SCENE_VIEW.target).toEqual([0.6385, 1.47196, 5.30222])
  })
})
