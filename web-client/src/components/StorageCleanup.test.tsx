import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { StorageCleanup } from './StorageCleanup'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('StorageCleanup', () => {
  it('deletes only after a preview and confirmation, and discards a stale preview', async () => {
    const run = vi.spyOn(api, 'cleanupStorage').mockResolvedValue({
      dry_run: true, files: 1, bytes: 2048, protected: 0, failed: 0, categories: {},
      items: [{ target: 'downloads', name: 'downloads/old.mp4', bytes: 2048 }],
    })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    render(<StorageCleanup notify={vi.fn()} onCleaned={async () => {}} />)

    expect(screen.queryByRole('button', { name: /^Delete/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Preview cleanup' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete 1 files' }))
    expect(confirm).toHaveBeenCalled()
    expect(run).toHaveBeenCalledTimes(1)
    expect(run.mock.calls[0][0].dry_run).toBe(true)

    fireEvent.click(screen.getByRole('checkbox', { name: /Uploaded clips/ }))
    expect(screen.queryByRole('button', { name: /^Delete/ })).toBeNull()
  })

  it('lets the user check and uncheck individual files and deletes only selected files', async () => {
    const run = vi.spyOn(api, 'cleanupStorage')
      .mockResolvedValueOnce({
        dry_run: true, files: 2, bytes: 3072, protected: 0, failed: 0, categories: {},
        items: [
          { target: 'downloads', name: 'downloads/keep_me.mp4', bytes: 1024 },
          { target: 'downloads', name: 'downloads/delete_me.mp4', bytes: 2048 },
        ],
      })
      .mockResolvedValueOnce({
        dry_run: false, files: 1, bytes: 2048, protected: 0, failed: 0, categories: {},
        items: [{ target: 'downloads', name: 'downloads/delete_me.mp4', bytes: 2048 }],
      })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<StorageCleanup notify={vi.fn()} onCleaned={async () => {}} />)

    fireEvent.click(screen.getByRole('button', { name: 'Preview cleanup' }))
    const keepBox = await screen.findByRole('checkbox', { name: /downloads\/keep_me\.mp4/ })
    fireEvent.click(keepBox)
    fireEvent.click(screen.getByRole('button', { name: 'Delete 1 files' }))

    expect(run).toHaveBeenCalledTimes(2)
    expect(run.mock.calls[1][0]).toMatchObject({
      dry_run: false,
      selected_files: ['downloads/delete_me.mp4'],
    })
  })
})
