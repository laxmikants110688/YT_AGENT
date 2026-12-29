import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LiveTipsBanner } from './LiveTipsBanner'

afterEach(() => vi.useRealTimers())

describe('live Studio tips', () => {
  it('prioritizes an awaiting review before general tips', () => {
    vi.useFakeTimers()
    render(
      <LiveTipsBanner
        jobs={[{
          id: 'job-1',
          kind: 'highlights',
          state: 'awaiting_review',
          created: '2026-12-19',
          detail: '',
        }]}
        videoCount={0}
      />,
    )

    expect(screen.getByRole('complementary', { name: 'Live Studio tip' })).toHaveTextContent(
      'Review is waiting',
    )
    act(() => vi.advanceTimersByTime(6500))
    expect(screen.getByRole('complementary', { name: 'Live Studio tip' })).toHaveTextContent(
      'No library clips yet',
    )
  })
})
