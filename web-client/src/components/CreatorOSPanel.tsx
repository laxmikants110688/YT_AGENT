import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { VideoItem } from '../api/types'

interface Props {
  videos: VideoItem[]
  refresh: () => Promise<void>
  notify: (message: string, isError?: boolean) => void
}

type StudioTab = 'studios' | 'growth' | 'brand'

export function CreatorOSPanel({ videos, refresh, notify }: Props) {
  const [tab, setTab] = useState<StudioTab>('studios')

  // Long-Form 16:9 & Flywheel state
  const [lfGame, setLfGame] = useState('')
  const [lfChapters, setLfChapters] = useState(5)
  const [lfMusic, setLfMusic] = useState('')
  const [lfCaptions, setLfCaptions] = useState(true)
  const [lfBroll, setLfBroll] = useState<string[]>([])
  const [flywheelVideo, setFlywheelVideo] = useState('')
  const [flywheelCount, setFlywheelCount] = useState(5)

  // 2-Voice Debate state
  const [debateGame, setDebateGame] = useState('')
  const [debateMode, setDebateMode] = useState<'debate' | 'myth-vs-fact'>('debate')
  const [debateTopic, setDebateTopic] = useState('')
  const [debateBroll, setDebateBroll] = useState<string[]>([])

  // Steam Breakout Radar state
  const [steamLoading, setSteamLoading] = useState(false)
  const [steamData, setSteamData] = useState<Awaited<ReturnType<typeof api.steamTrends>> | null>(null)

  // Comment Miner + Reply Short state
  const [commentUrl, setCommentUrl] = useState('')
  const [commentGame, setCommentGame] = useState('')
  const [commentBroll, setCommentBroll] = useState<string[]>([])
  const [mined, setMined] = useState<Awaited<ReturnType<typeof api.mineComments>> | null>(null)

  // Growth Pack + Mock Mobile Feed + Pre-Flight + Jump-Cut state
  const [inspectVideo, setInspectVideo] = useState('')
  const [growthPack, setGrowthPack] = useState<Awaited<ReturnType<typeof api.videoGrowthPack>> | null>(null)
  const [preflight, setPreflight] = useState<Awaited<ReturnType<typeof api.videoPreflight>> | null>(null)
  const [pacing, setPacing] = useState<Awaited<ReturnType<typeof api.jumpCutVideo>> | null>(null)
  const [feedDark, setFeedDark] = useState(true)
  const [activeVariantIdx, setActiveVariantIdx] = useState(0)

  // Brand Kit ("Studio DNA") state
  const [kit, setKit] = useState<Record<string, unknown> | null>(null)
  const [presets, setPresets] = useState<Array<{ id: string; label: string }>>([])
  const [bannedInput, setBannedInput] = useState('')

  // Visual Cards preview state
  const [cardType, setCardType] = useState<'stat' | 'ccu-chart' | 'patch-notes' | 'quote' | 'comment-bubble'>('stat')
  const [cardOrientation, setCardOrientation] = useState<'vertical' | 'horizontal'>('vertical')
  const [cardTitle, setCardTitle] = useState('Steam Player Peak')
  const [cardMetric, setCardMetric] = useState('142,800')
  const [cardSub, setCardSub] = useState('+38% in 24h')
  const [cardPreview, setCardPreview] = useState<string>('')

  useEffect(() => {
    void api.brandKit().then((res) => {
      setKit(res.brand_kit)
      setPresets(res.caption_presets)
      const phrases = Array.isArray(res.brand_kit.banned_phrases) ? (res.brand_kit.banned_phrases as string[]) : []
      setBannedInput(phrases.join(', '))
    }).catch(() => {
      // Optional load
    })
  }, [])

  const toggleId = (list: string[], id: string) =>
    list.includes(id) ? list.filter((item) => item !== id) : [...list, id]

  const runLongform = async () => {
    try {
      await api.enqueueLongform({
        game: lfGame,
        chapter_count: lfChapters,
        b_roll: lfBroll,
        music: lfMusic.trim() || undefined,
        captions: lfCaptions,
      })
      notify(`Queued ${lfChapters}-chapter 16:9 Long-Form video for ${lfGame}.`)
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not queue Long-Form video.', true)
    }
  }

  const runFlywheel = async () => {
    if (!flywheelVideo) return
    try {
      await api.enqueueFlywheel(flywheelVideo, { max_shorts: flywheelCount, captions: true })
      notify(`Queued 1-to-${flywheelCount} Long-Form -> Shorts Flywheel.`)
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not queue Flywheel.', true)
    }
  }

  const runDebate = async () => {
    try {
      await api.enqueueDebate({
        game: debateGame,
        mode: debateMode,
        topic_hint: debateTopic,
        b_roll: debateBroll,
      })
      notify(`Queued 2-voice ${debateMode} Short for ${debateGame}.`)
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not queue 2-voice Debate Short.', true)
    }
  }

  const scanSteam = async () => {
    setSteamLoading(true)
    try {
      setSteamData(await api.steamTrends(72))
      notify('Steam Breakout Radar updated.')
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Steam breakout scan failed.', true)
    } finally {
      setSteamLoading(false)
    }
  }

  const scanComments = async () => {
    try {
      const res = await api.mineComments(commentUrl, 40)
      setMined(res)
      notify(`Scanned ${res.total_scanned} comments and ranked top Reply-Short opportunities.`)
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Comment mining failed.', true)
    }
  }

  const makeReplyShort = async (author: string, text: string, likes: number) => {
    try {
      const broll = commentBroll.length ? commentBroll : videos.slice(0, 1).map((v) => v.id)
      await api.enqueueReplyShort({
        game: commentGame || 'Gaming',
        author,
        comment_text: text,
        likes,
        b_roll: broll,
      })
      notify(`Queued Reply Short answering ${author}.`)
      await refresh()
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not queue Reply Short.', true)
    }
  }

  const loadVideoDiagnostics = async (videoId: string) => {
    setInspectVideo(videoId)
    setActiveVariantIdx(0)
    setPacing(null)
    if (!videoId) {
      setGrowthPack(null)
      setPreflight(null)
      return
    }
    try {
      const [pack, guard] = await Promise.all([
        api.videoGrowthPack(videoId),
        api.videoPreflight(videoId),
      ])
      setGrowthPack(pack)
      setPreflight(guard)
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not load video growth pack.', true)
    }
  }

  const runJumpCut = async (dryRun: boolean) => {
    if (!inspectVideo) return
    try {
      const res = await api.jumpCutVideo(inspectVideo, { dry_run: dryRun, min_silence_sec: 0.7 })
      setPacing(res)
      if (!dryRun && res.trimmed) {
        notify(`Saved jump-cut Short (${res.removable_seconds}s of dead air removed).`)
        await refresh()
      } else if (!dryRun) {
        notify('No removable dead air (>0.7s) found in this video.')
      }
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Jump-cut operation failed.', true)
    }
  }

  const saveKit = async () => {
    if (!kit) return
    try {
      const payload = {
        ...kit,
        banned_phrases: bannedInput.split(',').map((s) => s.trim()).filter(Boolean),
      }
      const res = await api.saveBrandKit(payload)
      setKit(res.brand_kit)
      notify('Channel Brand Kit (Studio DNA) saved.')
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not save Brand Kit.', true)
    }
  }

  const generateCardPreview = async () => {
    try {
      const spec: Record<string, unknown> = { type: cardType, orientation: cardOrientation }
      if (cardType === 'stat') {
        spec.label = cardTitle
        spec.metric = cardMetric
        spec.delta = cardSub
        spec.source = 'Steam / Studio Data'
      } else if (cardType === 'ccu-chart') {
        spec.title = cardTitle
        spec.values = [18000, 29000, 44000, 81000, 142800]
        spec.labels = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri']
      } else if (cardType === 'patch-notes') {
        spec.heading = cardTitle
        spec.bullets = [cardMetric, cardSub].filter(Boolean)
      } else if (cardType === 'quote') {
        spec.quote = cardMetric
        spec.author = cardTitle
        spec.publisher = cardSub
      } else {
        spec.author = cardTitle
        spec.comment_text = cardMetric
        spec.likes = 420
      }
      const res = await api.previewVisualCard(spec)
      setCardPreview(res.data_url)
      notify(`Rendered ${cardType} visual card preview.`)
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not render visual card.', true)
    }
  }

  const selectedVariant = growthPack?.title_variants[activeVariantIdx]

  return (
    <section className="panel creator-os-panel" id="creator-os" aria-labelledby="creator-os-heading">
      <div className="section-head">
        <div>
          <p className="eyebrow">CREATOR OS / ALL-IN-ONE STUDIO</p>
          <h2 id="creator-os-heading">Long-Form, Flywheel, Growth Intelligence &amp; Brand DNA</h2>
          <p className="section-description">
            16:9 chaptered videos, 1-to-5 Shorts Flywheel, 2-voice debates, Steam breakouts, comment mining, mobile feed preview, pre-flight guardrails, jump-cuts, and visual cards.
          </p>
        </div>
        <div className="tab-row" role="tablist" aria-label="Creator OS tabs">
          <button type="button" role="tab" aria-selected={tab === 'studios'} className={tab === 'studios' ? 'primary' : 'secondary'} onClick={() => setTab('studios')}>Studios (16:9 / Flywheel / Debate)</button>
          <button type="button" role="tab" aria-selected={tab === 'growth'} className={tab === 'growth' ? 'primary' : 'secondary'} onClick={() => setTab('growth')}>Growth, Comments &amp; Feed Lab</button>
          <button type="button" role="tab" aria-selected={tab === 'brand'} className={tab === 'brand' ? 'primary' : 'secondary'} onClick={() => setTab('brand')}>Brand DNA &amp; Visual Cards</button>
        </div>
      </div>

      {tab === 'studios' && (
        <div className="creator-tools-grid">
          <article>
            <h3>16:9 Chaptered Long-Form Studio</h3>
            <p className="hint">Researches sources, writes 3–8 chapters, renders data-driven visual cards, Karaoke ASS captions, -14 LUFS audio, YouTube chapters, and a 1280×720 thumbnail with stage checkpoints.</p>
            <label>Game / Topic<input value={lfGame} onChange={(e) => setLfGame(e.target.value)} placeholder="Gears of War: E-Day" /></label>
            <label>Chapters (3–8)<input type="number" min={3} max={8} value={lfChapters} onChange={(e) => setLfChapters(Number(e.target.value))} /></label>
            <label>Optional background music (absolute path)<input value={lfMusic} onChange={(e) => setLfMusic(e.target.value)} placeholder="C:\Music\track.mp3" /></label>
            <label className="inline-check"><input type="checkbox" checked={lfCaptions} onChange={(e) => setLfCaptions(e.target.checked)} />Burn Karaoke ASS captions</label>
            <fieldset><legend>Optional gameplay B-roll</legend>
              <div className="broll-list">{videos.slice(0, 8).map((v) => <label key={v.id}><input type="checkbox" checked={lfBroll.includes(v.id)} onChange={() => setLfBroll(toggleId(lfBroll, v.id))} />{v.title}</label>)}</div>
            </fieldset>
            <button type="button" className="primary" disabled={!lfGame.trim()} onClick={() => void runLongform()}>Queue 16:9 Long-Form Video</button>
          </article>

          <article>
            <h3>1-to-5 Long-Form → Shorts Flywheel</h3>
            <p className="hint">Extracts the punchiest chapters from a finished Long-Form video into vertical 9:16 Shorts linked back via Related Video CTA metadata.</p>
            <label>Parent video
              <select value={flywheelVideo} onChange={(e) => setFlywheelVideo(e.target.value)}>
                <option value="">Choose a library video</option>
                {videos.map((v) => <option key={v.id} value={v.id}>{v.title} ({v.kind})</option>)}
              </select>
            </label>
            <label>Shorts to extract (1–5)<input type="number" min={1} max={5} value={flywheelCount} onChange={(e) => setFlywheelCount(Number(e.target.value))} /></label>
            <button type="button" className="primary" disabled={!flywheelVideo} onClick={() => void runFlywheel()}>Run 1-to-{flywheelCount} Flywheel</button>
          </article>

          <article>
            <h3>2-Voice Gamer Debate &amp; Myth vs. Fact</h3>
            <p className="hint">Uses two contrasting local Kokoro voices (Brand Kit Voice A vs Voice B) with speaker-colored captions and debate comment hooks.</p>
            <label>Game<input value={debateGame} onChange={(e) => setDebateGame(e.target.value)} placeholder="Elden Ring" /></label>
            <label>Format
              <select value={debateMode} onChange={(e) => setDebateMode(e.target.value as 'debate' | 'myth-vs-fact')}>
                <option value="debate">2-Voice Gamer Debate (Hype vs Skeptic)</option>
                <option value="myth-vs-fact">Myth vs. Fact Breakdown</option>
              </select>
            </label>
            <label>Optional angle / claim<input value={debateTopic} onChange={(e) => setDebateTopic(e.target.value)} placeholder="Is the new DLC boss actually fair?" /></label>
            <fieldset><legend>B-roll clips (required)</legend>
              <div className="broll-list">{videos.slice(0, 8).map((v) => <label key={v.id}><input type="checkbox" checked={debateBroll.includes(v.id)} onChange={() => setDebateBroll(toggleId(debateBroll, v.id))} />{v.title}</label>)}</div>
            </fieldset>
            <button type="button" className="primary" disabled={!debateGame.trim() || !debateBroll.length} onClick={() => void runDebate()}>Queue 2-Voice Short</button>
          </article>
        </div>
      )}

      {tab === 'growth' && (
        <div className="creator-tools-grid">
          <article>
            <h3>Steam Breakout Radar &amp; 72h Patch Notes</h3>
            <p className="hint">Spots Steam games jumping 10+ ranks week-over-week alongside fresh patch notes from the last 72 hours.</p>
            <button type="button" className="secondary" disabled={steamLoading} onClick={() => void scanSteam()}>{steamLoading ? 'Scanning Steam...' : 'Scan Steam Breakouts'}</button>
            {steamData && (
              <div className="tool-list">
                {steamData.breakout_games.map((g) => (
                  <div key={g.appid}>
                    <strong>#{g.rank} {g.title} (+{g.rank_jump} ranks)</strong>
                    <span>CCU: {g.ccu.toLocaleString()}</span>
                    {g.patch_news.slice(0, 2).map((n) => <small key={n.url || n.title}>Patch: {n.title}</small>)}
                    <button type="button" className="secondary" onClick={() => { setLfGame(g.title); setDebateGame(g.title); setTab('studios') }}>Use in Studios</button>
                  </div>
                ))}
                {!steamData.breakout_games.length && <p className="hint">No +10 rank breakouts detected; showing top chart games below.</p>}
                {steamData.top_games.slice(0, 5).map((g) => (
                  <div key={g.appid}>
                    <strong>#{g.rank} {g.title}</strong>
                    <span>CCU: {g.ccu.toLocaleString()} · {g.patch_news.length} recent patch note(s)</span>
                  </div>
                ))}
              </div>
            )}
          </article>

          <article>
            <h3>Comment-Section Idea Miner &amp; Reply Shorts</h3>
            <p className="hint">Paste any YouTube video URL/ID to rank top viewer questions and turn one into a Reply Short with a 0–4s comment bubble overlay.</p>
            <div className="inline-form">
              <input value={commentUrl} onChange={(e) => setCommentUrl(e.target.value)} placeholder="https://youtube.com/watch?v=..." />
              <button type="button" className="secondary" disabled={!commentUrl.trim()} onClick={() => void scanComments()}>Mine Comments</button>
            </div>
            <label>Game label for Reply Shorts<input value={commentGame} onChange={(e) => setCommentGame(e.target.value)} placeholder="Gears of War" /></label>
            <fieldset><legend>B-roll for Reply Short</legend>
              <div className="broll-list">{videos.slice(0, 6).map((v) => <label key={v.id}><input type="checkbox" checked={commentBroll.includes(v.id)} onChange={() => setCommentBroll(toggleId(commentBroll, v.id))} />{v.title}</label>)}</div>
            </fieldset>
            {mined && (
              <div className="tool-list">
                {mined.ideas.slice(0, 6).map((idea) => (
                  <div key={idea.comment_id || idea.text}>
                    <strong>{idea.author} · Score {idea.opportunity_score}</strong>
                    <span>{idea.text}</span>
                    <small>{idea.reasons.join(' · ')} · {idea.likes} likes</small>
                    <button type="button" className="secondary" onClick={() => void makeReplyShort(idea.author, idea.text, idea.likes)}>Turn into Reply Short</button>
                  </div>
                ))}
              </div>
            )}
          </article>

          <article>
            <h3>Growth Pack, Mobile Feed A/B Preview, Pre-Flight &amp; Jump-Cut</h3>
            <label>Inspect library video
              <select value={inspectVideo} onChange={(e) => void loadVideoDiagnostics(e.target.value)}>
                <option value="">Choose a library video</option>
                {videos.map((v) => <option key={v.id} value={v.id}>{v.title}</option>)}
              </select>
            </label>

            {preflight && (
              <div className={`preflight-box preflight-${preflight.status}`}>
                <strong>Pre-Flight Safety: {preflight.status.toUpperCase()} ({preflight.ready_to_publish ? 'Ready' : 'Review Required'})</strong>
                {preflight.findings.map((f, i) => <p key={i}>[{f.severity.toUpperCase()}] {f.message} {f.matches.length ? `(${f.matches.join(', ')})` : ''}</p>)}
                {!preflight.findings.length && <p className="hint">All {preflight.passed_checks.length} advertiser, copyright, citation &amp; Brand Kit checks passed.</p>}
              </div>
            )}

            {inspectVideo && (
              <div className="actions">
                <button type="button" className="secondary" onClick={() => void runJumpCut(true)}>Analyze Dead Air / Pacing</button>
                <button type="button" className="primary" onClick={() => void runJumpCut(false)}>Apply Auto Jump-Cut</button>
              </div>
            )}

            {pacing && (
              <p className="hint">
                Pacing: {pacing.original_duration_sec}s → {pacing.trimmed_duration_sec}s · Dead air: {pacing.dead_air_seconds}s ({pacing.silence_ratio_percent}%) · Est. {pacing.estimated_cuts_per_min} cuts/min
              </p>
            )}

            {growthPack && selectedVariant && (
              <>
                <div className="actions">
                  <button type="button" className="secondary" onClick={() => setFeedDark((d) => !d)}>Switch to {feedDark ? 'Light' : 'Dark'} Mobile Feed</button>
                  <button type="button" className="secondary" onClick={() => void navigator.clipboard.writeText(growthPack.chapters_text).then(() => notify('Chapters copied.'))}>Copy Chapters</button>
                  <button type="button" className="secondary" onClick={() => void navigator.clipboard.writeText(`${growthPack.community_poll.question}\n${growthPack.community_poll.options.join('\n')}`).then(() => notify('Community poll copied.'))}>Copy Poll</button>
                </div>
                <div className="variant-pills">
                  {growthPack.title_variants.map((v, idx) => (
                    <button key={v.id} type="button" className={idx === activeVariantIdx ? 'primary' : 'secondary'} onClick={() => setActiveVariantIdx(idx)}>{v.id}: {v.angle}</button>
                  ))}
                </div>
                <div className={`mock-mobile-feed ${feedDark ? 'feed-dark' : 'feed-light'}`}>
                  <div className="mock-feed-card">
                    <img src={`/api/videos/${inspectVideo}/thumbnail/file`} alt="Thumbnail preview" onError={(e) => { (e.target as HTMLImageElement).style.display = 'none' }} />
                    <div className="mock-feed-meta">
                      <strong>{selectedVariant.mobile_preview}</strong>
                      <small>{String(kit?.channel_name || 'Your Channel')} · Just now · {selectedVariant.char_count}/{selectedVariant.mobile_limit} chars {selectedVariant.truncates_on_mobile ? '(Truncates on mobile!)' : '(Clean fit)'}</small>
                    </div>
                  </div>
                  <div className="mock-feed-card competitor-card">
                    <div className="mock-feed-meta">
                      <strong>[Competitor Benchmark] Top Niche Video Title Here</strong>
                      <small>Niche Competitor · 142K views · 6 hours ago</small>
                    </div>
                  </div>
                </div>
                <details><summary>Auto-Chapters, Pinned Comments &amp; Community Poll</summary>
                  <pre className="job-log">{growthPack.chapters_text}</pre>
                  {growthPack.pinned_comments.map((pc) => <p key={pc.style}><strong>{pc.style}:</strong> {pc.text}</p>)}
                  <p><strong>Community Poll:</strong> {growthPack.community_poll.question}</p>
                  <ul>{growthPack.community_poll.options.map((opt) => <li key={opt}>{opt}</li>)}</ul>
                </details>
              </>
            )}
          </article>
        </div>
      )}

      {tab === 'brand' && (
        <div className="creator-tools-grid">
          <article>
            <h3>Channel Brand Kit (&ldquo;Studio DNA&rdquo;)</h3>
            {kit ? (
              <>
                <div className="grid grid-two">
                  <label>Channel Name<input value={String(kit.channel_name || '')} onChange={(e) => setKit({ ...kit, channel_name: e.target.value })} /></label>
                  <label>Handle<input value={String(kit.channel_handle || '')} onChange={(e) => setKit({ ...kit, channel_handle: e.target.value })} /></label>
                  <label>Primary Color<input type="color" value={String(kit.primary_color || '#FFE500')} onChange={(e) => setKit({ ...kit, primary_color: e.target.value })} /></label>
                  <label>Accent Color<input type="color" value={String(kit.accent_color || '#00E5FF')} onChange={(e) => setKit({ ...kit, accent_color: e.target.value })} /></label>
                  <label>Caption Preset
                    <select value={String(kit.caption_preset || 'mrbeast-pop')} onChange={(e) => setKit({ ...kit, caption_preset: e.target.value })}>
                      {presets.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                    </select>
                  </label>
                  <label>Vertical Layout Mode
                    <select value={String(kit.layout_mode || 'blurred-canvas')} onChange={(e) => setKit({ ...kit, layout_mode: e.target.value })}>
                      <option value="blurred-canvas">Blurred Canvas (Default)</option>
                      <option value="split-screen-facecam">Split-Screen Facecam + Gameplay</option>
                      <option value="full-bleed">Full-Bleed Action Crop</option>
                    </select>
                  </label>
                  <label>Kokoro Voice A (Host / Myth)<input value={String(kit.voice_a || 'af_heart')} onChange={(e) => setKit({ ...kit, voice_a: e.target.value })} /></label>
                  <label>Kokoro Voice B (Skeptic / Fact)<input value={String(kit.voice_b || 'am_michael')} onChange={(e) => setKit({ ...kit, voice_b: e.target.value })} /></label>
                  <label>Watermark Position
                    <select value={String(kit.watermark_position || 'drift')} onChange={(e) => setKit({ ...kit, watermark_position: e.target.value })}>
                      <option value="drift">Moving Drift</option>
                      <option value="top-left">Top Left</option>
                      <option value="top-right">Top Right</option>
                      <option value="bottom-left">Bottom Left</option>
                      <option value="off">Off</option>
                    </select>
                  </label>
                  <label>Music License Attribution<input value={String(kit.music_license_note || '')} onChange={(e) => setKit({ ...kit, music_license_note: e.target.value })} /></label>
                </div>
                <label>Tone of Voice<input value={String(kit.tone_of_voice || '')} onChange={(e) => setKit({ ...kit, tone_of_voice: e.target.value })} /></label>
                <label>Banned Clickbait Phrases (comma-separated)<input value={bannedInput} onChange={(e) => setBannedInput(e.target.value)} /></label>
                <button type="button" className="primary" onClick={() => void saveKit()}>Save Brand Kit</button>
              </>
            ) : <p className="hint">Loading Brand Kit...</p>}
          </article>

          <article>
            <h3>Data-Driven Visual Card Designer</h3>
            <p className="hint">Render crisp broadcast Stat Cards, Steam CCU Charts, Patch-Note Callouts, Quotes, or Reply Comment Bubbles styled with your Brand Kit.</p>
            <div className="grid grid-two">
              <label>Card Type
                <select value={cardType} onChange={(e) => setCardType(e.target.value as typeof cardType)}>
                  <option value="stat">Stat Card</option>
                  <option value="ccu-chart">Steam CCU Chart</option>
                  <option value="patch-notes">Patch-Note Callout</option>
                  <option value="quote">Quote Pop-Up</option>
                  <option value="comment-bubble">YouTube Comment Bubble</option>
                </select>
              </label>
              <label>Orientation
                <select value={cardOrientation} onChange={(e) => setCardOrientation(e.target.value as 'vertical' | 'horizontal')}>
                  <option value="vertical">Vertical 9:16 (1080×1920)</option>
                  <option value="horizontal">Horizontal 16:9 (1920×1080)</option>
                </select>
              </label>
            </div>
            <label>Heading / Author / Label<input value={cardTitle} onChange={(e) => setCardTitle(e.target.value)} /></label>
            <label>Primary Metric / Quote / Bullet 1<input value={cardMetric} onChange={(e) => setCardMetric(e.target.value)} /></label>
            <label>Delta / Publisher / Bullet 2<input value={cardSub} onChange={(e) => setCardSub(e.target.value)} /></label>
            <button type="button" className="primary" onClick={() => void generateCardPreview()}>Render Card Preview</button>
            {cardPreview && <img className="card-preview-img" src={cardPreview} alt="Visual card preview" />}
          </article>
        </div>
      )}
    </section>
  )
}
