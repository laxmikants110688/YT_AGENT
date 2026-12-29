import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type { Job, VideoItem } from '../api/types'

export interface WorkspaceData {
  jobs: Job[]
  videos: VideoItem[]
}

export function useWorkspacePolling(intervalMs = 4000) {
  const [data, setData] = useState<WorkspaceData>({ jobs: [], videos: [] })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const requestNumber = useRef(0)

  const refresh = useCallback(async () => {
    const current = ++requestNumber.current
    try {
      const [jobs, videos] = await Promise.all([api.jobs(), api.videos()])
      if (current !== requestNumber.current) return
      setData({ jobs, videos })
      setError(null)
    } catch (cause) {
      if (cause instanceof Error && cause.name !== 'AbortError') setError(cause.message)
    } finally {
      if (current === requestNumber.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    const initial = window.setTimeout(() => void refresh(), 0)
    const timer = window.setInterval(() => void refresh(), intervalMs)
    return () => {
      window.clearTimeout(initial)
      window.clearInterval(timer)
    }
  }, [intervalMs, refresh])

  return { ...data, loading, error, refresh }
}
