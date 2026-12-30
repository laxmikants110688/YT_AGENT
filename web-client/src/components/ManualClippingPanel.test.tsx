import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { ManualClippingPanel } from './ManualClippingPanel'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('ManualClippingPanel', () => {
  it('accepts mm:ss and hh:mm:ss timings and queues exact seconds', async () => {
    vi.spyOn(api, 'inspectManualSource').mockResolvedValue({
      token: 'tok1',
      source: 'C:\\Videos\\match.mp4',
      duration: 1800,
      preview_url: '/api/manual-sources/tok1/file',
    })
    const enqueue = vi.spyOn(api, 'enqueueManual').mockResolvedValue({ id: 'job12345678' })
    const notify = vi.fn()

    render(<ManualClippingPanel refresh={async () => {}} notify={notify} />)

    fireEvent.change(screen.getByLabelText(/Local MP4\/M4V/i), {
      target: { value: 'C:\\Videos\\match.mp4' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Load source' }))

    const startInput = await screen.findByLabelText('Start (hh:mm:ss)')
    const endInput = screen.getByLabelText('End (hh:mm:ss)')

    fireEvent.focus(startInput)
    fireEvent.change(startInput, { target: { value: '10:21' } })
    fireEvent.blur(startInput)
    expect((startInput as HTMLInputElement).value).toBe('00:10:21')

    fireEvent.focus(endInput)
    fireEvent.change(endInput, { target: { value: '00:10:55' } })
    fireEvent.blur(endInput)
    expect((endInput as HTMLInputElement).value).toBe('00:10:55')

    fireEvent.click(screen.getByRole('button', { name: 'Queue 1 manual clip' }))

    expect(enqueue).toHaveBeenCalledTimes(1)
    expect(enqueue).toHaveBeenCalledWith({
      source: 'C:\\Videos\\match.mp4',
      clips: [
        {
          start_sec: 621,
          end_sec: 655,
          title: 'Manual Clip',
          hook: 'WATCH THIS MOMENT',
        },
      ],
      settings: {
        captions: true,
        review_highlights: false,
        full_video_scan: false,
        auto_story_plan: false,
        auto_retry: false,
      },
    })
  })
})
