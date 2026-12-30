export const videoFormats = [
  'highlights',
  'did-you-know',
  'top-5',
  'latest-news',
  'lore',
] as const

export type VideoFormat = (typeof videoFormats)[number]

export interface Settings {
  source: string
  game: string
  formats: VideoFormat[]
  b_roll: string[]
  selector: 'ollama' | 'gemini' | 'openai' | 'copilot' | 'antigravity'
  tts_provider: 'kokoro' | 'elevenlabs'
  max_clips: number
  clip_duration: number
  concurrency: number
  captions: boolean
  cloud_consent: boolean
  narration_consent: boolean
  use_feedback_examples: boolean
  use_taste_model: boolean
  use_analytics_model: boolean
  story_structure: string
  visual_analysis: 'off' | 'ollama' | 'openai'
  cloud_frame_consent: boolean
  semantic_discovery: boolean
  review_highlights: boolean
  motion_discovery: boolean
  visual_candidate_limit: number
  sequence_analysis: boolean
  full_video_scan: boolean
  scan_depth: 'quick' | 'full'
  auto_story_plan: boolean
  auto_retry: boolean
  jump_cut?: boolean
}

export interface JobCheckpointSummary {
  has_checkpoint: boolean
  completed_stages: string[]
  last_completed_stage: string | null
  next_stage: string | null
  next_stage_label: string
  failed_stage: string | null
  last_error: string
  updated_at: string | null
}

export interface Job {
  id: string
  kind: string
  state: 'queued' | 'running' | 'cancelling' | 'awaiting_review' | 'interrupted' | 'completed' | 'failed' | 'blocked' | 'cancelled' | 'no_clips'
  created: string
  detail: string
  progress?: string
  auto_retries?: number
  elapsed_seconds?: number
  step_remaining_seconds?: number
  typical_seconds?: number
  typical_samples?: number
  checkpoint?: JobCheckpointSummary
}

export interface ManifestSource {
  title?: string
  published?: string
  url: string
  excerpt?: string
}

export interface VideoManifest {
  narration?: string
  sources?: ManifestSource[]
  [key: string]: unknown
}

export interface UploadState {
  state: 'uploading' | 'uploaded' | 'unknown' | 'failed'
  detail: string
  updated: string
}

export interface VideoItem {
  id: string
  name: string
  title: string
  kind: string
  rating: '' | 'keep' | 'reject'
  upload?: UploadState
  metadata_error: string
  manifest: VideoManifest
  selection_evidence?: Record<string, unknown>
  date: string
}

export interface HighlightClip {
  clip_id: number
  start_sec: number
  end_sec: number
  title: string
  reason: string
  evidence?: Record<string, unknown>
  story_proposal?: Record<string, unknown>
  manual_review: boolean
}

export interface HighlightReview {
  clips: HighlightClip[]
  max_clips: number
  source_duration: number | null
}

export interface MontageConfig {
  clips: string[]
  duration: number
  title: string
  music: string
  export_profile: 'short-9x16' | 'standard-16x9' | 'square-1x1'
}

export interface UploadRequest {
  video: string
  title: string
  description: string
  privacy: 'private' | 'unlisted' | 'public'
  made_for_kids: boolean
  tags: string[]
  default_language: string
  publish_at: string | null
  add_to_master_playlist: boolean
  attach_thumbnail: boolean
}

export interface ViralGamingVideo {
  video_id: string
  title: string
  published_at: string
  age_hours: number
  view_count: number | null
  views_per_hour: number | null
  channel_outlier_ratio: number | null
  duration_seconds: number | null
  shorts_inference: string
  channel: {
    channel_id: string
    title: string
    subscriber_count: number | null
  }
  caveats: string[]
}

export interface ViralGamingSnapshot {
  generated_at: string
  query: string
  region_code: string
  scope: 'youtube:gaming-category:20'
  quota_units_used: number
  quota_units_limit: number
  videos: ViralGamingVideo[]
  caveats: string[]
}

export interface SystemStatus {
  encoder: string
  ffmpeg_available: boolean
  providers: Record<string, boolean>
  ollama_models: string[]
  storage_bytes: Record<string, number>
}

export type CleanupTarget = 'source_cache' | 'downloads' | 'analysis_cache' | 'uploaded_clips' | 'unuploaded_clips'

export interface CleanupResult {
  dry_run: boolean
  files: number
  bytes: number
  protected: number
  failed: number
  categories: Partial<Record<CleanupTarget, { files: number; bytes: number }>>
  items: Array<{ target: CleanupTarget; name: string; bytes: number }>
}

export interface ViralScorecard {
  score: number
  duration_seconds: number
  components: Record<string, number>
  fixes: string[]
  evidence: Record<string, number | boolean>
  caveats: string[]
}

export interface ThumbnailCandidate {
  id: string
  index: number
  timestamp_seconds: number
  width: number
  height: number
  sharpness: number
  contrast: number
  url: string
}

export interface ThumbnailCandidates {
  id: string
  duration_seconds: number
  candidates: ThumbnailCandidate[]
}

export interface WatchFolder {
  id: number
  path: string
  label: string
  enabled: boolean
  created_at: string
}

export interface WatchedFile {
  id: number
  folder_id: number
  folder_label: string
  path: string
  relative_path: string
  name: string
  size_bytes: number
  modified_at: string
  discovered_at: string
}

export interface MediaFolder {
  id: number
  kind: 'music' | 'sfx'
  path: string
  label: string
}

export interface MediaAsset {
  id: number
  folder_id: number
  kind: 'music' | 'sfx'
  relative_path: string
  name: string
  extension: string
  size_bytes: number
  duration_seconds: number
  folder_label: string
}

export interface PackagingAdvice {
  pinned_comment_drafts: Array<{ id: string; text: string; basis: string }>
  best_time_suggestions: Array<{ rank: number; label: string; basis: string }>
  caveats: string[]
}

export interface PackagingExperiment {
  experiment_id: string
  name: string
  video_id: string
  hypothesis: string
  status: string
  created_at: string
  variants: Array<{ variant_id: string; label: string; title: string; thumbnail_ref: string | null }>
}

export interface TasteModelStatus {
  trained: boolean
  usable: boolean
  reason: string
  ratings?: number
  cv_auc?: number
}

export interface AnalyticsModelStatus {
  usable: boolean
  reason?: string
  clips?: number
  source_held_out_balanced_accuracy?: number
  structure_summary?: Array<{
    structure: string
    median_retention: number | null
    clips: number
    sources: number
  }>
  coach_report?: string[]
}

export interface AnalyticsLearningStatus {
  state: 'stopped' | 'starting' | 'collecting' | 'waiting' | 'failed'
  error: string
  log: string
}

export interface GameRecommendations {
  generated_at: string
  method: string
  warnings: string[]
  games: Array<{
    title: string
    score: number
    rank: number
    url: string
    news_available: boolean
    channel?: { clips: number; sources: number; median_retention: number }
    news: Array<{ title: string; url: string; publisher: string; published: string }>
  }>
}

export interface LangGraphEdge {
  source: string
  target: string
  conditional: boolean
}

export interface LangGraphWorkflowSpec {
  description: string
  nodes: string[]
  edges: LangGraphEdge[]
  mermaid: string
}

export interface LangChainRuntimeStatus {
  packages: Record<string, string | null>
  native_langchain_ollama: boolean
  langsmith_tracing: boolean
  tools: string[]
}

export interface WorkflowCatalogResponse {
  runtime: LangChainRuntimeStatus
  workflows: Record<string, LangGraphWorkflowSpec>
}

export interface LangGraphStep {
  step: number
  thread_id: string
  checkpoint_id: string
  timestamp: string
  source: string
  nodes: string[]
  summary: Record<string, string | number | boolean | null>
}

export interface JobLangGraphInspection {
  job_id: string
  job_kind: string
  job_state: string
  job_created: string
  job_detail: string
  workflow_name: string | null
  has_checkpoints: boolean
  checkpoint_db_path: string
  report_path: string
  executed_nodes: string[]
  retried_nodes: string[]
  failed_nodes: string[]
  step_count: number
  steps: LangGraphStep[]
  graph: LangGraphWorkflowSpec | null
  runtime: LangChainRuntimeStatus
}
