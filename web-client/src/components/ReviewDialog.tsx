import { useEffect, useRef, useState } from 'react'
import { api, assetUrl } from '../api/client'
import type { HighlightReview } from '../api/types'
import { formatTimecode } from '../utils/timecode'
import { SafeZonePreview } from './SafeZonePreview'
import { TimecodeInput } from './TimecodeInput'

interface Props {
  jobId: string
  onClose: () => void
  onApproved: () => Promise<void>
  notify: (message: string, isError?: boolean) => void
}

export function ReviewDialog({ jobId, onClose, onApproved, notify }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [review, setReview] = useState<HighlightReview | null>(null)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [edits, setEdits] = useState<Record<number, { start_sec: number; end_sec: number }>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    dialog.current?.showModal()
    api.review(jobId)
      .then((result) => {
        setReview(result)
        setSelected(new Set(result.clips.filter((clip) => !clip.manual_review).map((clip) => clip.clip_id)))
      })
      .catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Review unavailable.'))
  }, [jobId])

  const submit = async () => {
    if (!review || selected.size === 0) {
      setError('Select at least one highlight, or cancel the job.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const selectedIds = [...selected]
      const editList = review.source_duration
        ? selectedIds.map((id) => {
            const clip = review.clips.find((item) => item.clip_id === id)
            const range = edits[id] ?? {
              start_sec: clip?.start_sec ?? 0,
              end_sec: clip?.end_sec ?? 0,
            }
            return {
              clip_id: id,
              start_sec: Number(range.start_sec),
              end_sec: Number(range.end_sec),
            }
          })
        : undefined
      await api.approveReview(
        jobId,
        editList ? { selected: selectedIds, edits: editList } : { selected: selectedIds },
      )
      notify('Highlight review approved. The job is queued for rendering.')
      await onApproved()
      onClose()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not approve highlights.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <dialog ref={dialog} className="review-dialog" onCancel={onClose} aria-labelledby="review-heading">
      <div className="review-header">
        <h2 id="review-heading">Review highlights</h2>
        <button type="button" className="secondary" onClick={onClose}>Close review</button>
      </div>
      {error && <div className="review-status" role="alert">{error}</div>}
      {!review ? <p className="review-loading">Loading review...</p> : (
        <>
          <div className="review-layout">
            <div className="review-preview">
              <SafeZonePreview><video controls preload="metadata" src={assetUrl.reviewSource(jobId)} aria-label="Source video preview" /></SafeZonePreview>
              <p className="hint">Select up to {review.max_clips} clips. AI-rejected windows are unchecked. Review the source footage before approval.</p>
              {review.source_duration ? (
                <p className="hint">Editable source length: {formatTimecode(review.source_duration)} ({review.source_duration.toFixed(1)}s). Enter hh:mm:ss or mm:ss for 15–180 second intervals.</p>
              ) : <p className="hint">This older review has no saved duration; original intervals cannot be edited.</p>}
            </div>
            <div className="review-candidates">
              <h3>Candidates</h3>
              {review.clips.map((clip) => {
                const edit = edits[clip.clip_id] ?? { start_sec: clip.start_sec, end_sec: clip.end_sec }
                return (
                  <article className="job review-candidate" key={clip.clip_id}>
                    <label className="inline-check">
                      <input
                        type="checkbox"
                        checked={selected.has(clip.clip_id)}
                        onChange={(event) => setSelected((current) => {
                          const next = new Set(current)
                          if (event.target.checked) next.add(clip.clip_id)
                          else next.delete(clip.clip_id)
                          return next
                        })}
                      />
                      <span>{clip.manual_review ? 'AI-rejected: ' : 'AI-selected: '}{clip.title || 'Highlight'} ({formatTimecode(clip.start_sec)}–{formatTimecode(clip.end_sec)})</span>
                    </label>
                    <p>{clip.reason || 'Review this candidate.'}</p>
                    {review.source_duration && (
                      <>
                        <div className="trim-timeline" aria-label={`Trim timeline for ${clip.title || 'highlight'}`}>
                          <div
                            className="trim-selection"
                            style={{
                              left: `${(edit.start_sec / review.source_duration) * 100}%`,
                              width: `${((edit.end_sec - edit.start_sec) / review.source_duration) * 100}%`,
                            }}
                          />
                          <input aria-label="Start trim handle" type="range" min="0" max={review.source_duration} step="0.1" value={edit.start_sec} onChange={(event) => {
                            const start = Math.min(Number(event.target.value), edit.end_sec - 0.1)
                            setEdits((current) => ({ ...current, [clip.clip_id]: { ...edit, start_sec: start } }))
                          }} />
                          <input aria-label="End trim handle" type="range" min="0" max={review.source_duration} step="0.1" value={edit.end_sec} onChange={(event) => {
                            const end = Math.max(Number(event.target.value), edit.start_sec + 0.1)
                            setEdits((current) => ({ ...current, [clip.clip_id]: { ...edit, end_sec: end } }))
                          }} />
                        </div>
                        <div className="review-fields">
                          <label>Start (hh:mm:ss)<TimecodeInput min={0} max={review.source_duration} value={edit.start_sec} onChange={(seconds) => setEdits((current) => ({ ...current, [clip.clip_id]: { ...edit, start_sec: seconds } }))} /></label>
                          <label>End (hh:mm:ss)<TimecodeInput min={0} max={review.source_duration} value={edit.end_sec} onChange={(seconds) => setEdits((current) => ({ ...current, [clip.clip_id]: { ...edit, end_sec: seconds } }))} /></label>
                        </div>
                      </>
                    )}
                    {clip.story_proposal && typeof clip.story_proposal === 'object' && (
                      <p className="hint">Experimental story proposal: {String(clip.story_proposal.setup ?? '')} → {String(clip.story_proposal.payoff ?? '')}. Review the original footage.</p>
                    )}
                    {clip.evidence && <details><summary>Review selection evidence</summary><pre>{JSON.stringify(clip.evidence, null, 2)}</pre></details>}
                  </article>
                )
              })}
            </div>
          </div>
          <div className="review-footer">
            <p className="hint">{selected.size} of {review.max_clips} clips selected</p>
            <div className="actions compact">
              <button type="button" className="secondary" onClick={onClose}>Keep for later</button>
              <button type="button" className="primary" disabled={busy || selected.size === 0 || selected.size > review.max_clips} onClick={() => void submit()}>
                {busy ? 'Approving...' : 'Approve selected highlights'}
              </button>
            </div>
          </div>
        </>
      )}
    </dialog>
  )
}
