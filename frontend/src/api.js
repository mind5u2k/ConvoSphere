/**
 * Thin REST client.
 *
 * Access tokens are short-lived; when one expires the client transparently
 * refreshes it once and replays the original request. If the refresh also
 * fails, the session is cleared and the caller sees an AuthError.
 */

const BASE = import.meta.env.VITE_API_URL || ''

const ACCESS_KEY = 'convosphere.access'
const REFRESH_KEY = 'convosphere.refresh'
const USER_KEY = 'convosphere.user'

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export class AuthError extends ApiError {
  constructor(message = 'Your session has expired') {
    super(message, 401)
    this.name = 'AuthError'
  }
}

// --- token storage -------------------------------------------------------
// sessionStorage keeps a refresh in one tab from clobbering another's session.

export const tokens = {
  get access() {
    return sessionStorage.getItem(ACCESS_KEY)
  },
  get refresh() {
    return sessionStorage.getItem(REFRESH_KEY)
  },
  get user() {
    const raw = sessionStorage.getItem(USER_KEY)
    return raw ? JSON.parse(raw) : null
  },
  save({ access_token, refresh_token, user }) {
    if (access_token) sessionStorage.setItem(ACCESS_KEY, access_token)
    if (refresh_token) sessionStorage.setItem(REFRESH_KEY, refresh_token)
    if (user) sessionStorage.setItem(USER_KEY, JSON.stringify(user))
  },
  clear() {
    sessionStorage.removeItem(ACCESS_KEY)
    sessionStorage.removeItem(REFRESH_KEY)
    sessionStorage.removeItem(USER_KEY)
  },
}

async function parseError(response) {
  let detail = `Request failed (${response.status})`
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') {
      detail = body.detail
    } else if (Array.isArray(body.detail) && body.detail.length) {
      // FastAPI validation errors
      const first = body.detail[0]
      const field = (first.loc || []).slice(-1)[0]
      detail = field ? `${field}: ${first.msg}` : first.msg
    }
  } catch {
    /* response had no JSON body */
  }
  return detail
}

async function refreshAccessToken() {
  const refresh_token = tokens.refresh
  if (!refresh_token) return false

  const response = await fetch(`${BASE}/api/auth/refresh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token }),
  })
  if (!response.ok) return false

  const body = await response.json()
  tokens.save({ access_token: body.access_token })
  return true
}

async function request(path, { method = 'GET', body, auth = true, retry = true } = {}) {
  const headers = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (auth && tokens.access) headers.Authorization = `Bearer ${tokens.access}`

  const response = await fetch(`${BASE}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })

  if (response.status === 401 && auth && retry) {
    if (await refreshAccessToken()) {
      return request(path, { method, body, auth, retry: false })
    }
    tokens.clear()
    throw new AuthError()
  }

  if (!response.ok) {
    throw new ApiError(await parseError(response), response.status)
  }

  if (response.status === 204) return null
  return response.json()
}

export const api = {
  // auth
  register: (payload) =>
    request('/api/auth/register', { method: 'POST', body: payload, auth: false }),
  login: (username, password) =>
    request('/api/auth/login', {
      method: 'POST',
      body: { username, password },
      auth: false,
    }),
  me: () => request('/api/auth/me'),

  // directory
  listUsers: (q = '') =>
    request(`/api/users${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  presence: (userId) => request(`/api/users/${userId}/presence`),

  // conversations
  listConversations: () => request('/api/conversations'),
  createConversation: (payload) =>
    request('/api/conversations', { method: 'POST', body: payload }),
  addMembers: (conversationId, memberIds) =>
    request(`/api/conversations/${conversationId}/members`, {
      method: 'POST',
      body: { member_ids: memberIds },
    }),
  markRead: (conversationId) =>
    request(`/api/conversations/${conversationId}/read`, { method: 'POST' }),

  // messages
  listMessages: (conversationId, { limit = 50, cursor } = {}) => {
    const params = new URLSearchParams({ limit: String(limit) })
    if (cursor) params.set('cursor', cursor)
    return request(`/api/conversations/${conversationId}/messages?${params}`)
  },
  sendMessage: (payload) =>
    request('/api/messages', { method: 'POST', body: payload }),
}
