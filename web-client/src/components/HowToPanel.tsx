const workflow = [
  ['1', 'Discover', 'Use Gaming Viral Radar to find a focused game, event or curiosity angle.'],
  ['2', 'Create', 'Browse to licensed gameplay, enter the game, select formats and save preferences.'],
  ['2A', 'Manual clip', 'Skip AI selection and set exact non-overlapping in/out points directly from the source preview.'],
  ['3', 'Review', 'Enable pre-render review, inspect evidence, trim the opening and approve useful clips.'],
  ['4', 'Polish', 'Add captions, master audio, create an explainer or export a 9:16, 16:9 or square montage.'],
  ['5', 'Publish', 'Preview, run the viral scorecard, complete metadata and upload or schedule the video.'],
]

const immediate = [
  ['Thumbnail frame selector', 'Six extracted candidates with sharpness signals, optional text and automatic upload attachment are now available in Library.'],
  ['Best-time advisor', 'Eligible analytics cohorts produce deterministic UTC suggestions with explicit evidence and caveats.'],
  ['Pinned comment drafts', 'Generate locally from the selected video title and game; copy a draft from Creator Tools.'],
  ['Safer watch folder', 'Studio scans registered local folders every 15 seconds and accepts only stable, non-zero recordings.'],
  ['SFX/music drawer', 'Index licensed music and SFX folders, then preview supported audio files in the Studio.'],
  ['YouTube safe-zone preview', 'Toggle Shorts UI-risk overlays over Library and highlight review previews.'],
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
        </div>
        <div>
          <h3>If something fails</h3>
          <details open>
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
