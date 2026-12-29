import { useState } from 'react'
import { api } from '../api/client'
import type { Job } from '../api/types'
import { JobLog } from './JobLog'
import { ReviewDialog } from './ReviewDialog'

interface Props {
  jobs: Job[]
  refresh: () => Promise<void>
  notify: (message: string, isError?: boolean) => void
}

const activeStates = new Set<Job['state']>(['queued', 'running', 'cancelling'])

export function QueuePanel({ jobs, refresh, notify }: Props) {
  const [reviewId, setReviewId] = useState<string | null>(null)

  const act = async (id: string, action: 'cancel' | 'resolve') => {
    try {
      if (action === 'cancel') await api.cancelJob(id)
      else {
        if (!window.confirm('Have you checked that the worker process and its video-processing children have stopped?')) return
        await api.resolveJob(id)
      }
      notify(action === 'cancel' ? 'Cancellation requested. Completed clips remain in the library.' : 'Interrupted job resolved. The queue may resume.')
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'The job action failed.', true)
    }
  }

  const groups = jobs.reduce<Record<string, Job[]>>((all, job) => {
    const date = jobDate(job)
    ;(all[date] ??= []).push(job)
    return all
  }, {})

  return (
    <section className="panel queue-panel" id="queue" aria-labelledby="queue-heading">
      <div className="section-head"><div><p className="eyebrow">02 / MONITOR</p><h2 id="queue-heading">Generation queue</h2><p className="section-description">Track progress, review candidates, and manage jobs.</p></div></div>
      <p className="hint">Local hardware limits throughput. Same-game explainers run sequentially to prevent duplicates.</p>
      {!jobs.length && <p className="hint">No jobs yet. Choose your preferences and generate.</p>}
      {Object.entries(groups).map(([date, items], index) => <details className="date-group" open={index === 0} key={date}>
        <summary>{date} ({items.length}{items.some((job) => activeStates.has(job.state) || job.state === 'awaiting_review') ? ', active' : ''})</summary>
        <div className="job-list">
          {items.map((job) => {
            const live = activeStates.has(job.state)
            return <article className="job" key={job.id}>
              <div className="job-top"><strong>{job.kind.replaceAll('-', ' ')}</strong><span className={`state state-${job.state}`}>{job.state.replaceAll('_', ' ')}</span></div>
              <p>{new Date(job.created).toLocaleString()} · {job.progress || job.detail || 'Waiting for a worker.'}{job.auto_retries ? ` · Automatic retry ${job.auto_retries}/1` : ''}</p>
              {['queued', 'running', 'awaiting_review'].includes(job.state) && <button className="secondary" type="button" onClick={() => void act(job.id, 'cancel')}>{job.state === 'awaiting_review' ? 'Cancel review' : `Cancel ${job.state} job`}</button>}
              {job.state === 'awaiting_review' && <button className="primary" type="button" onClick={() => setReviewId(job.id)}>Review highlights before rendering</button>}
              {job.state === 'interrupted' && <button className="secondary" type="button" onClick={() => void act(job.id, 'resolve')}>Resume queue after checking worker</button>}
              <JobLog jobId={job.id} live={live} />
            </article>
          })}
        </div>
      </details>)}
      {reviewId && <ReviewDialog jobId={reviewId} onClose={() => setReviewId(null)} onApproved={refresh} notify={notify} />}
    </section>
  )
}

function jobDate(job: Job) {
  const date = new Date(job.created)
  return Number.isNaN(date.getTime()) ? 'Unknown date' : date.toLocaleDateString('en-CA')
}
