/**
 * HTTP API Client & Interceptor
 * Axios-compatible Fetch API client with automatic token attachment and error classification.
 */
import { emitSessionExpired } from './authEvents'

export const API_BASE = import.meta.env.VITE_API_BASE || (
  typeof window !== 'undefined'
    ? (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1'
        ? 'http://127.0.0.1:8000/api/v1'
        : `${window.location.protocol}//${window.location.host}/api/v1`)
    : 'http://127.0.0.1:8000/api/v1'
)

export const WS_BASE = import.meta.env.VITE_WS_BASE || (
  typeof window !== 'undefined'
    ? (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1'
        ? 'ws://127.0.0.1:8000/ws'
        : `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws`)
    : 'ws://127.0.0.1:8000/ws'
)

// ── In-Memory Client Cache & Inflight Promise Coalescing ───────────────────────
// Caches read-heavy tab data (auth profile, catalog, connections, copilot insights)
// to prevent duplicate network hits during tab navigation and simultaneous mounts.
const clientCache = new Map()       // cacheKey -> { data, expiresAt }
const inflightRequests = new Map()  // cacheKey -> Promise

const CACHEABLE_ENDPOINTS = [
  '/auth/me',
  '/catalog/assigned',
  '/connections',
  '/copilot/insights',
  '/copilot/dynamic-prompts',
  '/escalations',
  '/dashboard',
  '/subscriptions',
  '/billing/plans',
  '/config/workflows',
  '/admin/organizations',
  '/admin/plans',
]

/**
 * Checks whether an endpoint path is eligible for short-term client caching.
 */
function isCacheable(cleanPath) {
  return CACHEABLE_ENDPOINTS.some(ep => cleanPath === ep || cleanPath.startsWith(`${ep}?`) || cleanPath.startsWith(`${ep}/`))
}

/**
 * Invalidate client-side cache entries.
 * @param {string|RegExp|null} pattern - Substring or RegExp to match against cache keys. If null, flushes all.
 */
export function invalidateClientCache(pattern = null) {
  if (!pattern) {
    clientCache.clear()
    return
  }
  const regex = pattern instanceof RegExp ? pattern : new RegExp(pattern, 'i')
  for (const key of clientCache.keys()) {
    if (regex.test(key)) {
      clientCache.delete(key)
    }
  }
}

/**
 * Automatically invalidate matching client-side caches when a mutation occurs.
 */
function autoInvalidateOnMutation(cleanPath) {
  if (cleanPath.includes('connections')) {
    invalidateClientCache('connections')
  } else if (cleanPath.includes('catalog') || cleanPath.includes('assignments') || cleanPath.includes('request-access')) {
    invalidateClientCache('catalog')
  } else if (cleanPath.includes('copilot') || cleanPath.includes('chat')) {
    invalidateClientCache('copilot')
  } else if (cleanPath.includes('escalations') || cleanPath.includes('approvals')) {
    invalidateClientCache('escalations')
    invalidateClientCache('copilot/insights')
  } else if (cleanPath.includes('workflows') || cleanPath.includes('instances')) {
    invalidateClientCache('workflows')
    invalidateClientCache('catalog')
    invalidateClientCache('copilot')
  } else if (cleanPath.includes('auth') || cleanPath.includes('profile')) {
    invalidateClientCache('auth/me')
  }
}

/**
 * Core fetch wrapper.
 * - Injects Authorization header when token is provided
 * - Throws Error with server's `detail` message on failure
 * - Returns null on 204 No Content
 */
export async function apiCall(path, options = {}, token = null) {
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData
  const headers = isFormData ? {} : { 'Content-Type': 'application/json' }
  if (token) headers['Authorization'] = `Bearer ${token}`
  if (options.headers) {
    Object.assign(headers, options.headers)
  }

  // Normalize path to prevent double /api/v1 prefixes
  let cleanPath = path || ''
  if (cleanPath.startsWith('/api/v1/')) {
    cleanPath = cleanPath.slice(7)
  } else if (cleanPath.startsWith('api/v1/')) {
    cleanPath = cleanPath.slice(6)
  } else if (cleanPath === '/api/v1' || cleanPath === 'api/v1') {
    cleanPath = ''
  }
  if (!cleanPath.startsWith('/')) {
    cleanPath = `/${cleanPath}`
  }

  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), options.timeout || 60000)
  const signal = options.signal || controller.signal

  let res
  try {
    res = await fetch(`${API_BASE}${cleanPath}`, { ...options, headers, signal })
  } catch (networkErr) {
    if (networkErr.name === 'AbortError') {
      throw new Error(`Request timed out after ${((options.timeout || 60000) / 1000).toFixed(0)}s. Please retry.`)
    }
    throw new Error(`Network error: cannot reach API. Is the server running?`)
  } finally {
    clearTimeout(timeoutId)
  }

  if (!res.ok) {
    // Authenticated session expiry: a 401 returned while a bearer token was
    // attached means the token is no longer valid. Signal AuthContext to clear
    // auth (which also tears down the authenticated WebSocket) and redirect.
    // Unauthenticated calls (login/forgot/reset use token === null) are exempt,
    // so their 401s are handled inline as ordinary errors.
    if (res.status === 401 && token) {
      emitSessionExpired()
    }

    let detail = `${res.status} ${res.statusText}`
    try {
      const contentType = res.headers.get('content-type') || ''
      if (contentType.includes('application/json')) {
        const body = await res.json()
        // Handle FastAPI 422 Validation Error arrays
        if (Array.isArray(body.detail)) {
          detail = body.detail.map(err => {
            const field = err.loc ? err.loc.slice(-1).join('.') : 'field'
            return `[${field}]: ${err.msg}`
          }).join(' | ')
        } else if (typeof body.detail === 'object' && body.detail !== null) {
          detail = body.detail.message || body.detail.reason || body.detail.error || JSON.stringify(body.detail)
        } else if (typeof body.message === 'object' && body.message !== null) {
          detail = body.message.message || JSON.stringify(body.message)
        } else {
          detail = body.detail || body.message || detail
        }
      } else {
        const text = await res.text()
        // Only include text if it looks like a real message, not raw HTML
        if (text && !text.trimStart().startsWith('<')) {
          detail = text.slice(0, 200) || detail
        }
      }
    } catch (_) {}
    const err = new Error(detail)
    err.status = res.status
    throw err
  }

  if (res.status === 204) return null
  if (options.responseType === 'blob') return res.blob()
  return res.json()
}

/**
 * Create a bound API client that auto-injects auth headers.
 *
 * Usage:
 *   const api = createApiClient(token)
 *   const user = await api.get('/auth/me')
 *   await api.post('/workflows/trigger', { ... })
 */
export function createApiClient(token) {
  const call = (path, opts) => apiCall(path, opts, token)

  return {
    get: (path, params, options = {}) => {
      let finalPath = path
      const queryObj = (params && typeof params === 'object' && params.params) ? params.params : params
      let skipCache = Boolean(options.skipCache || (queryObj && queryObj.skipCache))

      if (queryObj && typeof queryObj === 'object') {
        const q = new URLSearchParams()
        Object.entries(queryObj).forEach(([k, v]) => {
          if (k !== 'skipCache' && v !== undefined && v !== null) q.append(k, v)
        })
        const qs = q.toString()
        if (qs) finalPath += (finalPath.includes('?') ? '&' : '?') + qs
      }

      // Check cache if endpoint is cacheable and skipCache is false
      const cacheKey = `${token || 'anon'}:${finalPath}`
      if (!skipCache && isCacheable(finalPath)) {
        const cached = clientCache.get(cacheKey)
        if (cached && Date.now() < cached.expiresAt) {
          // Return cloned response to avoid reference mutation
          return Promise.resolve(JSON.parse(JSON.stringify(cached.data)))
        }

        // Request Coalescing: If an identical request is currently in-flight, return the existing promise
        if (inflightRequests.has(cacheKey)) {
          return inflightRequests.get(cacheKey)
        }
      }

      const requestPromise = call(finalPath, { method: 'GET' })
        .then(data => {
          if (!skipCache && isCacheable(finalPath) && data !== null && data !== undefined) {
            clientCache.set(cacheKey, {
              data: JSON.parse(JSON.stringify(data)),
              expiresAt: Date.now() + (options.ttl || 25000), // 25s default TTL
            })
          }
          return data
        })
        .finally(() => {
          inflightRequests.delete(cacheKey)
        })

      if (!skipCache && isCacheable(finalPath)) {
        inflightRequests.set(cacheKey, requestPromise)
      }

      return requestPromise
    },
    post: async (path, data, options = {}) => {
      autoInvalidateOnMutation(path)
      const isFormData = typeof FormData !== 'undefined' && data instanceof FormData
      return call(path, {
        ...options,
        method: 'POST',
        body: isFormData ? data : JSON.stringify(data),
      })
    },
    getBlob: (path, options = {}) => call(path, { ...options, method: 'GET', responseType: 'blob' }),
    upload: async (path, formData) => {
      autoInvalidateOnMutation(path)
      return call(path, { method: 'POST', body: formData })
    },
    put: async (path, data) => {
      autoInvalidateOnMutation(path)
      const isFormData = typeof FormData !== 'undefined' && data instanceof FormData
      return call(path, {
        method: 'PUT',
        body: isFormData ? data : JSON.stringify(data),
      })
    },
    patch: async (path, data) => {
      autoInvalidateOnMutation(path)
      return call(path, { method: 'PATCH', body: JSON.stringify(data) })
    },
    delete: async (path) => {
      autoInvalidateOnMutation(path)
      return call(path, { method: 'DELETE' })
    },
  }
}
