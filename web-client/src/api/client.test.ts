import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, request } from './client'

describe('same-origin API client', () => {
  beforeEach(() => {
    document.head.innerHTML = '<meta name="shorts-token" content="test-token">'
  })

  it('sends POST data with the existing CSRF header contract', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    )

    await api.resolveUpload('video-id')

    expect(fetchMock).toHaveBeenCalledWith('/api/upload/resolve', expect.objectContaining({
      method: 'POST',
      credentials: 'same-origin',
      body: JSON.stringify({ video: 'video-id' }),
      headers: { 'Content-Type': 'application/json', 'X-Shorts-Token': 'test-token' },
    }))
  })

  it('keeps audited endpoint paths unchanged for polling', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    )

    await Promise.all([api.jobs(), api.videos()])

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual(['/api/jobs', '/api/videos'])
  })

  it('surfaces backend JSON errors as typed API errors', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ error: 'invalid selection' }), { status: 400, headers: { 'Content-Type': 'application/json' } }),
    )

    await expect(request('/api/settings')).rejects.toMatchObject<ApiError>({
      name: 'ApiError',
      message: 'invalid selection',
      status: 400,
    })
  })
})
