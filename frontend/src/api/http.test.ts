import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  BACKEND_WAIT,
  delayFor,
  describeApiError,
  fetchWithTimeout,
  isTransient,
  requestJson,
  waitForBackend,
  withRetry,
} from './http'

const noSleep = () => Promise.resolve()
const jsonResponse = (status: number, body: unknown = {}) =>
  ({ ok: status >= 200 && status < 300, status, json: () => Promise.resolve(body) }) as Response

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('backoff', () => {
  it('doubles the delay from the base and never exceeds the cap', () => {
    const delays = [1, 2, 3, 4, 5, 6].map((attempt) => delayFor(attempt, 1500, 12000))
    expect(delays).toEqual([1500, 3000, 6000, 12000, 12000, 12000])
  })
})

describe('isTransient', () => {
  it('retries connection problems, timeouts and "try again" statuses only', () => {
    expect(isTransient(new ApiError('network', 'x'))).toBe(true)
    expect(isTransient(new ApiError('timeout', 'x'))).toBe(true)
    for (const status of [429, 502, 503, 504]) expect(isTransient(new ApiError('http', 'x', status))).toBe(true)
    for (const status of [400, 403, 404, 409]) expect(isTransient(new ApiError('http', 'x', status))).toBe(false)
    expect(isTransient(new ApiError('config', 'x'))).toBe(false)
    expect(isTransient(new Error('plain'))).toBe(false)
  })
})

describe('withRetry', () => {
  const options = { attempts: 4, baseDelayMs: 100, maxDelayMs: 300, sleep: noSleep }

  it('returns the first success and reports each wait', async () => {
    const waits: number[] = []
    let calls = 0
    const result = await withRetry(
      async () => {
        calls += 1
        if (calls < 3) throw new ApiError('http', 'starting', 503)
        return 'ok'
      },
      { ...options, onRetry: ({ delayMs }) => waits.push(delayMs) },
    )
    expect(result).toBe('ok')
    expect(calls).toBe(3)
    expect(waits).toEqual([100, 200])
  })

  it('is bounded: gives up after exactly `attempts` tries and throws the last error', async () => {
    let calls = 0
    await expect(
      withRetry(async () => {
        calls += 1
        throw new ApiError('network', `down ${calls}`)
      }, options),
    ).rejects.toThrow('down 4')
    expect(calls).toBe(4)
  })

  it('does not retry an error that retrying cannot fix', async () => {
    let calls = 0
    await expect(
      withRetry(async () => {
        calls += 1
        throw new ApiError('http', 'missing', 404)
      }, options),
    ).rejects.toThrow('missing')
    expect(calls).toBe(1)
  })

  it('stops as soon as the caller aborts', async () => {
    const controller = new AbortController()
    let calls = 0
    await expect(
      withRetry(
        async () => {
          calls += 1
          controller.abort()
          throw new ApiError('network', 'x')
        },
        { ...options, signal: controller.signal },
      ),
    ).rejects.toBeInstanceOf(ApiError)
    expect(calls).toBe(1)
  })
})

describe('fetchWithTimeout', () => {
  it('reports a slow server as a timeout, not as a network failure', async () => {
    vi.useFakeTimers()
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => init.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))),
      ),
    )
    const pending = fetchWithTimeout('https://api.test/slow', {}, 5000)
    const assertion = expect(pending).rejects.toMatchObject({ kind: 'timeout' })
    await vi.advanceTimersByTimeAsync(5000)
    await assertion
  })

  it('reports an unreachable server as a network error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(fetchWithTimeout('https://api.test/x')).rejects.toMatchObject({ kind: 'network', message: 'Failed to fetch' })
  })

  it('lets a caller-initiated abort through untouched', async () => {
    const controller = new AbortController()
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => init.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))),
      ),
    )
    const pending = fetchWithTimeout('https://api.test/x', { signal: controller.signal }, 60000)
    controller.abort()
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('requestJson', () => {
  beforeEach(() => vi.unstubAllGlobals())

  it('parses a successful JSON response', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(200, { status: 'ok' })))
    await expect(requestJson('/health')).resolves.toEqual({ status: 'ok' })
  })

  it('turns an HTTP error into an ApiError carrying the status and the backend detail', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(404, { detail: 'Unknown scene: 9999' })))
    const error = await requestJson('/api/scenes/9999/assets').catch((reason: unknown) => reason)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ kind: 'http', status: 404 })
    expect((error as Error).message).toContain('Unknown scene: 9999')
  })

  it('reads the message of a structured detail (a scene with missing files)', async () => {
    const detail = { message: 'Scene is missing required files: 3dgs_compressed.ply', missing: ['3dgs_compressed.ply'] }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(409, { detail })))
    await expect(requestJson('/x')).rejects.toThrow('missing required files')
  })
})

describe('waitForBackend (cold start)', () => {
  it('keeps trying while the server wakes up, tells the UI so, and then succeeds', async () => {
    const statuses = [503, 503, 503, 200]
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(jsonResponse(statuses.shift() ?? 200, { status: 'ok' }))))
    const progress: boolean[] = []
    await waitForBackend({ sleep: noSleep, onProgress: ({ waking }) => progress.push(waking) })
    expect(progress).toEqual([false, true, true, true])
  })

  it('is bounded: after the configured number of tries it gives up with an error, not an endless spinner', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse(503)))
    vi.stubGlobal('fetch', fetchMock)
    await expect(waitForBackend({ sleep: noSleep })).rejects.toBeInstanceOf(ApiError)
    expect(fetchMock).toHaveBeenCalledTimes(BACKEND_WAIT.attempts)
  })

  it('does not keep waiting for a wrong address or a blocked request', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse(404)))
    vi.stubGlobal('fetch', fetchMock)
    await expect(waitForBackend({ sleep: noSleep })).rejects.toBeInstanceOf(ApiError)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('treats an unreachable server as worth waiting for', async () => {
    const fetchMock = vi.fn().mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValue(jsonResponse(200))
    vi.stubGlobal('fetch', fetchMock)
    await waitForBackend({ sleep: noSleep })
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })
})

describe('describeApiError', () => {
  it('never shows a timeout as an empty result', () => {
    expect(describeApiError(new ApiError('timeout', 'The server did not answer within 8 s.'))).toContain('did not answer')
    expect(describeApiError(new ApiError('network', 'Failed to fetch'))).toContain('Cannot reach the backend')
    expect(describeApiError(new Error('boom'))).toBe('boom')
  })
})