import fc from 'fast-check'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { querySpatialApi } from './ragApi'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('querySpatialApi error propagation', () => {
  // Feature: phantom-splat, Property 11: querySpatialApi error propagation
  // **Validates: Requirements 22.5**
  it('throws an Error containing the HTTP status code for any status in [400, 599]', async () => {
    await fc.assert(
      fc.asyncProperty(fc.integer({ min: 400, max: 599 }), async (statusCode) => {
        vi.stubGlobal(
          'fetch',
          vi.fn().mockResolvedValue({ ok: false, status: statusCode }),
        )
        const error = await querySpatialApi('test').then(
          () => null,
          (reason: unknown) => reason,
        )
        expect(error).toBeInstanceOf(Error)
        expect((error as Error).message).toContain(statusCode.toString())
      }),
      { numRuns: 200 },
    )
  })

  it('reports HTTP 503 in the message', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503 }))
    await expect(querySpatialApi('test')).rejects.toThrow('503')
  })
})
