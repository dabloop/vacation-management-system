// Thin fetch wrapper: adds the JWT, parses JSON, turns errors into ApiError.

// Production (Cloudflare Pages): VITE_API_URL = full API origin, set at build time.
// Local dev and the Docker/nginx setup: unset, so same-origin /api is used.
const BASE_URL = (import.meta.env.VITE_API_URL || '/api').replace(/\/+$/, '')
const TOKEN_KEY = 'timeoff.token'
const REQUEST_TIMEOUT_MS = 70_000

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// The token lives in localStorage so a page refresh keeps you signed in.
// Trade-off: any XSS on the page could read it. An httpOnly cookie avoids
// that, but then you need CSRF protection. For this app, header + storage
// keeps the API stateless and simple.

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (token: string) => localStorage.setItem(TOKEN_KEY, token),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

let onUnauthorized: (() => void) | null = null
/** Called by AuthProvider: when the API says 401 (e.g. token expired), sign out. */
export function setUnauthorizedHandler(handler: (() => void) | null) {
  onUnauthorized = handler
}

interface PydanticError {
  loc: (string | number)[]
  msg: string
}

function errorMessage(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  // FastAPI validation errors (422) come as a list of { loc, msg }.
  if (Array.isArray(detail) && detail.length > 0) {
    return (detail as PydanticError[])
      .map((e) => e.msg.replace(/^Value error, /, ''))
      .join('. ')
  }
  return `Request failed (${status})`
}

export async function api<T>(
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T> {
  const token = tokenStore.get()
  const headers: Record<string, string> = {}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (token) headers.Authorization = `Bearer ${token}`

  // Without a deadline, a request lost on a weak mobile connection never settles
  // and the UI spins forever. The limit still allows a free-tier API that is
  // waking up from sleep (about a minute).
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)
  let res: Response
  try {
    res = await fetch(`${BASE_URL}${path}`, {
      method: options.method ?? 'GET',
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      signal: controller.signal,
    })
  } catch {
    clearTimeout(timer)
    if (controller.signal.aborted) {
      throw new ApiError(
        0,
        "The server didn't answer in time. Your connection may be slow, or the server is waking up. Please try again.",
      )
    }
    throw new ApiError(0, "Can't reach the server. Check your internet connection and try again.")
  }

  if (res.status === 401 && token) onUnauthorized?.()
  if (res.status === 204) {
    clearTimeout(timer)
    return undefined as T
  }

  // The deadline also covers reading the body, which can stall the same way.
  const body: unknown = await res.json().catch(() => null)
  clearTimeout(timer)
  if (body === null && controller.signal.aborted) {
    throw new ApiError(0, "The server didn't answer in time. Your connection may be slow. Please try again.")
  }
  if (!res.ok) throw new ApiError(res.status, errorMessage(res.status, body))
  return body as T
}