import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { HowToPanel } from './HowToPanel'

describe('Studio quick guide', () => {
  it('includes the workflow guide and immediately actionable roadmap', () => {
    render(<HowToPanel />)

    expect(screen.getByRole('heading', { name: 'Studio quick guide' })).toBeInTheDocument()
    expect(screen.getByAltText(/Animated guide showing Discover/)).toHaveAttribute(
      'src',
      '/studio-workflow.gif',
    )
    expect(screen.getByRole('heading', { name: 'Thumbnail frame selector' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '16:9 Long-Form Studio & 1-to-5 Flywheel' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Channel Brand Kit ("Studio DNA")' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Pre-Flight Safety & Copyright Guardrail' })).toBeInTheDocument()
    expect(screen.getByText(/Use Gaming Viral Radar/)).toBeInTheDocument()
  })
})
