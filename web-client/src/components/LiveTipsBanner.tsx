import { useEffect, useState } from 'react'
import type { Job } from '../api/types'

interface Props {
  jobs: Job[]
  videoCount: number
}

const generalTips = [
  'Start with concurrency 1 on this CPU. Parallel Ollama, Whisper and FFmpeg jobs compete for the same resources.',
  'Enable review before rendering so weak AI candidates do not consume render time.',
  'A 25–58 second highlight is a safer starting range for testing hook and payoff quality.',
  'Turn on captions for mobile retention, then verify spelling and timing in the finished clip.',
  'Use only gameplay, music and B-roll that you own or are licensed to reuse.',
  'Run the viral scorecard before upload; it is a checklist, not a prediction of performance.',
  'Scheduled uploads are created as private and publish later only when YouTube accepts the schedule.',
]

export function LiveTipsBanner({ jobs, videoCount }: Props) {
  const [index, setIndex] = useState(0)
  const contextual = [
    ...(
      jobs.some((job) => job.state === 'awaiting_review')
        ? ['Review is waiting: preview the source and trim weak openings before approving.']
        : []
    ),
    ...(
      jobs.some((job) => job.state === 'failed')
        ? ['A job failed. Open its log first before retrying or changing AI settings.']
        : []
    ),
    ...(
      videoCount > 0
        ? ['Rate finished videos Keep or Reject to build useful local feedback over time.']
        : ['No library clips yet: create one highlight before generating explainers without B-roll.']
    ),
    ...generalTips,
  ]

  useEffect(() => {
    const timer = window.setInterval(() => setIndex((current) => current + 1), 6500)
    return () => window.clearInterval(timer)
  }, [])

  const current = contextual[index % contextual.length]
  return (
    <aside className="live-tips" aria-live="polite" aria-label="Live Studio tip">
      <span className="live-tips-label"><span className="status-dot" aria-hidden="true" />LIVE TIP</span>
      <p>{current}</p>
      <span className="live-tips-count">{(index % contextual.length) + 1}/{contextual.length}</span>
    </aside>
  )
}
