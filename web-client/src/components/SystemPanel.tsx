import { useCallback, useEffect, useState } from 'react'
import { api } from '../api/client'
import type { SystemStatus } from '../api/types'

interface Props {
  notify: (message: string, isError?: boolean) => void
}

const megabytes = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`

export function SystemPanel({ notify }: Props) {
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.systemStatus())
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not inspect the local system.', true)
    }
  }, [notify])

  useEffect(() => {
    const timer = window.setTimeout(() => void refresh(), 0)
    return () => window.clearTimeout(timer)
  }, [refresh])

  const purge = async () => {
    setBusy(true)
    try {
      const result = await api.purgeStorage({
        older_than_days: 14,
        targets: ['source_cache', 'downloads', 'analysis_cache'],
      })
      notify(`Removed ${result.deleted_files} cache files and reclaimed ${megabytes(result.reclaimed_bytes)}.`)
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not purge local caches.', true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel system-panel" id="system" aria-labelledby="system-heading">
      <div className="section-head">
        <div><p className="eyebrow">LOCAL / SYSTEM</p><h2 id="system-heading">Hardware &amp; providers</h2></div>
      </div>
      {!status ? <p className="hint">Inspecting FFmpeg, providers, models, and local storage...</p> : <>
        <div className="system-grid">
          <div><span>Video encoder</span><strong>{status.encoder}</strong></div>
          <div><span>FFmpeg</span><strong>{status.ffmpeg_available ? 'Available' : 'Missing'}</strong></div>
          {Object.entries(status.providers).map(([provider, ready]) => (
            <div key={provider}><span>{provider}</span><strong>{ready ? 'Configured' : 'Unavailable'}</strong></div>
          ))}
        </div>
        <p className="hint">Ollama models: {status.ollama_models.length ? status.ollama_models.join(', ') : 'none detected'}.</p>
        <div className="storage-list">
          {Object.entries(status.storage_bytes).map(([name, bytes]) => (
            <div key={name}><span>{name}</span><strong>{megabytes(bytes)}</strong></div>
          ))}
        </div>
        <button type="button" className="secondary" disabled={busy} onClick={() => void purge()}>
          {busy ? 'Cleaning...' : 'Purge disposable caches older than 14 days'}
        </button>
      </>}
    </section>
  )
}
