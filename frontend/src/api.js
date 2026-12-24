export class ApiError extends Error {
  constructor(status, code, message, details = {}) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

async function fetchJson(url, options) {
  let response
  try {
    response = await fetch(url, options)
  } catch {
    throw new ApiError(0, 'NETWORK_ERROR', 'The service could not be reached.')
  }
  if (response.status === 204) return null
  const body = await response.json().catch(() => null)
  if (!response.ok || body === null) {
    const error = body?.error ?? {}
    throw new ApiError(
      response.status,
      error.code ?? 'UNKNOWN',
      error.message ?? `Unexpected response (${response.status}).`,
      error.details,
    )
  }
  return body
}

const request = (path, options) => fetchJson(`/api/v1${path}`, options)

const send = (method, path, body) =>
  request(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

const flagPath = (key) => `/flags/${encodeURIComponent(key)}`

export const getMe = () => request('/me')

export const getSettings = () => request('/settings')

/** `kind` is 'environments' or 'regions'. Returns the new settings. */
export const addSetting = (kind, name) => send('POST', `/settings/${kind}`, { name })

/** `kind` is 'environments' or 'regions'. Returns the new settings. */
export const deleteSetting = (kind, name) =>
  request(`/settings/${kind}/${encodeURIComponent(name)}`, { method: 'DELETE' })

export function goToSignIn() {
  const next = window.location.pathname
  window.location.assign(`/auth/login?next=${encodeURIComponent(next)}`)
}

export async function signOut() {
  const { redirect } = await fetchJson('/auth/logout', { method: 'POST' })
  window.location.assign(redirect) // ends the identity provider's session too
}

export function listFlags({ search = '', cursor = null } = {}) {
  const query = new URLSearchParams()
  if (search) query.set('search', search)
  if (cursor) query.set('cursor', cursor)
  return request(`/flags?${query}`)
}

export const getFlag = (key) => request(flagPath(key))

export const getHistory = (key, cursor = null) =>
  request(`${flagPath(key)}/history${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`)

export const createFlag = (flag) => send('POST', '/flags', flag)

export const editFlag = (key, change) => send('PATCH', flagPath(key), change)

export const deleteFlag = (key) => request(flagPath(key), { method: 'DELETE' })

export const changeState = (key, env, change) =>
  send('PATCH', `${flagPath(key)}/environments/${env}`, change)
