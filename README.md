# YouTube Shorts Algorithm Agent

Windows application for finding playbook-optimized gaming Shorts, rendering vertical 1080x1920 videos, and uploading them to YouTube.

## Setup

Use 64-bit Python 3.12 on Windows, and install FFmpeg with both `ffmpeg` and `ffprobe` available on `PATH`. From the project folder, create the environment and install the app dependencies before using either launcher:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

1. Copy `.env.example` to `.env` and replace the placeholder API values.
2. Install and start [Ollama](https://ollama.com), then install the configured model:

```powershell
ollama pull qwen3:4b
ollama list
```

Ollama is the default clip selector and requires the configured local ML model. If the Ollama server is installed but not running, the app starts `ollama serve` itself. Inference progress is streamed while the model works. Multi-clip requests evaluate candidates in separate timeline regions. The model may reject weak or insufficiently supported regions, so fewer clips (or none) may be produced; none are rendered or uploaded if all regions are rejected. Selected clips must not overlap. When no regions are skipped, broader timeline coverage is also enforced. If the selected provider is unavailable or returns an invalid plan, the app stops rather than selecting clips heuristically.
Live trend context includes RSS headlines from PC Gamer, Polygon, Kotaku, Eurogamer, and GameSpot. Only headlines sharing at least two meaningful terms with the region's transcript are passed to selection; this conservative keyword match may miss relevant trends and is not proof of relevance.
When Ollama is selected, Qwen3 thinking is enabled for candidate selection, with a larger generation budget because hidden reasoning shares the token limit with the final response. Ollama makes a separate non-thinking call to format metadata. CPU inference may take a long time per timeline region. When OAuth analytics access is available, the 90-day channel summary is passed to the selected provider as context; it informs selection but does not train or fine-tune the model. The report lists up to eight videos ranked by watch time, not necessarily Shorts. Metrics are historical, may be based on small samples, and do not establish cause or predict future performance.

Local event cues look for dramatic words in the transcript (such as “headshot,” “eliminated,” and “boss defeated”) and high-energy audio moments. Selection also compares additional dialogue-centered and neutral timeline windows. An audio peak is not treated as proof of an action or payoff. These are lightweight proposals, not visual recognition: they cannot confirm that a sniper shot or boss kill actually happened on screen. Generated hook and pointer text is not overlaid on highlights. Spoken-word captions are off by default; pass `--captions` to enable them. Existing videos and source footage may already contain burned-in text; generating a new highlight does not remove that text.

Gemini is an optional cloud selector. Create an API key in [Google AI Studio](https://aistudio.google.com/apikey), add `GEMINI_API_KEY` to `.env`, optionally set `GEMINI_MODEL` (default: `gemini-3.8-flash`), and select Gemini in the launcher or pass `--selector gemini`. Check access with `python shorts_agent.py --gemini-test`; this sends only a generic JSON probe. Gemini selection sends candidate transcript snippets, live trend headlines, and available channel analytics to Google; the raw video stays local. `CLIP_SELECTOR=ollama` keeps the default local.

OpenAI is an optional cloud selector. Add `OPENAI_API_KEY` to `.env` (`OPENAI_KEY` is also accepted), optionally set `OPENAI_MODEL` (default: `gpt-4.1-mini`), and select OpenAI in the launcher or pass `--selector openai`. Check access with `python shorts_agent.py --openai-test`; this sends only a generic JSON probe. OpenAI selection sends candidate transcript snippets, live trend headlines, and available channel analytics to OpenAI; the raw video stays local.

GitHub Copilot and Google Antigravity CLI are also optional cloud selectors for highlights and game explainers:

* **Copilot:** Install the project requirements and set `GITHUB_TOKEN` in the project `.env` to a [supported GitHub token](https://docs.github.com/en/copilot/how-tos/copilot-sdk/setup/github-oauth) with Copilot access. For a fine-grained personal access token, select your personal account as owner and enable the **Copilot Requests** permission; classic personal access tokens are not supported. The app explicitly uses that token instead of a signed-in account or other environment tokens; it does not open a browser. Keep `.env` private. Test access with `python shorts_agent.py --copilot-test` (a small cloud request that may consume quota). The SDK may download its matching runtime on first use; to prepare it in advance, run `python -m copilot download-runtime` inside the project virtual environment. The default `COPILOT_MODEL=gpt-6-luna` is a lightweight model; set a different model in `.env` if your account cannot access it. Copilot usage consumes your plan allowance and can incur charges depending on your budget. Model availability and [pricing](https://docs.github.com/en/copilot/reference/copilot-billing/models-and-pricing) can change.
* **Antigravity:** [Install and authenticate the Antigravity CLI](https://antigravity.google/docs/cli/install) separately. The app finds `agy` on PATH or in its default Windows installation directory. Each invocation sets `toolPermission` to `strict` for that session only, so tool actions requiring approval are denied in headless mode; it uses a temporary working directory. Test access with `python shorts_agent.py --antigravity-test` (a generic cloud request that may incur charges). The default model is `gemini-4-hydrogen-medium`. Model availability can change: run `agy models` and set `ANTIGRAVITY_MODEL` in `.env` to a listed model ID if the default or your existing setting is unavailable. Restart the dashboard after changing `.env`. The app uses cached credentials and does not start a browser login. Billing depends on your Antigravity account or connected Google Cloud project, not the separate Gemini API key; see [billing](https://antigravity.google/docs/pay-as-you-go).

Model costs vary by provider and account; there is no guarantee of the cheapest model or a fixed cost per video. Highlight selection can require multiple model calls. The Copilot session disables tools and workspace customizations; Antigravity uses your installed CLI and its account configuration. Review each provider's terms and budget controls before use.

3. Enable the YouTube Data API and YouTube Analytics API in the Google Cloud project, then place its desktop OAuth `client_secrets.json` in this folder.
4. Start the app normally from an interactive console. If OAuth is missing or needs the updated Analytics permissions, the app opens the browser consent flow automatically and continues after approval. `--auth-only` remains available to connect before generating:

```powershell
.\.venv\Scripts\Activate.ps1
python shorts_agent.py --auth-only
```

If the OAuth client file is missing, Analytics access is declined, or the Analytics API is disabled, the app reports a warning and continues selecting with transcript, audio, and trend signals.
If an Analytics request returns HTTP 403, the warning includes Google's error reason. Enable the YouTube Analytics API in the same Google Cloud project as the OAuth client for `accessNotConfigured`; for `insufficientPermissions`, grant Analytics read access again (if needed, move `token.json` aside before rerunning `--auth-only`). Also confirm the authorized Google account manages the channel.

## Desktop App (Windows)

Run once from the project folder:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe desktop_app.py --install-shortcut
```

Then open **Shorts Studio** from the Desktop or Start menu. It shows the same interface and data in its own window with no console, using Microsoft Edge WebView2 (included with current Windows). It rebuilds the interface only when its sources change (Node.js required). Closing the window while jobs run asks first, then cancels them; queued jobs resume next time. If the browser Studio is already running, the window only displays it. Startup problems are logged to `output\web\desktop.log`.

This is a launcher for this project folder, not a standalone installer: keep the folder, `.venv`, FFmpeg and Node.js in place, and recreate the shortcut if you move the folder.

## Local Web Dashboard

Double-click `Run Shorts Studio.bat`, or run `.\.venv\Scripts\python.exe web_app.py --open`, then visit `http://127.0.0.1:8765`. Keep the console window open while jobs run. The server binds to this computer only; it has no multi-user accounts and must not be exposed through a network proxy. Preferences and job records are stored locally under `output\web`; API keys stay in `.env`, not in the dashboard settings.

The launcher now builds the React/TypeScript Studio from `web-client\` before starting the Python backend. Node.js and npm are required. The launcher installs frontend dependencies with `npm ci` when needed and serves the hashed production build from the same loopback origin, preserving the existing CSRF and byte-range video protections. For frontend development:

```powershell
cd web-client
npm run dev
```

Vite runs on `http://127.0.0.1:5173` and proxies `/api` requests to the Python dashboard on port 8765.

The upgraded Studio includes:

* manual clipping from a local MP4/M4V or supported video URL such as Twitch, with exact non-overlapping in/out points, start/end preview, optional local transcription/captions, and no AI selection or cloud model calls;
* gaming-only viral outlier research with explicit public-data caveats and quota limits;
* React create, review, timeline trim, queue, montage, library, and system panels;
* native Windows source-file selection, provider/hardware status, and previewed storage cleanup;
* vertical 9:16, widescreen 16:9, and square cinematic export profiles;
* kinetic ASS captions, `-14 LUFS` mastering, automatic B-roll ducking, full upload metadata, playlists, thumbnails, and scheduled publishing;
* pre-publish viral scorecards and plain-English analytics coach summaries.
* one bounded automatic generation retry with conservative local settings. A failed job can restart once with Ollama, fewer/shorter clips, no cloud or visual experiments, captions enabled, review enabled, and concurrency 1. Cancelled jobs, creator-review states, no-selection results, interrupted-worker states, and uploads are not automatically retried.

**Storage → Clean up old files** removes files older than a chosen number of days: Studio downloads, command-line downloads, the analysis cache, uploaded clips, or clips never uploaded. Clip categories are off by default. **Preview cleanup** lists what would be removed; nothing is deleted until you confirm, and deletion skips the Recycle Bin. It waits for queued, running and interrupted jobs, and keeps the saved source and B-roll, sources of jobs awaiting review, and clips with an unfinished upload. Clip metadata remains for analytics and explainer duplicate checks. Source files outside `output\` are never touched. Do not clean downloads while a command-line run is using them.

The **Creator Tools** section also provides:

* **Cover frame picker:** extract six evenly spaced 1280×720 candidates, rank them by simple sharpness/contrast signals, add optional title text, and save the selected frame as the upload thumbnail.
* **Shorts safe-zone overlays:** toggle UI-risk regions over review and library previews.
* **Local watch folders:** register absolute recording folders and detect completed files only after repeated stable-size observations. Scanning runs while Studio is open and remains local.
* **Licensed music/SFX drawer:** index absolute audio folders for MP3/WAV/M4A/AAC/FLAC/OGG assets and preview them in-browser. Add only media you own or are licensed to use.
* **Packaging advisor:** generate pinned-comment drafts and, when enough historical cohorts exist, cautious UTC publish-time suggestions.
* **A/B packaging tracker:** create title/thumbnail variants and append immutable manual or imported metric snapshots. This records evidence but does not automatically rewrite a YouTube video or claim causality.

Use the navigation to jump between **Create**, **Queue**, **Montage**, and **Library**. The overview counts use the recent jobs shown in the queue. Under Create, expand **Advanced options** for story structure, vision, B-roll, and learning settings. **Apply quiet gameplay setup** changes the draft to 25-second clips with motion discovery and review enabled; it does not change providers or permissions, and takes effect only after saving or generating.

**Discover → Scan Xbox trends** reads the public US Xbox most-played chart, then searches Google News for each of the first eight Xbox console titles. The chart titles are sent to Google; channel data is not. A transparent heuristic combines chart position and recent distinct news publishers, not measured growth, viewer demand or predicted channel results. It cannot discover games outside the first eight, so upcoming and emerging titles may be missed. If any news lookup fails, all ranking uses chart position alone. Use the linked sources and independently verify release details.

The view can show locally cached first-week channel retention by explicitly entered game name for at least five eligible clips from three source filenames, each with at least 50 views. This is descriptive and does not change ranking or establish causality. Enter the game name when creating highlights; older clips without it cannot be matched. The existing opt-in Analytics collector must run after eligible clips are uploaded; this scan does not start OAuth or collect new analytics. The channel comparison may be absent until enough data is available.

Choose any combination of highlights, Did you know?, Top 5, latest news, and lore. Select existing library clips as B-roll, or select highlights with no B-roll to generate clips first; explainers wait for those clips. If no highlights are produced, dependent explainers fail with a visible message. Save your consent to automatic narration and, if selected, cloud processing: queued jobs then run without per-job prompts. Cloud AI can receive transcript snippets, trends, channel analytics or research text; ElevenLabs receives narration. Review provider charges. Each job keeps the preferences it was queued with, even if you later change them.

Set highlight duration to 15-180 seconds; the default keeps the existing approximately 58-second behavior. A source must be at least as long as a custom duration. In the library, expand **Review selection evidence** to see saved selection cues for highlights with selection context, including compatible older highlights. These cues are estimates, not proof of what happened. Short clips of 30 seconds or less omit the mid-roll CTA.

Choose **Story structure** to guide highlight selection and explainer writing: open loop and payoff, seamless replay loop, setup-conflict-resolution, result first, countdown, myth-evidence-verdict, or before-and-after. Automatic preserves the existing behavior. The selection is saved with each job and in new clip metadata. CLI users can pass `--story-structure open-loop` (see `--help` for all choices). These are best-effort AI instructions, not guaranteed edits: this setting alone does not rearrange footage, and a seamless replay transition is not automatically created or verified. The optional result-first alternate described below is a separate, creator-reviewed edit. Explainers must still respect source evidence, duplicate checks, and Top 5 requirements. Review the final video.

### Optional highlight discovery, vision and review

These settings are off by default and apply to newly queued highlight jobs:

* **Discover moments across the transcript** sends five-minute transcript sections to the selected AI to suggest additional moments. With a cloud selector, the full timestamped transcript is sent to that provider and charges may apply. The model's suggested interval must fit the selected duration; longer moments are skipped. The app prefers a preceding speech boundary when it fits, but does not guarantee a complete story or payoff. CLI: `--semantic-discovery`.
* **Propose motion-change windows locally** samples low-resolution frames and suggests windows with changes, which can help find candidates in footage with little commentary. It is experimental and may increase processing time; camera movement or scene cuts can also trigger it, so it does not confirm meaningful action. CLI: `--motion-discovery`.
* **Highlight visual analysis** samples three still frames per visually analyzed candidate. **Visual candidates per region** defaults to two in Studio (1–8): fewer can be faster, but other candidates are not visually sampled and their visual events can be missed. CLI defaults to eight; set `--visual-candidate-limit 2` to reduce it. For local vision, install and start Ollama and run `ollama pull qwen2.5vl:3b`; optionally set `OLLAMA_VISION_MODEL` in `.env`. For cloud vision, configure `OPENAI_API_KEY` and optionally `OPENAI_VISION_MODEL`. Selecting OpenAI requires the separate **sampled gameplay frames** consent checkbox even if the text selector is local. CLI: `--visual-analysis ollama` or `--visual-analysis openai --confirm-cloud-frames`. OpenAI receives the sampled images and may charge for them; raw video files are not uploaded. The observations may be wrong and cannot verify events between frames; local CPU analysis can still be slow.
* **Analyze nine sampled frames** optionally replaces the three-frame analysis with a sequence of nine stills for each visually analyzed candidate. The model describes the beginning, middle and end and suggests an unverified moment format, or uncertainty. This is not continuous-video analysis or confirmed event detection. It needs a visual provider, may take longer, and with OpenAI sends the additional frames under the same explicit frame-sharing consent. The selected text AI may also receive the resulting descriptions. CLI: `--visual-analysis ollama --sequence-analysis`.
* **Scan gameplay with local Ollama vision** samples approximately one still per second from 12-second segments. **Scan depth: Quick** (default) checks only the 30 segments with the loudest audio and largest picture changes, about 45 minutes on a CPU-only PC, and can miss quiet moments. **Full video** checks every segment, takes hours on a CPU, and supports sources up to 72 minutes. Each segment result is saved in the analysis cache, so a cancelled or failed scan resumes where it stopped, and a later full scan reuses quick-scan results. CLI: `--full-video-scan --scan-depth quick|full`. It proposes up to 12 unverified candidates for selection; it does not inspect every video frame and can miss brief events or misclassify footage. It requires the configured local `OLLAMA_VISION_MODEL` and Studio's pre-render review. Frames stay local; a cloud text selector receives the resulting candidate descriptions under its existing consent. The scan does not guarantee a selected clip.
* **Suggest result-first story edits** asks local Ollama vision to inspect nine sampled frames of each selected clip and propose a possible payoff frame or abstain. Enable review and set the maximum to at least two clips. The proposed split appears in review and pre-fills an alternate cut; preview, adjust and approve it yourself. Model descriptions and splits are unverified, may be wrong, and are not narration or proof of a story. A separate alternate counts toward the clip limit.
* **Review and approve highlight selections before rendering** pauses the job after selection without occupying a worker. Open its expanded review workspace in the job list, use candidate shortcuts and preview source intervals when the browser supports the MP4 source, select the clips to keep, and choose **Render selected highlights**. Closing the workspace keeps the current draft while the page remains open; only approval saves it. AI-rejected candidates are unchecked and must be explicitly selected; they use generic metadata and may not be interesting. Select at least one non-overlapping clip, up to the saved clip limit, or cancel the review to discard them all. The approved job resumes without repeating selection or cloud requests. A changed or missing source cannot be rendered. Awaiting reviews survive Studio restarts; dependent explainers wait for approved highlights. Review data, including the transcript, source path and AI evidence, is saved locally as `output\web_jobs\<job-id>\highlight_review.json`; treat it as private.

In reviews with a saved source duration, adjust start and end seconds for each selected clip and preview the revised interval. Edited clips must be 15–180 seconds, within the source, and non-overlapping. Earlier reviews without a saved duration remain approvable but cannot be edited. Evidence refers to the original interval, not necessarily the revised footage; edited clips use neutral metadata and are excluded from AI training examples. Approved-interval evaluation also uses the revised boundaries.

To make a different cut of the same selected moment, choose **Add alternate cut**, adjust its boundaries, and preview it before approval. Set the maximum highlight clips high enough first: every alternate is a separate export and counts toward that limit. Alternate trims must have different boundaries; result-first cuts differ by their ordering. Each must substantially overlap its selected highlight and must not overlap a different selected highlight. Alternate cuts use neutral metadata and original evidence is marked as potentially stale.

For a **Result first** alternate, select that editing style and mark the source timestamp where the result begins. Studio previews and renders the portion after that point first, followed by the earlier portion; it also reorders the source audio and spoken-word captions. The split must be at least two seconds inside both boundaries. This is a hard cut, not automatically narrated or guaranteed to make narrative sense: the creator must verify the split and final export. Without a usable AI suggestion, the default split is 75% of the interval, not detected proof of a result.

### Annotating events and evaluating a scan

Review the **entire** source in a video player independently of the scan output. Create a local annotation file, add every visible event using source timestamps in seconds, then mark the review complete. Supported labels are `clutch`, `rescue`, `boss` and `failure`. Define and apply them consistently, include negative videos with no events, and use multiple independently reviewed videos. Do not mark an unreviewed video complete.

```powershell
.\.venv\Scripts\python.exe event_annotations.py create "C:\Videos\gameplay.mp4" "C:\Videos\events.json"
.\.venv\Scripts\python.exe event_annotations.py add "C:\Videos\events.json" --type rescue --start 120 --end 128
.\.venv\Scripts\python.exe event_annotations.py finish "C:\Videos\events.json" --reviewed-entire-video
.\.venv\Scripts\python.exe event_annotations.py evaluate "C:\Videos\events.json" "output\web_jobs\<job-id>\event_scan.json"
```

The scan report is saved locally when an opt-in Studio full-video scan completes. It includes all proposed scan windows before candidate selection; annotations and scans are tied to the same SHA-256 source and duration. Evaluation reports one-to-one same-type matches at temporal intersection-over-union of at least 0.1, precision, recall and false positives. A no-event video is useful for measuring false positives. These are descriptive per-source measurements, not proof of reliable event recognition; the current sampled model has produced false positives and has not been validated on annotated gameplay.

The AI can reject all candidates. Vision, discovery and story guidance do not guarantee a strong hook, a payoff, factual accuracy or better audience performance. Review the original and final video before publishing.

The opt-in analytics collector also summarizes first-week average-view-percentage by saved story guidance for eligible highlights with at least 50 views. It displays the median only for groups with at least five clips and three distinct source filenames; filenames do not guarantee independent sources. Older clips without saved guidance are excluded. This is descriptive, not a controlled comparison or evidence that a structure caused performance. It cannot verify that the requested structure was actually achieved.

The queue shows estimates for queued and running jobs. **Usually take** is the median run time of your past completed jobs with the same format and similar settings; it does not account for video length. **Left in this step** appears for counted steps such as a full-video gameplay scan, based on the pace observed so far, and covers only that step.

The concurrency setting allows 1–8 simultaneous jobs. Jobs use isolated output and temporary assets under `output\web_jobs`; local LLM, transcription, and rendering throughput still depends on available CPU/GPU, memory, and provider limits. Explainers with the same game name run sequentially to preserve duplicate checks; other jobs can run concurrently. Use **Cancel running job** to stop its worker and owned subprocesses; already completed videos remain available. The shared Ollama service is not stopped, and a model or cloud request already accepted by a service may continue and incur charges. Closing the server stops monitoring but may leave worker or FFmpeg processes running. On restart, previously running or cancelling jobs are marked interrupted and the queue is paused; check the displayed process ID and any child processes in Task Manager, inspect the output, then confirm they have stopped to resume the queue. Interrupted jobs are not automatically retried. Restart Studio after updating the application to load the new controls.

### Cinematic montage

In **Cinematic montage**, select 2–8 existing library videos and arrange them with **Up** and **Down**. Optionally select **Suggest order with saved AI provider**, then review or adjust the suggestion. AI ordering uses only the selected clip titles; it does not watch the footage. The saved provider and its existing cloud consent apply, so a cloud provider receives those titles and may charge for the request. Manual ordering and rendering do not call an AI provider.

Choose a maximum duration from 15–180 seconds (default 180), optionally enter an opening title, and optionally provide an absolute path to a local MP3, WAV, M4A, AAC, FLAC, or OGG track you have permission to use. Then choose **Queue cinematic montage**. Rendering is local; it mixes music quietly with original audio, loops the track as needed, and uses short video and audio crossfades. The app attempts to align some transitions to detected audio onsets, but this is not reliable beat tracking. If the clips exceed the maximum duration, the beginning of each is kept and the remainder is trimmed to share the available time; if they are shorter, the montage is shorter. No footage is added, source text is not removed, and the original files remain unchanged. Review the result before publishing.

The output and its metadata appear in the library and under `output\web_jobs\<job-id>\shorts_ready`. Job settings, including the local music path, remain in the local dashboard database and job directory. Existing per-clip music, speech, captions and watermarks are retained, so mixing may need manual review.

Review videos in the library, including the script and citations for explainers. Keep/reject labels can be exported as JSONL for future dataset curation; they do **not** train or fine-tune a model by themselves (see "Learning from Keep/Reject" below). Web feedback is stored separately from CLI feedback; newly generated web highlights include their selection context, whereas older clips may not have it. Citation links and snippets are not automatic fact-checking.

### Learning from Keep/Reject

To summarize the latest dashboard ratings without training or sending data elsewhere, run
`.\.venv\Scripts\python.exe feedback_learning.py --baseline`. The report counts reviewed
generated clips and saved selection context, not missed source moments or viral performance.
An independent set of source videos with manually marked highlights is still needed to
measure candidate recall.

#### Candidate recall baseline

For each permission-cleared local source, capture a reproducible snapshot using the existing
audio and transcription pipeline (this does not select clips or call a cloud AI provider):

```powershell
.\.venv\Scripts\python.exe baseline_eval.py capture "C:\Videos\gameplay.mp4" "C:\Videos\gameplay-baseline.json"
```

The snapshot contains the source path and hash, transcript, audio peaks and analysis time; keep
it private. Transcription runs locally, though Faster-Whisper may download model weights on its
first use. Capture refuses to overwrite an existing snapshot. Review the *entire original source*
and edit `highlights` to include each interesting interval, for example
`[{"start_sec": 12.0, "end_sec": 20.0}]`; then set `annotations_complete` to `true`. If no
moments are worth keeping, leave the list empty after review.

```powershell
.\.venv\Scripts\python.exe baseline_eval.py evaluate "C:\Videos\gameplay-baseline.json" --max-clips 3
.\.venv\Scripts\python.exe baseline_eval.py evaluate "C:\Videos\gameplay-baseline.json" --max-clips 3 --clip-duration 30
.\.venv\Scripts\python.exe baseline_eval.py evaluate-batch "C:\Videos\gameplay-baseline.json" "C:\Videos\another-baseline.json" --max-clips 3
```

The report counts a marked moment as covered when one proposed window overlaps at least 50% of
its duration. It reports both the original and expanded-candidate recall, before timeline-region
filtering, and reports null recall for a source with no marked moments. This evaluates
candidate proposals only—not the AI's final choices, editing quality or actual audience
performance. Keep the same snapshots and settings for comparisons, and use multiple distinct
sources for a meaningful evaluation.

The batch command reports pooled recall and the mean per annotated source, rejects duplicate
source hashes, and separately counts sources with no marked moments. It does not measure false
positives on those empty sources, recognize events, or prove that the sample represents real use.

For a Studio job with a saved pre-render review, also compare its proposed or approved
selections against the same source annotations:

```powershell
.\.venv\Scripts\python.exe baseline_eval.py evaluate "C:\Videos\gameplay-baseline.json" --review-plan "output\web_jobs\<job-id>\highlight_review.json"
```

The source's SHA-256 must match the annotated snapshot. The report measures how many marked
moments are at least half covered and how many selected clips match a marked moment. If the
review was approved, only approved clips are measured. These overlap metrics are not a measure
of edit quality, audience retention or a guarantee of better clips.

1. **Prompt examples (no training):** tick "Show the selector my past Keep/Reject clips as examples" in the dashboard, or pass `--use-feedback-examples` on the CLI. Up to 3 approved and 3 rejected clips (event, transcript snippet, title, hook) are added to each region-selection prompt as untrusted taste signals. Only clips with selection context are used. Transcript snippets go to the chosen provider, as candidates already do.
2. **Local taste model (automatic, CPU only):** every Keep/Reject click in the dashboard retrains a small logistic-regression scorer (`output\web\taste_model.json`) in seconds, using candidate features (audio intensity, event cue and timing, transcript length and words). It is activated only with 20+ rated clips (6+ of each label) and a cross-validated AUC of at least 0.6; the dashboard shows its status. With "Give the selector scores from my local taste model" ticked (CLI: `--use-taste-model`), the selector sees an advisory 0-100 score per candidate. The LLM still makes the final choice and may reject all candidates; scores never filter or select clips. Limits: it learns only your taste among LLM-picked clips, not YouTube performance, and it cannot improve titles or hooks. Manual retrain: `python feedback_learning.py --train-taste-model`.
3. **Fine-tuning dataset:** run `python feedback_learning.py` (reads the dashboard database; or `--input exported.jsonl`). It writes `output\finetune\train.jsonl`, `validation.jsonl` (chat format) and `rejected_for_evaluation.jsonl`. Only **kept** clips become training targets, because a reject does not say which clip was correct; rejects are kept to measure the tuned model. Fewer than ~200 kept clips will overfit.
4. **Train (outside this app):** use a LoRA tool such as Unsloth or LLaMA-Factory on a base matching your Ollama model (for example Qwen3 4B) with `train.jsonl`, export to GGUF, then `ollama create my-shorts-picker -f Modelfile` (with `FROM` pointing to the GGUF) and set `OLLAMA_MODEL=my-shorts-picker` in `.env`. Training needs a GPU and is not run by this project.
 Authorize YouTube once using `python shorts_agent.py --auth-only` in the project virtual environment, then enter a title, description, visibility, and audience setting in the upload dialog. The default visibility is private; YouTube may enforce private visibility. Web uploads use the chosen visibility and do not apply the CLI cadence guardrail or add videos to its master playlist. If an upload outcome is uncertain, check YouTube Studio before confirming the video was not uploaded and enabling a retry; otherwise a duplicate may be created.

### Experimental YouTube Analytics ranking

This opt-in proof of concept runs collection in a separate process. It reads completed dashboard uploads and their local highlight manifests, then requests per-video YouTube Analytics for the first seven UTC calendar days after each upload. It waits at least nine days after upload to allow for reporting delays, and excludes clips with fewer than 50 first-week views. Only dashboard-uploaded highlights with saved selection context and source filenames can be matched; older videos, CLI uploads, and explainers are not training examples. The video ID and reporting dates are sent to YouTube Analytics; the local transcript features and model stay on this computer.

Authorize Analytics with `.\.venv\Scripts\python.exe shorts_agent.py --auth-only`. In Studio, select **Enable analytics learning** to collect immediately and every 24 hours while the dashboard is running. This also saves the preference to use validated scores for future highlights. **Disable analytics learning** stops collection and turns off that preference; previously queued jobs retain their settings. Collection stops when the dashboard stops and must be enabled again after restart. The status and expandable log show failures; disable and enable to retry. An abrupt dashboard shutdown may leave a single collection process running until it finishes. You can also run a one-shot collection manually:

```powershell
.\.venv\Scripts\python.exe analytics_poc.py
```

For periodic refresh without Studio, run `.\.venv\Scripts\python.exe analytics_poc.py --interval-hours 24` in a separate console and keep it open; Ctrl+C stops it. Do not run both schedulers together: overlapping collections are rejected. Errors stop the process and are displayed; the last successful model file remains in `output\web\analytics_poc.json`.

The experiment requires at least 20 eligible clips from 10 different source videos and source-held-out balanced accuracy of at least 0.6 before saving a usable model. A small CPU model ranks above/below median first-week average view percentage, not total views. It uses grouped evaluation, but small datasets can still be misleading; upload timing, audience, promotion, editing, and other factors affect results. It does not establish cause or predict virality. If there are insufficient or indistinguishable data, it reports why and does not activate a model.

The dashboard shows the experiment's latest status beside **Use validated experimental YouTube Analytics scores for highlights**. Once validated, opt in there, or use `--use-analytics-model` on the CLI. Restart the dashboard after updating the app to show the option. Scores are advisory only, are not calibrated probabilities, and never replace evidence or the selector's final decision. When a cloud selector is chosen, these scores are sent to that provider along with the candidate context. Review suggestions and generated videos before publishing.

## Game Trivia, Lore, and News Shorts

Choose **Game trivia, lore, or news Short** from `Run Shorts Agent.bat` to make a narrated explainer from clips already rendered under `output/shorts_ready`. The interactive flow asks for the game, a format (Did you know?, Top 5, latest news, or lore/hidden details), and which existing MP4 clips to use as B-roll.

Research runs with ordinary HTTP requests only; this mode does not open a browser or start YouTube OAuth. It searches Google News RSS generally and with a publisher-focused query for IGN, Kotaku, GameSpot, GamesRadar+, and TechCrunch, and uses Wikipedia's API for lore/reference context. Google receives the game name in these searches; the sites are not scraped directly. Availability and relevance vary, so a publisher may have no usable results. The app combines results across searches, deduplicates URLs, and includes up to eight sources. News results are conservatively matched to game-name terms, so relevant results can be missed. Latest-news results must have an RSS publication date within the previous 30 days; undated, future-dated, and stale items are excluded. It displays cited titles, dates, URLs, and excerpts before narration, and saves the script and citation URLs beside each rendered Short in a `.sources.json` file. Google News excerpts are often short snippets rather than full articles. Completed CLI and dashboard sidecars are used as persistent duplicate history across explainer formats: previously used news stories are excluded, all matching-game scripts are provided to the writer, and similar scripts or individual facts are blocked before narration or rendering. Keep the sidecars beside their MP4s for this check to persist. This uses approximate text matching and model instructions, not semantic fact verification: reworded repetitions can be missed, and distinct content can be blocked. Review results before publishing. As history grows, sending all matching scripts increases model context and potential cloud usage. Run explainer jobs for a game sequentially; simultaneous CLI jobs or differently named dashboard jobs can check history before the other finishes. Treat generated claims as a sourced draft and review the actual sources before publishing; citations do not automatically verify claims, and Wikipedia is secondary, not an official game source.

Game explainers use local Kokoro narration by default. Install project requirements; the first narration run downloads Kokoro model weights and English language data:

```powershell
pip install -r requirements.txt
```

Configure the Kokoro voice in `.env` if desired:

```dotenv
KOKORO_LANG_CODE=a
KOKORO_VOICE=af_heart
```

The default voice is American English. Set `KOKORO_LANG_CODE` to the language matching your chosen Kokoro voice. To use the optional ElevenLabs cloud provider instead, configure:

```dotenv
ELEVENLABS_API_KEY=your_elevenlabs_api_key
ELEVENLABS_VOICE_ID=your_elevenlabs_voice_id
ELEVENLABS_MODEL_ID=eleven_multilingual_v2
ELEVENLABS_OUTPUT_FORMAT=mp3_44100_128
```

The source excerpts and relevant previous scripts are sent to the selected writing model. With Ollama, they remain local; with a cloud selector, the app asks before sending the research text. B-roll video files stay local. The writing prompt asks for conversational, natural-sounding gamer-to-gamer narration, an accurate curiosity-building opening, and smooth spoken pacing instead of repetitive list transitions or forced calls to subscribe. The generated script is previewed before narration is generated. Kokoro synthesizes locally; its first run downloads model weights. ElevenLabs is optional and uses account quota. Narration is mixed over gameplay audio at 5% volume so the voice remains clear. This mode does not add captions or subtitles. For Top 5, the model writes a hook and five distinct source-supported spoken segments, which the app assembles into one narration. An invalid Ollama response receives one corrective retry. Videos show a large 1-5 marker while each spoken point is presented; marker timing is estimated from word position in the narration, so pauses may cause slight drift. Review the script and citations before proceeding; source support is not automatically fact-checked.

Local Ollama requests time out after 600 seconds without streamed output by default. Change `OLLAMA_READ_TIMEOUT_SECONDS` in `.env` if your machine needs a different limit. If generation times out, check `ollama ps` and wait for any active inference to finish before retrying; the app does not automatically retry a possibly still-running request.

Run the mode directly:

```powershell
python shorts_agent.py --mode game-explainer
python shorts_agent.py --mode game-explainer --game "Gears of War: E-Day" --topic-format did-you-know
python shorts_agent.py --mode game-explainer --game "Gears of War" --topic-format lore --b-roll "C:\Videos\short_1.mp4" --confirm-tts
python shorts_agent.py --mode game-explainer --tts-provider elevenlabs
```

Use `--selector ollama`, `--selector gemini`, `--selector openai`, `--selector copilot`, or `--selector antigravity` to choose the writing model. Kokoro is the default narration provider; use `--tts-provider elevenlabs` to opt into ElevenLabs. For non-interactive runs, supply `--game`, `--topic-format`, at least one `--b-roll`, and `--confirm-tts`. Cloud model calls also require `--confirm-cloud-research`, which explicitly authorizes sending research text without a prompt even when a console is available. The dashboard passes this flag when cloud consent has been saved. This mode creates local output only; it does not upload automatically.

## Render Shorts

```powershell
python shorts_agent.py --source "C:\Videos\gameplay.mp4" --max-clips 3
python shorts_agent.py --source "C:\Videos\gameplay.mp4" --captions
python shorts_agent.py --source "C:\Videos\gameplay.mp4" --clip-duration 30
python shorts_agent.py --source "https://www.youtube.com/watch?v=VIDEO_ID" --max-clips 2
python shorts_agent.py --source "C:\Videos\gameplay.mp4" --selector gemini
python shorts_agent.py --source "C:\Videos\gameplay.mp4" --selector openai
python shorts_agent.py --gemini-test
python shorts_agent.py --openai-test
```

For a one-click Windows run, double-click `Run Shorts Agent.bat` and choose a YouTube link, Twitch link, or local video file, then choose a maximum of 1-8 Shorts and the selector. Spoken-word captions are off by default. Cloud selectors ask for confirmation before sending text context. The selected model may return fewer than the limit if it doesn't find enough compelling moments.

The app does not fine-tune Qwen or another provider model during clip generation. Analytics and detected events are context/signals only. Fine-tuning requires a curated, labeled dataset and a separate training workflow; the current local signal detector does not train model weights.
Before a highlight or explainer is added to the library, FFprobe checks its duration, 1080x1920 dimensions, H.264 video, AAC audio, and pixel format. A failed check is reported and the partial video is removed; visual and editorial quality still require review.
No selection strategy, trend signal, score, or model can guarantee a Short will go viral. Review footage, overlays, claims, and performance in YouTube Studio before drawing conclusions.
To build a local labeled set from reviewed results, pass `--collect-feedback`. After rendering, mark each Short keep/reject/skip; prompts, model outputs, clip details, transcript context, and your labels are appended locally to `output/training_feedback.jsonl`. Only keep/reject ratings are recorded. The `.jsonl` file is data for later curation/training, not a model that the app trains automatically.

## Render and Upload

```powershell
python shorts_agent.py --source "C:\Videos\gameplay.mp4" --max-clips 2 --upload
```

Use `--force-upload` only when intentionally bypassing the built-in seven-day cadence guardrail.

## Optional

Place `assets\KomikaAxis.ttf` in the assets folder to prefer it over the automatically downloaded Bangers font.
