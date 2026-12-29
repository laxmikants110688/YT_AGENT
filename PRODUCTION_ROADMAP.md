# Production Readiness Roadmap

## Audit scope

Reviewed the Python entry points, dashboard frontend, Windows launchers, dependency and environment templates, documentation, and the existing unit/integration tests. Private runtime credential files were not opened. Credential-pattern scans found no hardcoded provider-token strings in application source, frontend, launchers, or documentation.

## P0 — Critical

- [x] **Check source for hardcoded credentials.** No credential-like token patterns were found. `.env.example` contains placeholders and `.gitignore` excludes local credential files and generated output.
- No reproducible P0 security flaw or release-blocking crash was found in the code-level review.

## P1 — Production Hardening & UX

- [x] **Support accepted silent-video sources.** Audio analysis now treats a missing stream as no detected peaks, and rendering adds a silent track so output and generated effects remain valid.
- [x] **Handle closed stdin at interactive prompts.** EOF now becomes a clear error with safe next steps; cloud consent is never granted implicitly and no research is sent.
- [x] **Keep generated hook/pointer text inside the visual safe area.** Text is resized or shortened to fit; the shared fitter is used for both video overlays and highlight thumbnails.
- [x] **Make a fresh Windows setup actionable.** README now gives the verified Python 3.12 runtime, FFmpeg, virtual-environment, and dependency-install steps required by the launchers.
- [x] **Keep dashboard status understandable during long jobs and status failures.** Running jobs expose the latest recognized generation phase; taste-model status reports when the endpoint is unavailable instead of silently appearing blank.
- [x] **Cancel running Studio jobs safely.** Studio stops each job's isolated worker tree without stopping the shared Ollama service; restart recovery requires interrupted workers to be checked.
- [x] **Distinguish empty selections from missing output.** A reported no-selection result is shown separately from an unexpected successful process with no video.
- [x] **Cover the fixes with regression checks.** Added focused tests for safe text bounds, silent-source analysis, and queue phase reporting.

## P2 — Feature Enhancements

- [x] **Show live generation phase in the queue.** The current CLI phase appears in the job card without requiring users to open its log.
- [x] **Diversify highlight discovery.** Optional transcript discovery and sampled-frame analysis supplement audio, transcript-event, dialogue and timeline proposals. Story guidance remains advisory.
- [x] **Allow pre-render highlight review.** Opt-in approval persists across Studio restarts and renders only approved selections without repeating AI analysis.
- [x] **Review AI-rejected candidates.** Review mode shows unchecked alternatives and enforces the saved clip limit and non-overlapping selections; automatic jobs still render only AI selections.
- [x] **Offer motion proposals and a visual-analysis budget.** Experimental local frame changes supplement existing signals, and users can trade sampled visual coverage for speed.
- [x] **Measure selection against manual annotations.** The local baseline report can compare a saved review plan against an annotated source; it does not measure audience performance.
- [x] **Create cinematic montages from library clips.** Studio supports manual or AI-suggested order, optional local music and opening titles, and locally rendered transitions.
- [x] **Edit review boundaries.** Creators can preview and approve bounded, non-overlapping intervals; adjusted clips use neutral metadata and exclude stale model-training examples.
- [x] **Offer experimental sequence observations.** An opt-in nine-frame contact sheet provides unverified suggestions, with the existing explicit cloud-frame consent.
- [x] **Summarize available audience data by story guidance.** Opt-in first-week metrics show descriptive medians only above minimum group sizes; guidance is not a verified edit or causal explanation.
- [x] **Create creator-trimmed alternate cuts of a selected moment.** The creator sets and previews distinct boundaries; each export counts toward the saved clip limit.
- [x] **Offer a result-first alternate cut.** After creator review of a split point, rendering rearranges video, audio and captions; the split is not automatically recognized as an outcome.
- [ ] **Automatically plan and verify story-based variants.** Local vision can propose a reviewable result-first split, but the result is unverified and does not write narration or guarantee a complete story.
- [x] **Offer a local full-source visual scan.** It samples approximately one frame per second in consecutive windows, proposes unverified moment types, and requires pre-render review.
- [ ] **Validate continuous event recognition.** A local annotation and per-source precision/recall workflow now exists, but the experimental scan does not inspect every frame or reliably confirm kills, rescues or outcomes.
- [x] **Offer source-linked Xbox discovery.** The US chart and recent news provide an exploratory ranking, with optional locally cached channel summaries when enough eligible game-labeled data exists; neither predicts growth.
- [ ] **Evaluate moment discovery and edit quality on independently annotated real gameplay.** Sparse sampled-frame observations do not establish continuous-video event detection or audience outcomes.
- [x] **Support multi-source candidate benchmarks.** A local batch report summarizes annotated snapshots while rejecting duplicate source hashes; it does not replace real annotations or measure event detection.

## Verification

- Full unittest suite passes after the changes (171 tests).
- Python compilation passes.
- Dependency consistency check (`pip check`) passes, and the CLI help entry point starts.
- A synthetic, audio-less video was rendered through the real FFmpeg pipeline; the resulting MP4 was verified to have a video and audio stream.
- Dashboard browser smoke test loaded the settings, queue, and library states using an isolated temporary database. Node.js is unavailable, so a separate JavaScript syntax-check command could not be run.
- Seeded-job browser check verified the live phase appears in the queue card.
- An isolated synthetic Studio browser check verified candidate preview and approval; a real FFmpeg run rendered only the approved synthetic clip. Local vision was also tested on synthetic frames.
- Cinematic montage checks covered the Studio workflow, synthetic local AI ordering, real FFmpeg rendering and the configured duration maximum. Music onset alignment is approximate.
- A Windows integration test verified cancellation of a worker and its descendant. An isolated browser test verified the cancel button, unchecked rejected candidates, and explicit approval. Synthetic FFmpeg footage verified motion-change sampling.
- Isolated browser checks verified edited intervals, preview, approval, validation and responsive layout; a synthetic FFmpeg render used the edited 15-second interval. Sequence analysis and audience-summary provider responses were tested with synthetic data rather than real external requests.
- An isolated browser check verified alternate-cut validation, preview and approval; the approved synthetic source rendered into distinct 20-second and 15-second exports.
- Synthetic FFmpeg checks verified result-first video and audio order, plus silent-source rendering with captions. A real local vision scan produced an unverified suggestion on a uniform-color synthetic segment, demonstrating a false positive; it must not be treated as reliable event recognition.
- Live public US Xbox chart and Google News queries returned results. An isolated browser test verified discovery, selection of a game, a reviewable suggested story split, approval persistence and mobile layout. A synthetic annotation/evaluation exercise verified the workflow, not real-gameplay accuracy.

## Release checks outside this workspace

- This workspace has no Git repository metadata, so whether local credential artifacts are tracked cannot be independently verified here. Confirm the release checkout excludes `.env`, `client_secrets.json`, and `token.json`.
- With user authorization, generic GitHub Copilot and Antigravity account probes succeeded on 2026-12-13; no gameplay, transcript or upload was used. Other cloud providers and YouTube OAuth remain unverified against real accounts.
- Highlight discovery, framing, selection quality, and retention improvements have not been evaluated on independently annotated real gameplay. Vision inspects still frames only; review all outputs before publishing.
