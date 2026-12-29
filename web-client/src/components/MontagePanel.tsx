import { useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type { MontageConfig, VideoItem } from '../api/types'

interface Props {
  videos: VideoItem[]
  refresh: () => Promise<void>
  notify: (message: string, isError?: boolean) => void
}

export function MontagePanel({ videos, refresh, notify }: Props) {
  const [order, setOrder] = useState<string[]>([])
  const [duration, setDuration] = useState(180)
  const [title, setTitle] = useState('')
  const [music, setMusic] = useState('')
  const [profile, setProfile] = useState<MontageConfig['export_profile']>('short-9x16')
  const [busy, setBusy] = useState<'create' | 'suggest' | null>(null)
  const byId = useMemo(() => new Map(videos.map((video) => [video.id, video])), [videos])

  useEffect(() => {
    const timer = window.setTimeout(() => setOrder((current) => current.filter((id) => byId.has(id))), 0)
    return () => window.clearTimeout(timer)
  }, [byId])

  const config: MontageConfig = { clips: order, duration, title, music, export_profile: profile }
  const maxDuration = profile === 'standard-16x9' ? 900 : profile === 'square-1x1' ? 300 : 180
  const move = (index: number, delta: number) => setOrder((current) => {
    const next = [...current]
    ;[next[index], next[index + delta]] = [next[index + delta], next[index]]
    return next
  })
  const toggle = (id: string, checked: boolean) => {
    if (checked && order.length >= 8) return notify('Choose no more than eight clips.', true)
    setOrder((current) => checked ? [...current, id] : current.filter((item) => item !== id))
  }

  const run = async (action: 'create' | 'suggest') => {
    setBusy(action)
    try {
      if (action === 'suggest') {
        const original = [...order]
        const result = await api.suggestMontage(config)
        if (JSON.stringify(original) !== JSON.stringify(order)) notify('Clip selection changed while AI was working; the suggestion was not applied.', true)
        else {
          setOrder(result.clips)
          notify('Suggested order applied. Review or adjust it before queuing.')
        }
      } else {
        await api.montage(config)
        notify('Cinematic montage queued. Monitor its progress in Queue.')
        await refresh()
      }
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Montage request failed.', true)
    } finally {
      setBusy(null)
    }
  }

  return (
    <section className="panel montage-panel" id="montage" aria-labelledby="montage-heading">
      <div className="section-head"><div><p className="eyebrow">03 / EDIT</p><h2 id="montage-heading">Multi-format montage</h2><p className="section-description">Combine existing clips for Shorts, long-form YouTube, or square video. Originals stay untouched.</p></div></div>
      <p className="hint">Select 2–8 clips, arrange their order, and review it before rendering. Existing text and audio remain.</p>
      <div className="broll-list">
        {!videos.length ? <span>No library clips available yet.</span> : videos.map((video) => <label key={video.id}><input type="checkbox" checked={order.includes(video.id)} onChange={(event) => toggle(video.id, event.target.checked)} />{video.title} · {video.name}</label>)}
      </div>
      <h3 className="montage-heading">Clip order</h3>
      <div className="montage-order">
        {!order.length && <p className="hint">Select clips above to build an order.</p>}
        {order.map((id, index) => <div className="montage-row" key={id}><span>{index + 1}. {byId.get(id)?.title}</span>
          <button type="button" className="secondary" disabled={index === 0} onClick={() => move(index, -1)}>Up</button>
          <button type="button" className="secondary" disabled={index === order.length - 1} onClick={() => move(index, 1)}>Down</button>
        </div>)}
      </div>
      <div className="grid montage-settings">
        <label>Export profile<select value={profile} onChange={(event) => {
          const next = event.target.value as MontageConfig['export_profile']
          setProfile(next)
          setDuration(next === 'short-9x16' ? 180 : Math.min(duration, next === 'standard-16x9' ? 900 : 300))
        }}><option value="short-9x16">YouTube Short 9:16</option><option value="standard-16x9">YouTube Standard 16:9</option><option value="square-1x1">Square 1:1</option></select></label>
        <label>Maximum duration <span>Seconds; the result may be shorter</span><input type="number" min="15" max={maxDuration} value={duration} onChange={(event) => setDuration(Number(event.target.value))} /></label>
        <label>Optional opening title<input maxLength={60} value={title} onChange={(event) => setTitle(event.target.value)} /></label>
        <label>Optional local music file <span>Use music you have rights to</span><input value={music} onChange={(event) => setMusic(event.target.value)} placeholder="C:\Music\licensed-track.mp3" /></label>
      </div>
      <div className="actions">
        <button type="button" className="secondary" disabled={busy !== null || order.length < 2} onClick={() => void run('suggest')}>{busy === 'suggest' ? 'Suggesting...' : 'Suggest order with saved AI'}</button>
        <button type="button" className="primary" disabled={busy !== null || order.length < 2} onClick={() => void run('create')}>{busy === 'create' ? 'Queuing...' : 'Queue cinematic montage'}</button>
      </div>
    </section>
  )
}
