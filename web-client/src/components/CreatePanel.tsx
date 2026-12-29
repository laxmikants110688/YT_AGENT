import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { videoFormats, type Settings, type VideoItem } from '../api/types'

interface Props {
  videos: VideoItem[]
  refresh: () => Promise<void>
  notify: (message: string, isError?: boolean) => void
}

const field = <K extends keyof Settings>(name: K, value: Settings[K]) => ({ [name]: value }) as Pick<Settings, K>

export function CreatePanel({ videos, refresh, notify }: Props) {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.settings().then(setSettings).catch((cause: unknown) => notify(cause instanceof Error ? cause.message : 'Could not load preferences.', true))
  }, [notify])

  const update = <K extends keyof Settings>(key: K, value: Settings[K]) =>
    setSettings((current) => current ? { ...current, ...field(key, value) } : current)

  if (!settings) return <section className="panel create-panel" id="create"><p className="hint">Loading preferences...</p></section>

  const save = async () => {
    await api.saveSettings(settings)
  }

  const submit = async (generate: boolean) => {
    setBusy(true)
    try {
      await save()
      if (generate) {
        const result = await api.enqueue()
        notify(`Queued ${result.ids.length} job(s).`)
      } else notify('Preferences saved for future jobs.')
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not save preferences.', true)
    } finally {
      setBusy(false)
    }
  }

  const factory = async () => {
    setBusy(true)
    try {
      await save()
      const result = await api.contentFactory()
      notify(`Content Factory queued ${result.ids.length} linked generation jobs with review enabled.`)
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not queue the Content Factory.', true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel create-panel" id="create" aria-labelledby="create-heading">
      <div className="section-head"><div><p className="eyebrow">01 / CREATE</p><h2 id="create-heading">Create new Shorts</h2><p className="section-description">Choose your source and video types. Your preferences apply to new jobs.</p></div></div>
      <form onSubmit={(event) => { event.preventDefault(); void submit(false) }}>
        <div className="grid grid-two">
          <label>Gameplay source <span>Local path or video URL</span><div className="input-action"><input value={settings.source} onChange={(event) => update('source', event.target.value)} placeholder="C:\Videos\gameplay.mp4" /><button type="button" className="secondary" onClick={async () => {
            try {
              const selected = await api.pickSource()
              if (selected.path) update('source', selected.path)
            } catch (cause) {
              notify(cause instanceof Error ? cause.message : 'Could not open the file picker.', true)
            }
          }}>Browse</button></div></label>
          <label>Game name <span>Required for explainers</span><input value={settings.game} onChange={(event) => update('game', event.target.value)} placeholder="Gears of War" /></label>
        </div>
        <fieldset><legend>What would you like to create?</legend><div className="choices">
          {videoFormats.map((format) => <label key={format}>
            <input type="checkbox" checked={settings.formats.includes(format)} onChange={(event) => update('formats', event.target.checked ? [...settings.formats, format] : settings.formats.filter((item) => item !== format))} />
            <span><strong>{format.replaceAll('-', ' ')}</strong><small>{format === 'highlights' ? 'Find moments in your source' : 'Generate a narrated Short'}</small></span>
          </label>)}
        </div></fieldset>
        <div className="subsection-title"><h3>Generation settings</h3><span>For newly queued jobs</span></div>
        <div className="grid grid-two">
          <label>AI provider<select value={settings.selector} onChange={(event) => update('selector', event.target.value as Settings['selector'])}>
            <option value="ollama">Ollama (local)</option><option value="copilot">GitHub Copilot</option><option value="antigravity">Google Antigravity</option><option value="gemini">Google Gemini</option><option value="openai">OpenAI</option>
          </select></label>
          <label>Narration<select value={settings.tts_provider} onChange={(event) => update('tts_provider', event.target.value as Settings['tts_provider'])}><option value="kokoro">Kokoro (local)</option><option value="elevenlabs">ElevenLabs (cloud)</option></select></label>
          <label>Maximum highlight clips<input type="number" min="1" max="8" value={settings.max_clips} onChange={(event) => update('max_clips', Number(event.target.value))} /></label>
          <label>Highlight duration <span>15–180 seconds</span><input type="number" min="15" max="180" value={settings.clip_duration} onChange={(event) => update('clip_duration', Number(event.target.value))} /></label>
        </div>
        <div className="quick-setup"><div><strong>Working with quiet gameplay?</strong><p>Use 25-second clips with motion discovery and review enabled.</p></div>
          <button type="button" className="secondary" onClick={() => setSettings({ ...settings, clip_duration: 25, motion_discovery: true, review_highlights: true })}>Apply quiet gameplay setup</button>
        </div>
        <div className="quick-setup retry-setup"><div><strong>Automatic conservative retry</strong><p>If generation fails, Studio retries once using Ollama, fewer clips, shorter timing, no visual/cloud experiments and concurrency 1. Uploads and cancelled jobs are never retried.</p></div>
          <label className="inline-check"><input type="checkbox" checked={settings.auto_retry} onChange={(event) => update('auto_retry', event.target.checked)} />Retry failed generation once</label>
        </div>
        <div className="checks featured-checks">
          <Check label="Review and approve highlight selections before rendering" checked={settings.review_highlights} onChange={(value) => update('review_highlights', value)} />
          <Check label="Propose motion-change windows locally (experimental)" checked={settings.motion_discovery} onChange={(value) => update('motion_discovery', value)} />
          <Check label="Add spoken-word captions to highlights" checked={settings.captions} onChange={(value) => update('captions', value)} />
          <Check label="Auto jump-cut dead air (>0.7s silence with smooth audio crossfades)" checked={Boolean(settings.jump_cut)} onChange={(value) => update('jump_cut', value)} />
        </div>
        <details className="disclosure">
          <summary><span>Advanced options<small>Story, vision, B-roll and learning</small></span></summary>
          <div className="disclosure-body">
            <div className="grid grid-two">
              <label>Story structure<select value={settings.story_structure} onChange={(event) => update('story_structure', event.target.value)}>{['automatic', 'open-loop', 'seamless-loop', 'setup-conflict-resolution', 'result-first', 'countdown', 'myth-evidence-verdict', 'before-after'].map((value) => <option key={value}>{value}</option>)}</select></label>
              <label>Concurrent jobs<input type="number" min="1" max="8" value={settings.concurrency} onChange={(event) => update('concurrency', Number(event.target.value))} /></label>
              <label>Visual analysis<select value={settings.visual_analysis} onChange={(event) => update('visual_analysis', event.target.value as Settings['visual_analysis'])}><option value="off">Off</option><option value="ollama">Ollama vision (local)</option><option value="openai">OpenAI vision (cloud)</option></select></label>
              <label>Visual candidates per region<input type="number" min="1" max="8" value={settings.visual_candidate_limit} onChange={(event) => update('visual_candidate_limit', Number(event.target.value))} /></label>
            </div>
            <fieldset><legend>B-roll for explainers</legend><div className="broll-list">
              {!videos.length ? <span>No videos yet. Generate highlights first.</span> : videos.map((video) => <label key={video.id}><input type="checkbox" checked={settings.b_roll.includes(video.id)} onChange={(event) => update('b_roll', event.target.checked ? [...settings.b_roll, video.id] : settings.b_roll.filter((id) => id !== video.id))} />{video.title}</label>)}
            </div></fieldset>
            <div className="checks">
              <Check label="Scan gameplay with local Ollama vision (requires review)" checked={settings.full_video_scan} onChange={(value) => update('full_video_scan', value)} />
              {settings.full_video_scan && <label>Scan depth<select value={settings.scan_depth} onChange={(event) => update('scan_depth', event.target.value as Settings['scan_depth'])}><option value="quick">Quick: 30 loudest and busiest moments (about 45 min on CPU)</option><option value="full">Full video: much slower, can take hours</option></select></label>}
              <Check label="Suggest result-first story edits (experimental)" checked={settings.auto_story_plan} onChange={(value) => update('auto_story_plan', value)} />
              <Check label="Analyze nine sampled frames per visual candidate" checked={settings.sequence_analysis} onChange={(value) => update('sequence_analysis', value)} />
              <Check label="Discover moments across the transcript" checked={settings.semantic_discovery} onChange={(value) => update('semantic_discovery', value)} />
              <Check label="Use Keep/Reject clips as selector examples" checked={settings.use_feedback_examples} onChange={(value) => update('use_feedback_examples', value)} />
              <Check label="Use the local taste model" checked={settings.use_taste_model} onChange={(value) => update('use_taste_model', value)} />
              <Check label="Use validated experimental YouTube Analytics scores" checked={settings.use_analytics_model} onChange={(value) => update('use_analytics_model', value)} />
            </div>
          </div>
        </details>
        <fieldset className="permissions"><legend>Permissions &amp; privacy</legend><p>Only enable permissions needed for your providers and video types.</p><div className="checks">
          <Check label="Allow automatic narration and rendering for explainer jobs" checked={settings.narration_consent} onChange={(value) => update('narration_consent', value)} />
          <Check label="Authorize selected cloud providers to receive text context; charges may apply" checked={settings.cloud_consent} onChange={(value) => update('cloud_consent', value)} />
          <Check label="Authorize sampled gameplay frames for OpenAI visual analysis" checked={settings.cloud_frame_consent} onChange={(value) => update('cloud_frame_consent', value)} />
        </div></fieldset>
        <div className="actions"><button type="submit" className="secondary" disabled={busy}>Save preferences</button><button type="button" className="secondary" disabled={busy || !settings.source || !settings.game} onClick={() => void factory()}>1-to-many Content Factory</button><button type="button" className="primary" disabled={busy} onClick={() => void submit(true)}>Save &amp; generate</button></div>
      </form>
    </section>
  )
}

function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (value: boolean) => void }) {
  return <label><input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />{label}</label>
}
