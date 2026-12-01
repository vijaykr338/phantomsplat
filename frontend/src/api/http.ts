import { API_CONFIG_ERROR, apiUrl } from '../config'

export type ApiErrorKind = 'config' | 'network' | 'timeout' | 'http'

/** A failed backend call. `kind` and `status` let callers decide whether retrying can help. */
export class ApiError extends Error {
  readonly kind: ApiErrorKind
  readonly status: number | null
  constructor(kind: ApiErrorKind, message: string, status: number | null = null) {
    super(message)
    this.name = 'ApiError'
    this.kind = kind
    this.status = status
  }
}

const TRANSIENT_STATUSES = new Set([408, 425, 429, 500, 502, 503, 504])

/** Worth retrying: the server may simply be starting up or briefly unavailable. */
export function isTransient(error: unknown): boolean {
  return error instanceof ApiError && (error.kind === 'network' || error.kind === 'timeout' || TRANSIENT_STATUSES.has(error.status ?? 0))
}

/** fetch with a hard timeout. Distinguishes "took too long" from "could not connect" from the caller aborting. */
export async function fetchWithTimeout(input: string, init: RequestInit = {}, timeoutMs = 15000): Promise<Response> {
  const controller = new AbortController()
  const outer = init.signal
  const onAbort = () => controller.abort(outer?.reason)
  if (outer) {
    if (outer.aborted) throw outer.reason ?? new DOMException('Aborted', 'AbortError')
    outer.addEventListener('abort', onAbort, { once: true })
  }
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)
  try {
    return await fetch(input, { ...init, signal: controller.signal })
  } catch (reason) {
    if (outer?.aborted) throw reason // the caller cancelled; not an error to report
    if (timedOut) throw new ApiError('timeout', `The server did not answer within ${Math.round(timeoutMs / 1000)} s.`)
    throw new ApiError('network', reason instanceof Error && reason.message ? reason.message : 'Network error')
  } finally {
    clearTimeout(timer)
    outer?.removeEventListener('abort', onAbort)
  }
}

export async function errorFromResponse(response: Response, what: string): Promise<ApiError> {
  let detail = ''
  try {
    const body: unknown = await response.json()
    const raw = body && typeof body === 'object' ? (body as { detail?: unknown }).detail : undefined
    if (typeof raw === 'string') detail = raw
    else if (raw && typeof raw === 'object' && typeof (raw as { message?: unknown }).message === 'string') {
      detail = (raw as { message: string }).message
    }
  } catch {
    // No JSON body (a proxy or platform error page); the status code is enough.
  }
  return new ApiError('http', `${what} failed (HTTP ${response.status})${detail ? `: ${detail}` : ''}`, response.status)
}

export interface JsonRequest {
  method?: 'GET' | 'POST'
  body?: unknown
  timeoutMs?: number
  signal?: AbortSignal
}

/** Call the backend and parse JSON. Throws ApiError for configuration, network, timeout and HTTP failures. */
export async function requestJson<T>(path: string, options: JsonRequest = {}): Promise<T> {
  if (API_CONFIG_ERROR) throw new ApiError('config', API_CONFIG_ERROR)
  const response = await fetchWithTimeout(
    apiUrl(path),
    {
      method: options.method ?? 'GET',
      headers: options.body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    },
    options.timeoutMs,
  )
  if (!response.ok) throw await errorFromResponse(response, path)
  return (await response.json()) as T
}

export interface RetryOptions {
  /** Total tries, including the first. Always bounded. */
  attempts: number
  baseDelayMs: number
  maxDelayMs: number
  signal?: AbortSignal
  shouldRetry?: (error: unknown) => boolean
  onRetry?: (info: { attempt: number; attempts: number; delayMs: number; error: unknown }) => void
  /** Injectable for tests. */
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>
}

export function delayFor(attempt: number, baseDelayMs: number, maxDelayMs: number): number {
  return Math.min(maxDelayMs, baseDelayMs * 2 ** (attempt - 1))
}

function defaultSleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason ?? new DOMException('Aborted', 'AbortError'))
    const timer = setTimeout(resolve, ms)
    signal?.addEventListener('abort', () => {
      clearTimeout(timer)
      reject(signal.reason ?? new DOMException('Aborted', 'AbortError'))
    }, { once: true })
  })
}

/** Run `task`, retrying transient failures with exponential backoff, a fixed number of times, then give up. */
export async function withRetry<T>(task: (attempt: number) => Promise<T>, options: RetryOptions): Promise<T> {
  const attempts = Math.max(1, Math.floor(options.attempts))
  const retryable = options.shouldRetry ?? isTransient
  const sleep = options.sleep ?? defaultSleep
  for (let attempt = 1; ; attempt += 1) {
    try {
      return await task(attempt)
    } catch (error) {
      if (attempt >= attempts || !retryable(error) || options.signal?.aborted) throw error
      const delayMs = delayFor(attempt, options.baseDelayMs, options.maxDelayMs)
      options.onRetry?.({ attempt, attempts, delayMs, error })
      await sleep(delayMs, options.signal)
    }
  }
}

export interface BackendWaitProgress {
  attempt: number
  attempts: number
  /** True once a first attempt failed: the server is probably waking up (free tiers sleep when idle). */
  waking: boolean
}

export const BACKEND_WAIT = { attempts: 8, baseDelayMs: 1500, maxDelayMs: 12000, probeTimeoutMs: 8000 } as const

/**
 * Wait for the backend to answer /health, for at most ~2 minutes (8 tries with 1.5 s, 3 s, 6 s, 12 s ... pauses).
 * A cold Render free instance takes about a minute to wake. Gives up with the last error instead of waiting forever.
 */
export async function waitForBackend(
  options: { signal?: AbortSignal; onProgress?: (progress: BackendWaitProgress) => void; sleep?: RetryOptions['sleep'] } = {},
): Promise<void> {
  await withRetry(
    async (attempt) => {
      options.onProgress?.({ attempt, attempts: BACKEND_WAIT.attempts, waking: attempt > 1 })
      await requestJson('/health', { timeoutMs: BACKEND_WAIT.probeTimeoutMs, signal: options.signal })
    },
    {
      attempts: BACKEND_WAIT.attempts,
      baseDelayMs: BACKEND_WAIT.baseDelayMs,
      maxDelayMs: BACKEND_WAIT.maxDelayMs,
      signal: options.signal,
      sleep: options.sleep,
      // A wrong URL or a CORS block is not going to fix itself; only keep waiting for a server that is starting.
      shouldRetry: (error) => isTransient(error),
    },
  )
}

/** A short sentence for the user, never a stack trace. */
export function describeApiError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.kind === 'network') return 'Cannot reach the backend. Check your connection and that the service is running.'
    if (error.kind === 'timeout') return `${error.message} It may still be starting up.`
    return error.message
  }
  return error instanceof Error ? error.message : 'Something went wrong.'
}