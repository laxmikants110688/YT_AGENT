import { useEffect, useRef, useState } from 'react'
import { api, assetUrl } from '../api/client'
import type { UploadRequest, VideoItem, ViralScorecard } from '../api/types'
import { SafeZonePreview } from './SafeZonePreview'
import { ThumbnailDialog } from './ThumbnailDialog'

interface Props {
  videos: VideoItem[]
  refresh: () => Promise<void>
  notify: (message: string, isError?: boolean) => void
}

export function LibraryPanel({ videos, refresh, notify }: Props) {
  const [uploadVideo, setUploadVideo] = useState<VideoItem | null>(null)
  const [thumbnailVideo, setThumbnailVideo] = useState<VideoItem | null>(null)
  const groups = videos.reduce<Record<string, VideoItem[]>>((all, video) => {
    ;(all[video.date] ??= []).push(video)
    return all
  }, {})

  const rate = async (video: VideoItem, rating: 'keep' | 'reject') => {
    try {
      await api.feedback(video.id, rating)
      notify(`Saved ${rating} feedback locally.`)
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not save feedback.', true)
    }
  }

  const resolve = async (video: VideoItem) => {
    if (!window.confirm('Have you checked YouTube Studio and confirmed this video was NOT uploaded?')) return
    try {
      await api.resolveUpload(video.id)
      notify('Upload unlocked after your confirmation.')
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not resolve upload.', true)
    }
  }

  return (
    <section className="panel library-panel" id="library" aria-labelledby="library-heading">
      <div className="section-head"><div><p className="eyebrow">04 / PUBLISH</p><h2 id="library-heading">Video library</h2><p className="section-description">Review your results before sharing.</p></div><a className="button secondary" href="/api/feedback/export" download="shorts-feedback.jsonl">Export feedback</a></div>
      <p className="hint">Keep/Reject labels are saved locally for future training; they do not train a model immediately. Verify footage and claims before publishing.</p>
      {!videos.length && <p className="hint">No videos in the library yet.</p>}
      {Object.entries(groups).map(([date, items], index) => <details className="date-group" key={date} open={index === 0}>
        <summary>{date} ({items.length})</summary>
        <div className="date-grid">{items.map((video) => <article className="video-card" key={video.id}>
          <SafeZonePreview><video controls preload="none" src={assetUrl.video(video.id)} aria-label={`${video.title} preview`} /></SafeZonePreview>
          <div className="video-body">
            <h3>{video.title}</h3><p>{video.kind} · {video.name}</p>
            {video.metadata_error && <p className="error">{video.metadata_error}</p>}
            {video.upload && <p>Upload {video.upload.state}: {video.upload.detail}</p>}
            {video.manifest.narration && <details><summary>Review script and sources</summary><p>{video.manifest.narration}</p>{video.manifest.sources?.map((source, sourceIndex) => <p key={`${source.url}-${sourceIndex}`}>{source.title || 'Source'} · {safeLink(source.url) ? <a href={source.url} target="_blank" rel="noreferrer">Open source</a> : 'invalid source URL'}{source.excerpt && ` — ${source.excerpt}`}</p>)}</details>}
            {video.selection_evidence && <details><summary>Review selection evidence</summary><pre>{JSON.stringify(video.selection_evidence, null, 2)}</pre><p className="hint">Estimated audio and transcript cues, not visual confirmation.</p></details>}
            <div className="actions">
              <button type="button" className={video.rating === 'keep' ? 'selected' : 'secondary'} onClick={() => void rate(video, 'keep')}>Keep</button>
              <button type="button" className={video.rating === 'reject' ? 'selected' : 'secondary'} onClick={() => void rate(video, 'reject')}>Reject</button>
              <button type="button" className="primary" disabled={!!video.upload && ['uploading', 'uploaded', 'unknown'].includes(video.upload.state)} onClick={() => setUploadVideo(video)}>Upload</button>
              <button type="button" className="secondary" onClick={() => setThumbnailVideo(video)}>Cover frame</button>
            </div>
            {video.upload?.state === 'unknown' && <button type="button" className="secondary" onClick={() => void resolve(video)}>Resolve uncertain upload</button>}
          </div>
        </article>)}</div>
      </details>)}
      {uploadVideo && <UploadDialog video={uploadVideo} close={() => setUploadVideo(null)} refresh={refresh} notify={notify} />}
      {thumbnailVideo && <ThumbnailDialog video={thumbnailVideo} close={() => setThumbnailVideo(null)} notify={notify} />}
    </section>
  )
}

function safeLink(value: string) {
  try {
    const url = new URL(value)
    return url.protocol === 'https:' || url.protocol === 'http:'
  } catch {
    return false
  }
}

function UploadDialog({ video, close, refresh, notify }: { video: VideoItem; close: () => void; refresh: () => Promise<void>; notify: (message: string, isError?: boolean) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [payload, setPayload] = useState<Omit<UploadRequest, 'video'>>({
    title: video.title.slice(0, 100),
    description: '#shorts',
    privacy: 'private',
    made_for_kids: false,
    tags: ['gaming', 'gaming shorts'],
    default_language: 'en',
    publish_at: null,
    add_to_master_playlist: true,
    attach_thumbnail: true,
  })
  const [scheduled, setScheduled] = useState('')
  const [busy, setBusy] = useState(false)
  const [scorecard, setScorecard] = useState<ViralScorecard | null>(null)
  const [scoring, setScoring] = useState(false)

  useEffect(() => dialog.current?.showModal(), [])

  return <dialog ref={dialog} aria-labelledby="upload-heading" className="upload-dialog" onCancel={close}>
    <form onSubmit={async (event) => {
      event.preventDefault()
      setBusy(true)
      try {
        await api.upload({ video: video.id, ...payload })
        notify('Upload started. Monitor its status in the library.')
        await refresh()
        close()
      } catch (cause) {
        notify(cause instanceof Error ? cause.message : 'Upload request failed.', true)
      } finally {
        setBusy(false)
      }
    }}>
      <h2 id="upload-heading">Upload selected video</h2>
      <p>Authorize once from the project folder with <code>.\.venv\Scripts\python.exe shorts_agent.py --auth-only</code>. Upload starts only when you confirm.</p>
      <label>Title<input required maxLength={100} value={payload.title} onChange={(event) => setPayload({ ...payload, title: event.target.value })} /></label>
      <label>Description<textarea rows={4} maxLength={5000} value={payload.description} onChange={(event) => setPayload({ ...payload, description: event.target.value })} /></label>
      <label>Visibility<select value={payload.privacy} onChange={(event) => setPayload({ ...payload, privacy: event.target.value as UploadRequest['privacy'] })}><option value="private">Private</option><option value="unlisted">Unlisted</option><option value="public">Public</option></select></label>
      <label>Tags (comma-separated)<input maxLength={500} value={payload.tags.join(', ')} onChange={(event) => setPayload({ ...payload, tags: event.target.value.split(',').map((tag) => tag.trim()).filter(Boolean).slice(0, 20) })} /></label>
      <label>Language<input value={payload.default_language} pattern="[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*" onChange={(event) => setPayload({ ...payload, default_language: event.target.value })} /></label>
      <label>Schedule publication<input type="datetime-local" value={scheduled} onChange={(event) => {
        const value = event.target.value
        setScheduled(value)
        setPayload({
          ...payload,
          privacy: value ? 'private' : payload.privacy,
          publish_at: value ? new Date(value).toISOString() : null,
        })
      }} /></label>
      <label className="inline-check"><input type="checkbox" checked={payload.made_for_kids} onChange={(event) => setPayload({ ...payload, made_for_kids: event.target.checked })} />This video is made for kids</label>
      <label className="inline-check"><input type="checkbox" checked={payload.add_to_master_playlist} onChange={(event) => setPayload({ ...payload, add_to_master_playlist: event.target.checked })} />Add to the master Gaming Shorts playlist</label>
      <label className="inline-check"><input type="checkbox" checked={payload.attach_thumbnail} onChange={(event) => setPayload({ ...payload, attach_thumbnail: event.target.checked })} />Attach the generated thumbnail when available</label>
      <p className="hint">Scheduled uploads are sent to YouTube as private and publish automatically at the selected time. YouTube may still enforce its own visibility or scheduling requirements.</p>
      <button type="button" className="secondary" disabled={scoring} onClick={async () => {
        setScoring(true)
        try {
          setScorecard(await api.scoreVideo(video.id))
        } catch (cause) {
          notify(cause instanceof Error ? cause.message : 'Could not score this video.', true)
        } finally {
          setScoring(false)
        }
      }}>{scoring ? 'Auditing...' : 'Run pre-publish viral scorecard'}</button>
      {scorecard && <div className="scorecard">
        <strong>{scorecard.score}/100</strong>
        {scorecard.fixes.map((fix) => <p key={fix}>{fix}</p>)}
        <p className="hint">{scorecard.caveats[0]}</p>
      </div>}
      <div className="actions"><button type="button" className="secondary" onClick={close}>Cancel</button><button type="submit" className="primary" disabled={busy}>{busy ? 'Starting...' : 'Upload to YouTube'}</button></div>
    </form>
  </dialog>
}
