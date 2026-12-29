import { useState } from 'react'
import { api } from '../api/client'
import type { CleanupResult, CleanupTarget } from '../api/types'

interface Props {
  notify: (message: string, isError?: boolean) => void
  onCleaned: () => Promise<void>
}

const TARGETS: Array<{ id: CleanupTarget; label: string; hint: string }> = [
  { id: 'source_cache', label: 'Studio downloads', hint: 'Source videos; downloaded again if needed and still online' },
  { id: 'downloads', label: 'Command-line downloads', hint: 'Source and partial downloads' },
  { id: 'analysis_cache', label: 'Analysis cache', hint: 'Recomputed when needed' },
  { id: 'uploaded_clips', label: 'Uploaded clips', hint: 'Local copies of Shorts already on YouTube' },
  { id: 'unuploaded_clips', label: 'Clips never uploaded', hint: 'Cannot be recovered' },
]

const size = (bytes: number) => bytes >= 1024 ** 3
  ? `${(bytes / 1024 ** 3).toFixed(2)} GB`
  : `${(bytes / 1024 ** 2).toFixed(1)} MB`

export function StorageCleanup({ notify, onCleaned }: Props) {
  const [days, setDays] = useState(14)
  const [targets, setTargets] = useState<CleanupTarget[]>(['source_cache', 'downloads', 'analysis_cache'])
  const [preview, setPreview] = useState<CleanupResult | null>(null)
  const [busy, setBusy] = useState(false)
  const valid = Number.isInteger(days) && days >= 1 && days <= 3650 && targets.length > 0

  const toggle = (id: CleanupTarget) => {
    setPreview(null)
    setTargets((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id])
  }

  const run = async (dryRun: boolean) => {
    if (!dryRun && preview && !window.confirm(
      `Permanently delete ${preview.files} files (${size(preview.bytes)})? This skips the Recycle Bin and cannot be undone.`,
    )) return
    setBusy(true)
    try {
      const result = await api.cleanupStorage({ older_than_days: days, targets, dry_run: dryRun })
      if (dryRun) {
        setPreview(result)
      } else {
        setPreview(null)
        notify(`Deleted ${result.files} files and freed ${size(result.bytes)}.${result.failed ? ` ${result.failed} could not be removed.` : ''}`, result.failed > 0)
        await onCleaned()
      }
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Storage cleanup failed.', true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="cleanup" id="storage">
      <h3>Clean up old files</h3>
      <p className="hint">Preview first. Files needed by saved settings or jobs awaiting review are kept. Clip metadata is kept for analytics and duplicate checks.</p>
      <fieldset disabled={busy}>
        <legend>What to remove</legend>
        {TARGETS.map((target) => (
          <label className="cleanup-option" key={target.id}>
            <input type="checkbox" checked={targets.includes(target.id)} onChange={() => toggle(target.id)} />
            <span>{target.label}<small>{target.hint}</small></span>
          </label>
        ))}
        <label className="cleanup-age">Older than (days)
          <input type="number" min={1} max={3650} value={Number.isNaN(days) ? '' : days}
            onChange={(event) => { setPreview(null); setDays(event.target.valueAsNumber) }} />
        </label>
      </fieldset>
      <button type="button" className="secondary" disabled={busy || !valid} onClick={() => void run(true)}>
        {busy ? 'Working...' : 'Preview cleanup'}
      </button>
      {preview && (
        <div className="cleanup-preview" role="status">
          <p><strong>{preview.files ? `${preview.files} files, ${size(preview.bytes)}` : 'Nothing that old to delete.'}</strong>
            {preview.protected > 0 && ` ${preview.protected} in-use items will be kept.`}</p>
          {preview.files > 0 && <>
            <ul>
              {preview.items.map((item) => <li key={item.name}><span>{item.name}</span><span>{size(item.bytes)}</span></li>)}
            </ul>
            {preview.files > preview.items.length && <p className="hint">Showing the largest {preview.items.length} files.</p>}
            <button type="button" className="secondary danger" disabled={busy} onClick={() => void run(false)}>
              Delete {preview.files} files
            </button>
          </>}
        </div>
      )}
    </div>
  )
}
