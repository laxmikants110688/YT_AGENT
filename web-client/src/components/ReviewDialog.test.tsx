import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { ReviewDialog } from './ReviewDialog'

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = vi.fn(function (this: HTMLDialogElement) {
    this.setAttribute('open', '')
  })
  HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
    this.removeAttribute('open')
  })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('ReviewDialog', () => {
  it('submits edits as a list with one interval per selected highlight', async () => {
    vi.spyOn(api, 'review').mockResolvedValue({
      max_clips: 2,
      source_duration: 1800,
      clips: [
        { clip_id: 1, start_sec: 100, end_sec: 158, title: 'Clip One', reason: 'Strong hook', manual_review: false },
        { clip_id: 2, start_sec: 800, end_sec: 858, title: 'Clip Two', reason: 'Big payoff', manual_review: false },
      ],
    })
    const approve = vi.spyOn(api, 'approveReview').mockResolvedValue({ ok: true })
    render(<ReviewDialog jobId="abc" onClose={vi.fn()} onApproved={async () => {}} notify={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Approve selected highlights' }))

    expect(approve).toHaveBeenCalledTimes(1)
    expect(approve).toHaveBeenCalledWith('abc', {
      selected: [1, 2],
      edits: [
        { clip_id: 1, start_sec: 100, end_sec: 158 },
        { clip_id: 2, start_sec: 800, end_sec: 858 },
      ],
    })
  })
})
