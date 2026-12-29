import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type { ThumbnailCandidates, VideoItem } from '../api/types'

interface Props {
  video: VideoItem
  close: () => void
  notify: (message: string, isError?: boolean) => void
}

export function ThumbnailDialog({ video, close, notify }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [result, setResult] = useState<ThumbnailCandidates | null>(null)
  const [selected, setSelected] = useState(0)
  const [title, setTitle] = useState(video.title.replace(/ [🔥🎮]+$/u, '').slice(0, 80))
  const [busy, setBusy] = useState(true)

  useEffect(() => {
    dialog.current?.showModal()
    api.thumbnailCandidates(video.id)
      .then((payload) => setResult(payload))
      .catch((cause: unknown) => notify(
        cause instanceof Error ? cause.message : 'Could not extract thumbnail frames.',
        true,
      ))
      .finally(() => setBusy(false))
  }, [notify, video.id])

  const save = async () => {
    setBusy(true)
    try {
      await api.selectThumbnail(video.id, selected, title)
      notify('Selected thumbnail saved and will be attached to future uploads.')
      close()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not save thumbnail.', true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <dialog ref={dialog} className="thumbnail-dialog" aria-labelledby="thumbnail-heading" onCancel={close}>
      <div className="section-head">
        <div><p className="eyebrow">COVER LAB</p><h2 id="thumbnail-heading">Choose a thumbnail frame</h2></div>
        <button type="button" className="secondary" onClick={close}>Close</button>
      </div>
      {busy && !result ? <p>Extracting six frames...</p> : result && <>
        <label>Thumbnail text<input maxLength={160} value={title} onChange={(event) => setTitle(event.target.value)} placeholder="SHORT PUNCHY TITLE" /></label>
        <div className="thumbnail-grid">
          {result.candidates
            .slice()
            .sort((left, right) => (right.sharpness + right.contrast) - (left.sharpness + left.contrast))
            .map((candidate) => (
              <button
                type="button"
                className={`thumbnail-option ${selected === candidate.index ? 'selected' : ''}`}
                key={candidate.id}
                onClick={() => setSelected(candidate.index)}
              >
                <img src={candidate.url} alt={`Frame at ${candidate.timestamp_seconds.toFixed(1)} seconds`} />
                <span>{candidate.timestamp_seconds.toFixed(1)}s</span>
                <small>Sharp {candidate.sharpness.toFixed(0)} · Contrast {candidate.contrast.toFixed(0)}</small>
              </button>
            ))}
        </div>
        <p className="hint">Frames are ranked by simple sharpness and contrast signals. Review the actual frame and mobile-size title before publishing.</p>
        <div className="actions">
          <button type="button" className="secondary" onClick={close}>Cancel</button>
          <button type="button" className="primary" disabled={busy} onClick={() => void save()}>{busy ? 'Saving...' : 'Use selected frame'}</button>
        </div>
      </>}
    </dialog>
  )
}
