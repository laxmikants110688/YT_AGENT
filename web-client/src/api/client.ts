import type {
  AnalyticsLearningStatus,
  AnalyticsModelStatus,
  CleanupResult,
  CleanupTarget,
  GameRecommendations,
  HighlightReview,
  Job,
  MontageConfig,
  Settings,
  TasteModelStatus,
  UploadRequest,
  VideoItem,
  ViralGamingSnapshot,
  SystemStatus,
  ViralScorecard,
  ThumbnailCandidates,
  WatchFolder,
  WatchedFile,
  MediaFolder,
  MediaAsset,
  PackagingAdvice,
  PackagingExperiment,
} from './types'

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function csrfToken(): string {
  const token = document.querySelector<HTMLMetaElement>('meta[name="shorts-token"]')?.content
  if (!token || token === '__CSRF_TOKEN__') return ''
  return token
}

export async function request<T>(path: string, data?: unknown, signal?: AbortSignal): Promise<T> {
  const options: RequestInit = {
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
  }
  if (data !== undefined) {
    const token = csrfToken()
    options.method = 'POST'
    options.headers = {
      'Content-Type': 'application/json',
      ...(token ? { 'X-Shorts-Token': token } : {}),
    }
    options.body = JSON.stringify(data)
  }

  const response = await fetch(path, options)
  let result: unknown
  try {
    result = await response.json()
  } catch {
    result = undefined
  }
  if (!response.ok) {
    const message =
      typeof result === 'object' && result !== null && 'error' in result && typeof result.error === 'string'
        ? result.error
        : `Request failed (${response.status})`
    throw new ApiError(message, response.status)
  }
  return result as T
}

export const api = {
  settings: () => request<Settings>('/api/settings'),
  saveSettings: (settings: Settings) => request<Settings>('/api/settings', settings),
  jobs: () => request<Job[]>('/api/jobs'),
  enqueue: () => request<{ ids: string[] }>('/api/jobs', {}),
  contentFactory: () => request<{ ids: string[] }>('/api/content-factory', {}),
  inspectManualSource: (source: string) => request<{
    token: string
    source: string
    duration: number
    preview_url: string
  }>('/api/manual-clips/inspect', { source }),
  enqueueManual: (payload: {
    source: string
    clips: Array<{ start_sec: number; end_sec: number; title: string; hook: string }>
    settings: Partial<Settings>
  }) => request<{ id: string }>('/api/manual-clips', payload),
  cancelJob: (id: string) => request<{ ok: true }>(`/api/jobs/${id}/cancel`, {}),
  resolveJob: (id: string) => request<{ ok: true }>(`/api/jobs/${id}/resolve`, {}),
  jobLog: (id: string, signal?: AbortSignal) => request<{ log: string }>(`/api/jobs/${id}/log`, undefined, signal),
  review: (id: string) => request<HighlightReview>(`/api/jobs/${id}/review`),
  approveReview: (
    id: string,
    payload: { selected: number[]; edits?: Record<number, { start_sec: number; end_sec: number }>; variants?: unknown[] },
  ) => request<{ ok: true }>(`/api/jobs/${id}/review`, payload),
  videos: () => request<VideoItem[]>('/api/videos'),
  gameRecommendations: () => request<GameRecommendations>('/api/game-recommendations', {}),
  feedback: (video: string, rating: 'keep' | 'reject') =>
    request<{ ok: true }>('/api/feedback', { video, rating }),
  upload: (payload: UploadRequest) => request<{ ok: true }>('/api/upload', payload),
  gamingResearch: (payload: {
    query: string
    region_code: string
    relevance_language: string
    shorts_only: boolean
    max_pages: number
    quota_units_limit: number
    published_after?: string
    max_results: number
  }) => request<ViralGamingSnapshot>('/api/research/gaming-viral', payload),
  systemStatus: () => request<SystemStatus>('/api/system-status'),
  pickSource: () => request<{ path: string }>('/api/source/pick', {}),
  cleanupStorage: (payload: { older_than_days: number; targets: CleanupTarget[]; dry_run: boolean }) =>
    request<CleanupResult>('/api/storage/cleanup', payload),
  scoreVideo: (video: string) => request<ViralScorecard>('/api/videos/score', { video }),
  thumbnailCandidates: (video: string) =>
    request<ThumbnailCandidates>(`/api/videos/${video}/thumbnail-candidates`),
  selectThumbnail: (video: string, frameIndex: number, title: string) =>
    request<{ url: string }>(`/api/videos/${video}/thumbnail/select`, {
      frame_index: frameIndex,
      title,
    }),
  watchFolders: () => request<{ folders: WatchFolder[]; files: WatchedFile[] }>('/api/watch-folders'),
  addWatchFolder: (path: string, label: string) =>
    request<WatchFolder>('/api/watch-folders', { path, label }),
  toggleWatchFolder: (id: number, enabled: boolean) =>
    request<WatchFolder>(`/api/watch-folders/${id}/enabled`, { enabled }),
  pollWatchFolders: () => request<{
    scanned: number
    pending: number
    added: WatchedFile[]
    errors: Array<{ error: string }>
  }>('/api/watch-folders/poll', {}),
  mediaDrawer: () => request<{ folders: MediaFolder[]; assets: MediaAsset[] }>('/api/media-drawer'),
  addMediaFolder: (path: string, kind: 'music' | 'sfx', label: string) =>
    request<MediaFolder>('/api/media-drawer/folders', { path, kind, label }),
  refreshMedia: () => request<{ indexed: MediaAsset[]; skipped: unknown[]; errors: unknown[] }>('/api/media-drawer/refresh', {}),
  packagingAdvice: (payload: { video: string; title: string; game?: string }) =>
    request<PackagingAdvice>('/api/packaging-advice', payload),
  experiments: () => request<PackagingExperiment[]>('/api/packaging-experiments'),
  createExperiment: (payload: {
    name: string
    video_id: string
    hypothesis: string
    variants: Array<{ label: string; title: string; thumbnail_ref?: string }>
  }) => request<PackagingExperiment>('/api/packaging-experiments', payload),
  appendExperimentSnapshot: (
    experimentId: string,
    payload: {
      variant_id: string
      captured_at?: string
      source: string
      metrics: Record<string, number | null>
    },
  ) => request<unknown>(`/api/packaging-experiments/${experimentId}/snapshots`, payload),
  resolveUpload: (video: string) => request<{ ok: true }>('/api/upload/resolve', { video }),
  tasteStatus: () => request<TasteModelStatus>('/api/taste-model'),
  analyticsStatus: () => request<AnalyticsModelStatus>('/api/analytics-model'),
  analyticsLearning: () => request<AnalyticsLearningStatus>('/api/analytics-learning'),
  setAnalyticsLearning: (action: 'start' | 'stop') =>
    request<AnalyticsLearningStatus>('/api/analytics-learning', { action }),
  montage: (config: MontageConfig) => request<{ id: string }>('/api/montage', config),
  suggestMontage: (config: MontageConfig) => request<{ clips: string[] }>('/api/montage/suggest', config),
}

export const assetUrl = {
  video: (id: string) => `/api/videos/${id}/file`,
  reviewSource: (id: string) => `/api/jobs/${id}/review-source`,
}
