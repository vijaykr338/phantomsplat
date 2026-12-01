/**
 * The one place the backend URL is configured. Only values that are safe to publish may use the VITE_ prefix:
 * everything here ends up in the browser bundle. No storage or LLM credentials ever live in the frontend.
 */

/** Normalise a base URL: trimmed, no trailing slash. An empty value means "same origin" (the dev proxy). */
export function normaliseBaseUrl(raw: string | undefined): string {
  return (raw ?? '').trim().replace(/\/+$/, '')
}

export const API_BASE_URL = normaliseBaseUrl(import.meta.env.VITE_API_BASE_URL)

/** Set when a production build has no backend URL, so the app can explain it instead of failing on every request. */
export const API_CONFIG_ERROR: string | null =
  import.meta.env.PROD && !API_BASE_URL
    ? 'This deployment has no backend configured. Set VITE_API_BASE_URL in the Vercel project settings and redeploy.'
    : null

/** Join the base URL and an API path. Paths always start with "/". */
export function joinUrl(base: string, path: string): string {
  return `${base}${path.startsWith('/') ? path : `/${path}`}`
}

export function apiUrl(path: string): string {
  return joinUrl(API_BASE_URL, path)
}