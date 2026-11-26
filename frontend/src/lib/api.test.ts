import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const getSession = vi.fn()
const refreshSession = vi.fn()

vi.mock('./supabase', () => ({
  supabase: { auth: { getSession, refreshSession } },
}))

const { ApiError, apiFetch } = await import('./api')

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('apiFetch', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
    getSession.mockResolvedValue({ data: { session: { access_token: 'tok-1' } } })
    refreshSession.mockResolvedValue({ error: null })
  })

  afterEach(() => {
    fetchMock.mockReset()
    getSession.mockReset()
    refreshSession.mockReset()
    vi.unstubAllGlobals()
  })

  it('sends the access token as a Bearer header and returns parsed JSON', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { user_id: 'u1' }))

    const result = await apiFetch<{ user_id: string }>('/health/me')

    expect(result).toEqual({ user_id: 'u1' })
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url.endsWith('/health/me')).toBe(true)
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer tok-1')
  })

  it('omits the Authorization header when signed out', async () => {
    getSession.mockResolvedValue({ data: { session: null } })
    fetchMock.mockResolvedValueOnce(jsonResponse(200, {}))

    await apiFetch('/health')

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(new Headers(init.headers).has('Authorization')).toBe(false)
  })

  it('turns backend error payloads into ApiError', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(401, { error: { code: 'invalid_token', message: 'Invalid access token', request_id: 'r1' } }),
    )

    await expect(apiFetch('/health/me')).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      code: 'invalid_token',
      requestId: 'r1',
    })
  })

  it('retries once with a refreshed token after token_expired', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: 'token_expired', message: 'expired' } }))
      .mockResolvedValueOnce(jsonResponse(200, { ok: true }))

    const result = await apiFetch<{ ok: boolean }>('/health/me')

    expect(result).toEqual({ ok: true })
    expect(refreshSession).toHaveBeenCalledTimes(1)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('does not refresh for other 401s', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { error: { code: 'invalid_token', message: 'bad' } }))

    await expect(apiFetch('/health/me')).rejects.toBeInstanceOf(ApiError)
    expect(refreshSession).not.toHaveBeenCalled()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('reports network failures as ApiError(network_error)', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))

    await expect(apiFetch('/health')).rejects.toMatchObject({ code: 'network_error', status: 0 })
  })

  it('handles non-JSON error bodies', async () => {
    fetchMock.mockResolvedValueOnce(new Response('Bad gateway', { status: 502 }))

    await expect(apiFetch('/health')).rejects.toMatchObject({ code: 'http_error', status: 502 })
  })

  it('accepts a successful no-content delete response', async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }))

    await expect(apiFetch<void>('/api/conversations/c1', { method: 'DELETE' })).resolves.toBeUndefined()
  })
})
