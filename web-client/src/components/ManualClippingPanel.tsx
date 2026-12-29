import { useRef, useState } from 'react'
import { api } from '../api/client'
import type { Settings } from '../api/types'
import { SafeZonePreview } from './SafeZonePreview'

interface ManualRange {
  start_sec: number
  end_sec: number
  title: string
  hook: string
}

interface Props {
  refresh: () => Promise<void>
  notify: (message: string, isError?: boolean) => void
}

export function ManualClippingPanel({ refresh, notify }: Props) {
  const [source, setSource] = useState('')
  const [preview, setPreview] = useState<{ duration: number; preview_url: string; source: string } | null>(null)
  const [ranges, setRanges] = useState<ManualRange[]>([{ start_sec: 0, end_sec: 30, title: 'Manual Clip', hook: 'WATCH THIS MOMENT' }])
  const [captions, setCaptions] = useState(true)
  const [busy, setBusy] = useState(false)
  const player = useRef<HTMLVideoElement>(null)

  const inspect = async () => {
    setBusy(true)
    try {
      const result = await api.inspectManualSource(source)
      setPreview(result)
      setRanges([{ start_sec: 0, end_sec: Math.min(30, result.duration), title: 'Manual Clip', hook: 'WATCH THIS MOMENT' }])
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not inspect the source.', true)
    } finally {
      setBusy(false)
    }
  }

  const updateRange = (index: number, field: keyof ManualRange, value: string | number) => {
    setRanges((current) => current.map((range, rangeIndex) =>
      rangeIndex === index ? { ...range, [field]: value } : range
    ))
  }

  const queue = async () => {
    if (!preview) return
    setBusy(true)
    try {
      const settings: Partial<Settings> = {
        captions,
        review_highlights: false,
        full_video_scan: false,
        auto_story_plan: false,
        auto_retry: false,
      }
      const result = await api.enqueueManual({
        source: preview.source,
        clips: ranges,
        settings,
      })
      notify(`Manual clipping job ${result.id.slice(0, 8)} queued. AI selection is bypassed.`)
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not queue manual clips.', true)
    } finally {
      setBusy(false)
    }
  }

  const addRange = () => {
    const last = ranges.at(-1)
    const start = last ? Math.min(preview?.duration ?? 0, last.end_sec + 1) : 0
    setRanges((current) => current.length >= 8 ? current : [
      ...current,
      {
        start_sec: start,
        end_sec: Math.min(preview?.duration ?? start + 30, start + 30),
        title: `Manual Clip ${current.length + 1}`,
        hook: 'WATCH THIS MOMENT',
      },
    ])
  }

  return (
    <section className="panel manual-panel" id="manual-clipping" aria-labelledby="manual-heading">
      <div className="section-head"><div><p className="eyebrow">CREATE / MANUAL</p><h2 id="manual-heading">Manual clipping</h2><p className="section-description">Choose exact in/out points yourself. No AI selection, trend research or cloud provider is used.</p></div></div>
      <div className="manual-source">
        <label>Local MP4/M4V or video URL<div className="input-action"><input value={source} onChange={(event) => setSource(event.target.value)} placeholder="C:\Videos\gameplay.mp4 or https://www.twitch.tv/videos/..." /><button type="button" className="secondary" disabled={!source || busy} onClick={() => void inspect()}>{busy ? 'Loading...' : 'Load source'}</button></div></label>
      </div>
      {preview && <>
        <div className="manual-workspace">
          <SafeZonePreview><video ref={player} controls preload="metadata" src={preview.preview_url} aria-label="Manual clipping source preview" /></SafeZonePreview>
          <div className="manual-ranges">
            <div className="section-head"><h3>Clip ranges</h3><button type="button" className="secondary" disabled={ranges.length >= 8} onClick={addRange}>Add range</button></div>
            {ranges.map((range, index) => (
              <article className="manual-range" key={index}>
                <div className="manual-range-head"><strong>Clip {index + 1}</strong><button type="button" className="secondary" disabled={ranges.length === 1} onClick={() => setRanges((current) => current.filter((_, itemIndex) => itemIndex !== index))}>Remove</button></div>
                <div className="grid grid-two">
                  <label>Start (seconds)<input type="number" min="0" max={preview.duration} step="0.1" value={range.start_sec} onChange={(event) => updateRange(index, 'start_sec', Number(event.target.value))} /></label>
                  <label>End (seconds)<input type="number" min={range.start_sec + 0.1} max={preview.duration} step="0.1" value={range.end_sec} onChange={(event) => updateRange(index, 'end_sec', Number(event.target.value))} /></label>
                  <label>Title<input maxLength={24} value={range.title} onChange={(event) => updateRange(index, 'title', event.target.value)} /></label>
                  <label>0–3s hook<input maxLength={60} value={range.hook} onChange={(event) => updateRange(index, 'hook', event.target.value)} /></label>
                </div>
                <div className="actions compact">
                  <button type="button" className="secondary" onClick={() => { if (player.current) { player.current.currentTime = range.start_sec; void player.current.play() } }}>Play start</button>
                  <button type="button" className="secondary" onClick={() => { if (player.current) player.current.currentTime = Math.max(0, range.end_sec - 3) }}>Preview end</button>
                  <span className="hint">Duration: {(range.end_sec - range.start_sec).toFixed(1)}s</span>
                </div>
              </article>
            ))}
            <p className="hint">Ranges must be 15–180 seconds, inside the {preview.duration.toFixed(1)} second source, and non-overlapping.</p>
          </div>
        </div>
        <label className="inline-check"><input type="checkbox" checked={captions} onChange={(event) => setCaptions(event.target.checked)} />Transcribe this source locally and burn spoken-word captions</label>
        <div className="actions"><button type="button" className="primary" disabled={busy || !ranges.length} onClick={() => void queue()}>{busy ? 'Queuing...' : `Queue ${ranges.length} manual clip${ranges.length === 1 ? '' : 's'}`}</button></div>
      </>}
    </section>
  )
}
