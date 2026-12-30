import { useState } from 'react'
import { api } from '../api/client'
import type { Job } from '../api/types'
import { JobLog } from './JobLog'
import { ReviewDialog } from './ReviewDialog'

interface Props {
  jobs: Job[]
  refresh: () => Promise<void>
  notify: (message: string, isError?: boolean) => void
  onInspectLangGraph?: (jobId: string) => void
}

const activeStates = new Set<Job['state']>(['queued', 'running', 'cancelling'])

export function QueuePanel({ jobs, refresh, notify, onInspectLangGraph }: Props) {
  const [reviewId, setReviewId] = useState<string | null>(null)

  const act = async (id: string, action: 'cancel' | 'resolve' | 'resume') => {
    try {
      if (action === 'cancel') await api.cancelJob(id)
      else if (action === 'resume') await api.resumeJob(id)
      else {
        if (!window.confirm('Have you checked that the worker process and its video-processing children have stopped?')) return
        await api.resolveJob(id)
      }
      notify(
        action === 'cancel'
          ? 'Cancellation requested. Completed clips remain in the library.'
          : action === 'resume'
            ? 'Job requeued from its last saved stage checkpoint.'
            : 'Interrupted job resolved. The queue may resume.',
      )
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
              {timing(job) && <p className="job-timing">{timing(job)}</p>}
              {job.checkpoint?.has_checkpoint && <p className="hint">Checkpoint stages done: {job.checkpoint.completed_stages.join(' → ')} · Next: {job.checkpoint.next_stage_label}</p>}
              {['queued', 'running', 'awaiting_review'].includes(job.state) && <button className="secondary" type="button" onClick={() => void act(job.id, 'cancel')}>{job.state === 'awaiting_review' ? 'Cancel review' : `Cancel ${job.state} job`}</button>}
              {job.state === 'awaiting_review' && <button className="primary" type="button" onClick={() => setReviewId(job.id)}>Review highlights before rendering</button>}
              {['failed', 'cancelled'].includes(job.state) && <button className="secondary" type="button" onClick={() => void act(job.id, 'resume')}>{job.checkpoint?.has_checkpoint ? `Resume from ${job.checkpoint.next_stage_label}` : 'Resume / retry job'}</button>}
              {job.state === 'interrupted' && <button className="secondary" type="button" onClick={() => void act(job.id, 'resolve')}>Resume queue after checking worker</button>}
              {onInspectLangGraph && <button className="secondary" type="button" onClick={() => onInspectLangGraph(job.id)}>Inspect LangGraph</button>}
              <JobLog jobId={job.id} live={live} />
            </article>
          })}
        </div>
      </details>)}
      {reviewId && <ReviewDialog jobId={reviewId} onClose={() => setReviewId(null)} onApproved={refresh} notify={notify} />}
    </section>
  )
}

function duration(seconds: number) {
  const minutes = Math.round(seconds / 60)
  if (minutes < 1) return 'under 1 min'
  if (minutes < 60) return `${minutes} min`
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

function timing(job: Job) {
  const parts: string[] = []
  if (job.elapsed_seconds !== undefined) parts.push(`Running for ${duration(job.elapsed_seconds)}`)
  if (job.step_remaining_seconds !== undefined) parts.push(`about ${duration(job.step_remaining_seconds)} left in this step`)
  else if (job.state === 'running') parts.push('time left not yet known')
  if (job.typical_seconds !== undefined) {
    parts.push(`similar jobs usually take ${duration(job.typical_seconds)} in total (${job.typical_samples} past run${job.typical_samples === 1 ? '' : 's'})`)
  } else if (job.state === 'queued') parts.push('No estimate yet: no similar job has finished')
  return parts.join(' · ')
}

function jobDate(job: Job) {
  const date = new Date(job.created)
  return Number.isNaN(date.getTime()) ? 'Unknown date' : date.toLocaleDateString('en-CA')
}
