import { useCallback, useEffect, useState } from 'react'
import { api } from '../api/client'
import type {
  MediaAsset,
  MediaFolder,
  PackagingAdvice,
  PackagingExperiment,
  VideoItem,
  WatchFolder,
  WatchedFile,
} from '../api/types'

interface Props {
  videos: VideoItem[]
  notify: (message: string, isError?: boolean) => void
}

export function RoadmapToolsPanel({ videos, notify }: Props) {
  const [watchFolders, setWatchFolders] = useState<WatchFolder[]>([])
  const [watchedFiles, setWatchedFiles] = useState<WatchedFile[]>([])
  const [watchPath, setWatchPath] = useState('')
  const [mediaPath, setMediaPath] = useState('')
  const [mediaKind, setMediaKind] = useState<'music' | 'sfx'>('music')
  const [mediaFolders, setMediaFolders] = useState<MediaFolder[]>([])
  const [assets, setAssets] = useState<MediaAsset[]>([])
  const [adviceVideo, setAdviceVideo] = useState('')
  const [advice, setAdvice] = useState<PackagingAdvice | null>(null)
  const [experiments, setExperiments] = useState<PackagingExperiment[]>([])
  const [experimentVideo, setExperimentVideo] = useState('')
  const [experimentTitleA, setExperimentTitleA] = useState('')
  const [experimentTitleB, setExperimentTitleB] = useState('')
  const [snapshotVariant, setSnapshotVariant] = useState<Record<string, string>>({})
  const [snapshotImpressions, setSnapshotImpressions] = useState<Record<string, number>>({})
  const [snapshotViews, setSnapshotViews] = useState<Record<string, number>>({})

  const refresh = useCallback(async () => {
    try {
      const [watch, media, tests] = await Promise.all([
        api.watchFolders(),
        api.mediaDrawer(),
        api.experiments(),
      ])
      setWatchFolders(watch.folders)
      setWatchedFiles(watch.files)
      setMediaFolders(media.folders)
      setAssets(media.assets)
      setExperiments(tests)
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not load creator tools.', true)
    }
  }, [notify])

  useEffect(() => {
    const initial = window.setTimeout(() => void refresh(), 0)
    const timer = window.setInterval(() => {
      void api.pollWatchFolders().then((poll) => {
        if (poll.added.length) notify(`${poll.added.length} stable recording(s) detected.`)
        return refresh()
      }).catch((cause: unknown) => notify(
        cause instanceof Error ? cause.message : 'Watch folder poll failed.',
        true,
      ))
    }, 15000)
    return () => {
      window.clearTimeout(initial)
      window.clearInterval(timer)
    }
  }, [notify, refresh])

  const addWatch = async () => {
    await api.addWatchFolder(watchPath, watchPath.split('\\').filter(Boolean).pop() || 'Recordings')
    setWatchPath('')
    await refresh()
  }

  const addMedia = async () => {
    await api.addMediaFolder(mediaPath, mediaKind, mediaPath.split('\\').filter(Boolean).pop() || mediaKind)
    setMediaPath('')
    await api.refreshMedia()
    await refresh()
  }

  const selectedAdviceVideo = videos.find((video) => video.id === adviceVideo)
  const createAdvice = async () => {
    if (!selectedAdviceVideo) return
    setAdvice(await api.packagingAdvice({
      video: selectedAdviceVideo.id,
      title: selectedAdviceVideo.title,
      game: typeof selectedAdviceVideo.manifest.game === 'string' ? selectedAdviceVideo.manifest.game : undefined,
    }))
  }

  const createExperiment = async () => {
    const selected = videos.find((video) => video.id === experimentVideo)
    if (!selected) return
    await api.createExperiment({
      name: `Packaging test: ${selected.title.slice(0, 80)}`,
      video_id: selected.id,
      hypothesis: 'Compare the creator-selected titles and packaging references.',
      variants: [
        { label: 'control', title: experimentTitleA || selected.title },
        { label: 'variant-b', title: experimentTitleB || `${selected.title}?` },
      ],
    })
    notify('Packaging experiment created. Record metric snapshots after upload and packaging changes.')
    await refresh()
  }

  return (
    <section className="panel creator-tools-panel" id="creator-tools" aria-labelledby="creator-tools-heading">
      <div className="section-head"><div><p className="eyebrow">NEXT / CREATOR TOOLS</p><h2 id="creator-tools-heading">Local workflow &amp; packaging tools</h2><p className="section-description">Watch recordings, browse licensed audio, prepare comments/timing and track packaging tests.</p></div></div>
      <div className="creator-tools-grid">
        <article>
          <h3>Watch folders</h3>
          <div className="inline-form"><input value={watchPath} onChange={(event) => setWatchPath(event.target.value)} placeholder="C:\Recordings\OBS" /><button type="button" className="secondary" disabled={!watchPath} onClick={() => void addWatch().catch((cause: unknown) => notify(cause instanceof Error ? cause.message : 'Could not add folder.', true))}>Add</button></div>
          <p className="hint">Files appear only after two polls observe an unchanged, non-zero file.</p>
          {watchFolders.map((folder) => <label className="inline-check" key={folder.id}><input type="checkbox" checked={folder.enabled} onChange={(event) => void api.toggleWatchFolder(folder.id, event.target.checked).then(refresh).catch((cause: unknown) => notify(String(cause), true))} />{folder.label} · {folder.path}</label>)}
          <div className="tool-list">
            {watchedFiles.slice(0, 8).map((file) => <div key={file.id}><strong>{file.name}</strong><span>{file.folder_label} · {(file.size_bytes / 1024 / 1024).toFixed(1)} MB</span><small>{file.path}</small><div className="actions"><button type="button" className="secondary" onClick={() => void api.quickClipWatchedFile({ path: file.path, enqueue: false }).then(() => notify(`Loaded ${file.name} into Create source.`)).catch((c: unknown) => notify(String(c), true))}>Send to Create</button><button type="button" className="primary" onClick={() => void api.quickClipWatchedFile({ path: file.path, enqueue: true }).then(() => notify(`Quick Auto-Clip queued for ${file.name}.`)).catch((c: unknown) => notify(String(c), true))}>Quick Auto-Clip</button></div></div>)}
            {!watchedFiles.length && <p className="hint">No stable recordings detected yet.</p>}
          </div>
          <button type="button" className="secondary" onClick={() => void api.pollWatchFolders().then(() => refresh())}>Scan now</button>
        </article>

        <article>
          <h3>Licensed music &amp; SFX drawer</h3>
          <div className="inline-form"><select value={mediaKind} onChange={(event) => setMediaKind(event.target.value as 'music' | 'sfx')}><option value="music">Music</option><option value="sfx">SFX</option></select><input value={mediaPath} onChange={(event) => setMediaPath(event.target.value)} placeholder="C:\Audio\Licensed Music" /><button type="button" className="secondary" disabled={!mediaPath} onClick={() => void addMedia().catch((cause: unknown) => notify(cause instanceof Error ? cause.message : 'Could not index folder.', true))}>Index</button></div>
          <p className="hint">Only add audio you own or are licensed to use. Folder paths remain local.</p>
          <div className="tool-list">
            {assets.slice(0, 12).map((asset) => <div key={asset.id}><strong>{asset.name}</strong><span>{asset.kind} · {asset.duration_seconds.toFixed(1)}s · {asset.folder_label}</span><small>{asset.relative_path}</small><audio controls preload="none" src={`/api/media-assets/${asset.id}/file`} /></div>)}
            {!assets.length && <p className="hint">No indexed audio assets.</p>}
          </div>
          <p className="hint">{mediaFolders.length} configured folder(s). Re-index after adding files.</p>
          <button type="button" className="secondary" onClick={() => void api.refreshMedia().then(refresh)}>Refresh index</button>
        </article>

        <article>
          <h3>Pinned comments &amp; publish timing</h3>
          <select value={adviceVideo} onChange={(event) => setAdviceVideo(event.target.value)}><option value="">Choose a library video</option>{videos.map((video) => <option key={video.id} value={video.id}>{video.title}</option>)}</select>
          <button type="button" className="secondary" disabled={!adviceVideo} onClick={() => void createAdvice().catch((cause: unknown) => notify(cause instanceof Error ? cause.message : 'Could not build advice.', true))}>Generate packaging advice</button>
          {advice && <>
            <div className="tool-list">{advice.pinned_comment_drafts.map((draft) => <div key={draft.id}><strong>{draft.text}</strong><small>{draft.basis}</small><button type="button" className="secondary" onClick={() => void navigator.clipboard.writeText(draft.text).then(() => notify('Pinned comment copied.'))}>Copy</button></div>)}</div>
            {advice.best_time_suggestions.length ? advice.best_time_suggestions.map((slot) => <p key={slot.label}><strong>{slot.label}</strong> — {slot.basis}</p>) : <p className="hint">Not enough publishing cohorts for a reliable time recommendation.</p>}
            <details><summary>Caveats</summary>{advice.caveats.map((caveat) => <p key={caveat}>{caveat}</p>)}</details>
          </>}
        </article>

        <article>
          <h3>A/B packaging experiments</h3>
          <select value={experimentVideo} onChange={(event) => {
            setExperimentVideo(event.target.value)
            const video = videos.find((item) => item.id === event.target.value)
            setExperimentTitleA(video?.title ?? '')
            setExperimentTitleB(video?.title ?? '')
          }}><option value="">Choose a library video</option>{videos.map((video) => <option key={video.id} value={video.id}>{video.title}</option>)}</select>
          <label>Control title<input value={experimentTitleA} onChange={(event) => setExperimentTitleA(event.target.value)} /></label>
          <label>Variant title<input value={experimentTitleB} onChange={(event) => setExperimentTitleB(event.target.value)} /></label>
          <button type="button" className="primary" disabled={!experimentVideo || !experimentTitleA || !experimentTitleB || experimentTitleA === experimentTitleB} onClick={() => void createExperiment().catch((cause: unknown) => notify(cause instanceof Error ? cause.message : 'Could not create experiment.', true))}>Create experiment</button>
          <div className="tool-list">{experiments.map((experiment) => <div key={experiment.experiment_id}>
            <strong>{experiment.name}</strong>
            <span>{experiment.variants.map((variant) => `${variant.label}: ${variant.title}`).join(' · ')}</span>
            <div className="snapshot-form">
              <select value={snapshotVariant[experiment.experiment_id] || experiment.variants[0]?.variant_id} onChange={(event) => setSnapshotVariant((current) => ({ ...current, [experiment.experiment_id]: event.target.value }))}>{experiment.variants.map((variant) => <option key={variant.variant_id} value={variant.variant_id}>{variant.label}</option>)}</select>
              <input type="number" min="0" placeholder="Impressions" value={snapshotImpressions[experiment.experiment_id] ?? ''} onChange={(event) => setSnapshotImpressions((current) => ({ ...current, [experiment.experiment_id]: Number(event.target.value) }))} />
              <input type="number" min="0" placeholder="Views" value={snapshotViews[experiment.experiment_id] ?? ''} onChange={(event) => setSnapshotViews((current) => ({ ...current, [experiment.experiment_id]: Number(event.target.value) }))} />
              <button type="button" className="secondary" onClick={() => void api.appendExperimentSnapshot(experiment.experiment_id, {
                variant_id: snapshotVariant[experiment.experiment_id] || experiment.variants[0].variant_id,
                source: 'studio-manual',
                metrics: {
                  impressions: snapshotImpressions[experiment.experiment_id] ?? 0,
                  views: snapshotViews[experiment.experiment_id] ?? 0,
                },
              }).then(() => notify('Append-only metric snapshot saved.')).catch((cause: unknown) => notify(cause instanceof Error ? cause.message : 'Could not save snapshot.', true))}>Save metrics</button>
            </div>
            <small>Snapshots are append-only; add a later snapshot to correct manual numbers.</small>
          </div>)}</div>
        </article>
      </div>
    </section>
  )
}
