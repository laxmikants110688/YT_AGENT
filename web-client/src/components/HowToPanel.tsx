const workflow = [
  ['1', 'Discover', 'Use Gaming Viral Radar, Xbox US charts, Steam Breakout Radar, or Comment Mining to pick a winning angle.'],
  ['2', 'Create', 'Browse to licensed gameplay (or send directly from Watch Folders), enter the game, enable captions or Auto Jump-Cut, and save preferences.'],
  ['2A', 'Manual clip', 'Skip AI selection and set exact non-overlapping in/out points directly from the source preview.'],
  ['2B', 'Creator OS', 'Build 16:9 chaptered Long-Form videos, 1-to-5 Flywheel Shorts, 2-voice Debates, Reply Shorts, and Brand DNA cards.'],
  ['3', 'Review', 'Enable pre-render review, inspect evidence, trim the opening and approve useful clips.'],
  ['4', 'Polish', 'Apply Brand Kit caption presets, split-screen facecam layouts, -14 LUFS mastering, visual cards or montages.'],
  ['5', 'Publish', 'Run Pre-Flight safety checks, test titles in the Mobile Feed A/B preview, copy chapters/polls and upload or schedule.'],
]

const immediate = [
  ['Thumbnail frame selector', 'Six extracted candidates with sharpness signals, optional text and automatic upload attachment are now available in Library.'],
  ['Best-time advisor', 'Eligible analytics cohorts produce deterministic UTC suggestions with explicit evidence and caveats.'],
  ['Pinned comment drafts', 'Generate locally from the selected video title and game; copy a draft from Creator Tools or Growth Pack.'],
  ['Safer watch folder + Quick Auto-Clip', 'Studio scans registered local folders every 15 seconds for stable recordings and offers 1-click Send to Create or Quick Auto-Clip.'],
  ['SFX/music drawer', 'Index licensed music and SFX folders, then preview supported audio files in the Studio.'],
  ['YouTube safe-zone preview', 'Toggle Shorts UI-risk overlays over Library and highlight review previews.'],
  ['16:9 Long-Form Studio & 1-to-5 Flywheel', 'Generate 3–8 chapter 16:9 breakdowns with visual cards, Karaoke ASS captions, chapters.txt and thumbnails, then extract 1–5 vertical Shorts linked back to the full video.'],
  ['Data-Driven Visual Cards', 'Design and preview Brand-Kit-styled Stat Cards, Steam CCU Charts, Patch-Note Callouts, Quotes, and Reply Comment Bubbles in 9:16 or 16:9.'],
  ['2-Voice Debate & Myth vs. Fact', 'Produce rapid back-and-forth Shorts using two contrasting local Kokoro voices with speaker-colored captions and comment-debate hooks.'],
  ['Auto Jump-Cut & Dead-Air Trimmer', 'Detect silences (>0.7s) via FFmpeg silencedetect, inspect pacing heatmaps, and tighten commentary with smooth 30ms audio crossfades.'],
  ['Channel Brand Kit ("Studio DNA")', 'Save channel colors, 4 caption presets (MrBeast Pop, Hormozi Bold, Gaming Neon, Clean), split-screen facecam crop boxes, voices, tone, and banned clickbait words.'],
  ['Comment-Section Miner & Reply Shorts', 'Paste any YouTube URL/ID to rank top viewer questions and queue a Reply Short with a 0–4s comment-bubble overlay in one click.'],
  ['Growth Pack & Mobile Feed A/B Preview', 'Generate 5 psychological title variants, auto-chapters, pinned comments and community polls, and test truncation inside a Dark/Light simulated mobile feed.'],
  ['Pre-Flight Safety & Copyright Guardrail', 'Screen titles, scripts, and transcripts for advertiser-friendly triggers, banned phrases, music license notes, and source citations before publishing.'],
  ['Steam Breakout Radar & 72h Patch Notes', 'Spot Steam titles jumping 10+ ranks week-over-week with official patch notes from the last 72 hours directly inside Creator OS.'],
  ['Stage Checkpoints & RAM-Safe Handoff', 'Jobs save stage checkpoints so failed or cancelled runs can resume where they left off, and Ollama models automatically unload before heavy local audio/render steps.'],
]

export function HowToPanel() {
  return (
    <section className="panel howto-panel" id="how-to" aria-labelledby="howto-heading">
      <div className="section-head">
        <div>
          <p className="eyebrow">GUIDE / HOW TO USE</p>
          <h2 id="howto-heading">Studio quick guide</h2>
          <p className="section-description">A compact production loop for creating, reviewing and publishing gaming videos.</p>
        </div>
      </div>

      <div className="howto-hero">
        <img src="/studio-workflow.gif" alt="Animated guide showing Discover, Create, Review, Polish and Publish steps" width="720" height="400" />
        <div className="howto-summary">
          <strong>Recommended first run</strong>
          <ol>
            <li>Open Viral Radar and choose one clear gaming topic.</li>
            <li>Import owned or licensed gameplay.</li>
            <li>Generate 2–3 clips with review and captions enabled.</li>
            <li>Approve only moments with a visible hook and payoff.</li>
            <li>Run the scorecard, then upload privately or schedule.</li>
          </ol>
          <p className="hint">On this laptop, start with concurrency 1. Use cloud providers only when their consent and billing controls are understood.</p>
        </div>
      </div>

      <div className="workflow-cards">
        {workflow.map(([number, title, text]) => (
          <article className="workflow-card" key={number}>
            <span>{number}</span>
            <h3>{title}</h3>
            <p>{text}</p>
          </article>
        ))}
      </div>

      <div className="howto-columns">
        <div>
          <h3>Daily recipes</h3>
          <details open>
            <summary>Manual clipping without AI selection</summary>
            <p>Open Manual clip, load a local MP4/M4V, add up to eight exact 15–180 second ranges, preview the boundaries, optionally enable captions and queue. No AI selection, trend research or cloud selector is used.</p>
          </details>
          <details>
            <summary>One highlight from a recording</summary>
            <p>Create → Highlights → review enabled → 25–58 seconds → captions → Save &amp; generate → review in Queue → Library → scorecard → upload.</p>
          </details>
          <details>
            <summary>Game fact, lore or news video</summary>
            <p>Choose a game, narration consent and B-roll. Select one explainer format. Review citations and the final voice-over; generated claims are not automatic fact-checks.</p>
          </details>
          <details>
            <summary>One source into multiple formats</summary>
            <p>Enter both source and game, then click Content Factory. Explain only after highlight review; dependent jobs wait for approved B-roll.</p>
          </details>
          <details>
            <summary>Long-form montage</summary>
            <p>Choose 2–8 library clips, select 16:9, arrange the order, optionally add licensed music and queue the render.</p>
          </details>
          <details>
            <summary>16:9 Chaptered Long-Form + 1-to-5 Shorts Flywheel</summary>
            <p>Open Creator OS → Studios → enter a game and 3–8 chapters, optionally select B-roll and background music, and click Queue 16:9 Long-Form Video. Once rendered, pick it in the 1-to-5 Flywheel box to auto-cut up to five vertical Shorts with Related Video CTAs.</p>
          </details>
          <details>
            <summary>2-Voice Gamer Debate or Myth vs. Fact Short</summary>
            <p>Set Voice A and Voice B in Creator OS → Brand DNA, then open Creator OS → Studios → choose Debate or Myth vs. Fact, pick B-roll clips, and queue. Studio synthesizes alternating local Kokoro voices with speaker-colored captions.</p>
          </details>
          <details>
            <summary>Mine viewer comments into a Reply Short</summary>
            <p>Open Creator OS → Growth, Comments &amp; Feed Lab → paste any YouTube video URL/ID → Mine Comments → pick a high-scoring viewer question and click Turn into Reply Short to render a 0–4s comment-bubble overlay with narration.</p>
          </details>
          <details>
            <summary>Pre-publish audit, Mobile Feed A/B test &amp; Jump-Cut</summary>
            <p>In Creator OS → Growth, Comments &amp; Feed Lab, pick any library video to run the Pre-Flight Safety Guardrail, compare 5 title variants in the Dark/Light Mobile Feed preview, copy chapters/polls, or analyze and apply Auto Jump-Cut silence trimming.</p>
          </details>
          <details>
            <summary>Style your channel with Brand DNA &amp; Visual Cards</summary>
            <p>Open Creator OS → Brand DNA &amp; Visual Cards to save colors, caption presets, facecam split-screen layouts, watermark placement, and banned phrases—then test broadcast Stat, Steam CCU, Patch-Note, or Quote cards before rendering.</p>
          </details>
        </div>
        <div>
          <h3>If something fails</h3>
          <details open>
            <summary>Resume from stage checkpoint</summary>
            <p>Failed and cancelled jobs show their completed stages in the Queue. Click Resume from checkpoint to continue from the next unfinished stage instead of redoing completed script, download, or voice work.</p>
          </details>
          <details>
            <summary>Open the job log first</summary>
            <p>Queue → expand the failed job → inspect the log. Fix missing sources, provider configuration or consent rather than repeatedly retrying the same request.</p>
          </details>
          <details>
            <summary>Local AI is slow</summary>
            <p>Set concurrency to 1, stop other local workloads and wait for any existing Ollama or Whisper process to finish. Overnight/deep runs should not overlap normal editing.</p>
          </details>
          <details>
            <summary>Upload status is uncertain</summary>
            <p>Check YouTube Studio before resolving the upload. A retry after an already-completed upload can create a duplicate.</p>
          </details>
          <details>
            <summary>Generated facts look suspicious</summary>
            <p>Open the source citations, verify the original sources and remove unsupported claims. Citations do not prove a generated sentence is correct.</p>
          </details>
        </div>
      </div>

      <div className="roadmap-now">
        <div className="section-head">
          <div>
            <p className="eyebrow">NEW / IMPLEMENTED CREATOR TOOLS</p>
              <h3>Immediately actionable roadmap features now available</h3>
              <p className="section-description">These additions reuse the existing backend, media paths and local dashboard database.</p>
          </div>
        </div>
        <div className="roadmap-grid">
          {immediate.map(([title, detail]) => (
            <article key={title}>
              <h4>{title}</h4>
              <p>{detail}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  )
}
