import { useState } from 'react'
import { api } from '../api/client'
import type { ViralGamingSnapshot } from '../api/types'

interface Props {
  notify: (message: string, isError?: boolean) => void
}

export function ResearchPanel({ notify }: Props) {
  const [query, setQuery] = useState('')
  const [region, setRegion] = useState('IN')
  const [shortsOnly, setShortsOnly] = useState(true)
  const [busy, setBusy] = useState(false)
  const [snapshot, setSnapshot] = useState<ViralGamingSnapshot | null>(null)

  const scan = async (event: React.FormEvent) => {
    event.preventDefault()
    setBusy(true)
    try {
      const result = await api.gamingResearch({
        query,
        region_code: region,
        relevance_language: 'en',
        shorts_only: shortsOnly,
        max_pages: 2,
        quota_units_limit: 500,
        max_results: 25,
      })
      setSnapshot(result)
      notify(`Gaming outlier scan complete: ${result.videos.length} candidates.`)
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Gaming outlier scan failed.', true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel research-panel" id="research" aria-labelledby="research-heading">
      <div className="section-head">
        <div>
          <p className="eyebrow">00 / DISCOVER</p>
          <h2 id="research-heading">Gaming Viral Radar</h2>
          <p className="section-description">Scan sampled Gaming-category videos for age-normalized velocity and channel-relative outliers.</p>
        </div>
      </div>
      <form className="research-form" onSubmit={(event) => void scan(event)}>
        <label>Game or gaming topic<input required value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Elden Ring, FPS clutch, survival game..." /></label>
        <label>Region<input required maxLength={2} value={region} onChange={(event) => setRegion(event.target.value.toUpperCase())} /></label>
        <label className="inline-check"><input type="checkbox" checked={shortsOnly} onChange={(event) => setShortsOnly(event.target.checked)} />YouTube short-duration candidates only</label>
        <button type="submit" className="primary" disabled={busy}>{busy ? 'Scanning...' : 'Scan Gaming YouTube'}</button>
      </form>
      {snapshot && <>
        <p className="hint">Quota used: {snapshot.quota_units_used}/{snapshot.quota_units_limit}. Public metadata only; rankings are exploratory and not causal.</p>
        <div className="research-results">
          {snapshot.videos.map((video) => (
            <article className="research-card" key={video.video_id}>
              <div><h3>{video.title}</h3><p>{video.channel.title}</p></div>
              <dl>
                <div><dt>Views</dt><dd>{video.view_count?.toLocaleString() ?? 'Unknown'}</dd></div>
                <div><dt>Views/hour</dt><dd>{video.views_per_hour?.toFixed(1) ?? 'Unknown'}</dd></div>
                <div><dt>Outlier</dt><dd>{video.channel_outlier_ratio ? `${video.channel_outlier_ratio.toFixed(2)}x` : 'Unknown'}</dd></div>
              </dl>
              <a href={`https://www.youtube.com/watch?v=${video.video_id}`} target="_blank" rel="noreferrer">Open video</a>
            </article>
          ))}
          {!snapshot.videos.length && <p>No eligible Gaming videos were returned for this scan.</p>}
        </div>
        <details><summary>Research caveats</summary>{snapshot.caveats.map((caveat) => <p key={caveat}>{caveat}</p>)}</details>
      </>}
    </section>
  )
}
