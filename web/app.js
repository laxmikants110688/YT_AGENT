"use strict";

const token = document.querySelector('meta[name="shorts-token"]').content;
const $ = id => document.getElementById(id);
let savedBroll = [];
let videoSignature = "";
let lastJobSignature = "";
let analyticsBusy = false;
let analyticsState = "stopped";
let analyticsStatusRequest = 0;
let montageOrder = [];
let montageVideos = new Map();

async function api(path, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Shorts-Token": token},
    body: JSON.stringify(data)
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
  return result;
}

function notify(message, error = false) {
  const notice = $("notice");
  notice.textContent = message;
  notice.className = error ? "error" : "";
  notice.style.display = "block";
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function readSettings() {
  return {
    source: $("source").value.trim(), game: $("game").value.trim(),
    selector: $("selector").value, tts_provider: $("tts_provider").value,
    max_clips: Number($("max_clips").value), clip_duration: Number($("clip_duration").value),
    story_structure: $("story_structure").value, visual_analysis: $("visual_analysis").value,
    visual_candidate_limit: Number($("visual_candidate_limit").value), motion_discovery: $("motion_discovery").checked,
    sequence_analysis: $("sequence_analysis").checked,
    full_video_scan: $("full_video_scan").checked,
    auto_story_plan: $("auto_story_plan").checked,
    concurrency: Number($("concurrency").value),
    formats: [...document.querySelectorAll('input[name="format"]:checked')].map(input => input.value),
    b_roll: [...document.querySelectorAll('input[name="broll"]:checked')].map(input => input.value),
    captions: $("captions").checked, semantic_discovery: $("semantic_discovery").checked, review_highlights: $("review_highlights").checked, cloud_consent: $("cloud_consent").checked, cloud_frame_consent: $("cloud_frame_consent").checked,
    narration_consent: $("narration_consent").checked, use_feedback_examples: $("use_feedback_examples").checked,
    use_taste_model: $("use_taste_model").checked, use_analytics_model: $("use_analytics_model").checked
  };
}

function populateSettings(settings) {
  for (const id of ["source", "game", "selector", "tts_provider", "max_clips", "clip_duration", "concurrency", "story_structure", "visual_analysis", "visual_candidate_limit"]) $(id).value = settings[id];
  for (const id of ["captions", "semantic_discovery", "motion_discovery", "sequence_analysis", "full_video_scan", "auto_story_plan", "review_highlights", "cloud_consent", "cloud_frame_consent", "narration_consent", "use_feedback_examples", "use_taste_model", "use_analytics_model"]) $(id).checked = settings[id];
  for (const input of document.querySelectorAll('input[name="format"]')) input.checked = settings.formats.includes(input.value);
  savedBroll = settings.b_roll;
}

function renderBroll(videos) {
  const current = new Set([...document.querySelectorAll('input[name="broll"]:checked')].map(input => input.value));
  if (!$("broll").dataset.loaded) savedBroll.forEach(id => current.add(id));
  const list = $("broll");
  list.replaceChildren();
  list.dataset.loaded = "1";
  if (!videos.length) list.append(element("span", "No videos yet. Generate highlights first or select highlights above."));
  for (const video of videos) {
    const label = element("label");
    const input = element("input");
    input.type = "checkbox"; input.name = "broll"; input.value = video.id; input.checked = current.has(video.id);
    label.append(input, document.createTextNode(video.title));
    list.append(label);
  }
}

function renderMontage(videos) {
  montageVideos = new Map(videos.map(video => [video.id, video]));
  montageOrder = montageOrder.filter(id => montageVideos.has(id));
  const library = $("montage-library"); library.replaceChildren();
  if (!videos.length) library.append(element("span", "No library clips available yet."));
  for (const video of videos) {
    const label = element("label");
    const input = document.createElement("input");
    input.type = "checkbox"; input.checked = montageOrder.includes(video.id);
    input.addEventListener("change", () => {
      if (input.checked && montageOrder.length >= 8) {
        input.checked = false; notify("Choose no more than eight clips.", true); return;
      }
      if (input.checked) montageOrder.push(video.id);
      else montageOrder = montageOrder.filter(id => id !== video.id);
      renderMontageOrder();
    });
    label.append(input, document.createTextNode(`${video.title} · ${video.name}`)); library.append(label);
  }
  renderMontageOrder();
}

function renderMontageOrder() {
  const list = $("montage-order"); list.replaceChildren();
  if (!montageOrder.length) list.append(element("p", "Select clips above to build an order.", "hint"));
  montageOrder.forEach((id, index) => {
    const row = element("div", undefined, "montage-row");
    const video = montageVideos.get(id);
    row.append(element("span", `${index + 1}. ${video.title} · ${video.name}`));
    for (const [label, delta] of [["Up", -1], ["Down", 1]]) {
      const button = element("button", label, "secondary"); button.type = "button";
      button.setAttribute("aria-label", `Move ${video.title} ${label.toLowerCase()}`);
      button.disabled = index + delta < 0 || index + delta >= montageOrder.length;
      button.addEventListener("click", () => {
        [montageOrder[index], montageOrder[index + delta]] = [montageOrder[index + delta], montageOrder[index]];
        renderMontageOrder();
      });
      row.append(button);
    }
    list.append(row);
  });
}

function montageConfig() {
  return {clips: [...montageOrder], duration: Number($("montage-duration").value),
    title: $("montage-title").value.trim(), music: $("montage-music").value.trim()};
}

const openJobDates = new Set();
const knownJobDates = new Set();
const reviewDialogs = new Map();
let jobDateDefaultSet = false;

function jobDate(job) {
  const parsed = new Date(job.created);
  return Number.isNaN(parsed.getTime()) ? "Unknown date" : parsed.toLocaleDateString("en-CA");
}

function renderJobs(jobs) {
  const list = $("jobs");
  const open = new Set([...list.querySelectorAll("details[data-id][open]")].map(node => node.dataset.id));
  const pendingReviews = new Set(jobs.filter(job => job.state === "awaiting_review").map(job => job.id));
  for (const [id, dialog] of reviewDialogs) {
    if (!pendingReviews.has(id)) {
      if (dialog.open) dialog.close();
      dialog.remove(); reviewDialogs.delete(id);
    }
  }
  list.replaceChildren();
  if (!jobs.length) list.append(element("p", "No jobs yet. Choose your preferences and generate.", "hint"));
  if (!jobDateDefaultSet && jobs.length) { openJobDates.add(jobDate(jobs[0])); jobDateDefaultSet = true; }
  const groups = new Map();
  for (const job of jobs) {
    const key = jobDate(job);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(job);
  }
  for (const [date, items] of groups) {
    const active = items.filter(job => ["queued", "running", "cancelling", "awaiting_review"].includes(job.state)).length;
    if (!knownJobDates.has(date)) { knownJobDates.add(date); if (active) openJobDates.add(date); }
    const section = document.createElement("details"); section.className = "date-group";
    section.open = openJobDates.has(date);
    section.addEventListener("toggle", () => { if (section.open) openJobDates.add(date); else openJobDates.delete(date); });
    section.append(element("summary", `${date} (${items.length}${active ? `, ${active} active` : ""})`));
    const body = element("div", undefined, "job-list"); body.style.paddingTop = "12px";
    section.append(body); list.append(section);
    renderJobCards(body, items, open);
  }
}

function renderJobCards(list, jobs, open) {
  for (const job of jobs) {
    const card = element("div", undefined, "job");
    const top = element("div", undefined, "job-top");
    top.append(element("strong", job.kind.replaceAll("-", " ")),
      element("span", job.state.replaceAll("_", " "), `state state-${job.state}`));
    const created = new Date(job.created);
    const displayTime = Number.isNaN(created.getTime()) ? job.created : created.toLocaleString();
    card.append(top, element("p", `${displayTime} · ${job.progress || job.detail || "Waiting for a worker."}`));
    if (["queued", "running", "awaiting_review"].includes(job.state)) {
      const cancel = element("button", job.state === "queued" ? "Cancel queued job" :
        job.state === "running" ? "Cancel running job" : "Cancel review", "secondary");
      cancel.type = "button";
      cancel.addEventListener("click", async () => {
        cancel.disabled = true;
        try { await api(`/api/jobs/${job.id}/cancel`, {}); notify("Cancellation requested. Completed clips remain in the library."); await refresh(); }
        catch (error) { notify(error.message, true); cancel.disabled = false; }
      });
      card.append(cancel);
    }
    if (job.state === "awaiting_review") {
      const review = element("button", "Review highlights before rendering", "secondary");
      review.type = "button";
      review.dataset.reviewButton = job.id;
      review.addEventListener("click", () => openHighlightReview(job.id));
      card.append(review);
    }
    if (job.state === "interrupted") {
      const resolve = element("button", "Resume queue after checking worker", "secondary");
      resolve.type = "button";
      resolve.addEventListener("click", async () => {
        if (!confirm("Have you checked that this worker process and its video-processing children have stopped? Inspect its output before retrying.")) return;
        try { await api(`/api/jobs/${job.id}/resolve`, {}); notify("Interrupted job resolved. The queue may resume."); await refresh(); }
        catch (error) { notify(error.message, true); }
      });
      card.append(resolve);
    }
    const details = element("details"); details.dataset.id = job.id; details.open = open.has(job.id);
    const live = ["queued", "running", "cancelling"].includes(job.state);
    details.append(element("summary", live ? "View live log" : "View log"));
    const state = logState(job.id);
    const log = element("pre", state.text || "Loading log...");
    log.className = "job-log";
    log.addEventListener("scroll", () => {
      state.follow = log.scrollHeight - log.scrollTop - log.clientHeight < 24;
      state.top = log.scrollTop;
    });
    const copy = element("button", "Copy log", "secondary"); copy.type = "button";
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(state.text || log.textContent); notify("Log copied."); }
      catch { const range = document.createRange(); range.selectNodeContents(log); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range); notify("Log selected. Press Ctrl+C to copy."); }
    });
    const bottom = element("button", "Jump to latest", "secondary"); bottom.type = "button";
    bottom.addEventListener("click", () => { state.follow = true; log.scrollTop = log.scrollHeight; });
    const tools = element("div", undefined, "actions"); tools.append(copy, bottom);
    details.append(tools, log);
    details.addEventListener("toggle", () => { if (details.open) pollLog(details); });
    card.append(details); list.append(card);
    if (details.open) { applyLog(log, state); pollLog(details); }
  }
}

function openHighlightReview(jobId) {
  const existing = reviewDialogs.get(jobId);
  if (existing) { if (!existing.open) existing.showModal(); return; }
  const dialog = element("dialog", undefined, "review-dialog");
  const heading = element("h2", "Review highlights");
  heading.id = `review-title-${jobId}`;
  dialog.setAttribute("aria-labelledby", heading.id);
  const close = element("button", "Close review", "secondary");
  close.type = "button"; close.addEventListener("click", () => dialog.close());
  const header = element("div", undefined, "review-header");
  header.append(heading, close);
  const status = element("div", undefined, "review-status");
  status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
  const content = element("div", "Loading review...", "review-content");
  dialog.append(header, status, content);
  document.body.append(dialog);
  reviewDialogs.set(jobId, dialog);
  dialog.addEventListener("close", () => {
    const video = dialog.querySelector("video");
    if (video) video.pause();
    const trigger = [...$("jobs").querySelectorAll("button[data-review-button]")]
      .find(button => button.dataset.reviewButton === jobId);
    if (trigger) trigger.focus({preventScroll: true});
  });
  dialog.showModal();
  const reviewNotice = message => { status.textContent = message; };
  (async () => {
    try {
      const review = await api(`/api/jobs/${jobId}/review`);
      content.replaceChildren();
      const layout = element("div", undefined, "review-layout");
      const previewPane = element("div", undefined, "review-preview");
      const candidates = element("div", undefined, "review-candidates");
      const jump = element("div", undefined, "review-jump");
      jump.setAttribute("role", "navigation");
      jump.setAttribute("aria-label", "Jump to candidate");
      candidates.append(element("h3", "Candidates"), jump);
      layout.append(previewPane, candidates); content.append(layout);
      previewPane.append(element("p", `Select up to ${review.max_clips} total clips and variants. Different candidates must not overlap. AI-rejected windows are unchecked and require your judgment.`, "hint"));
      const duration = review.source_duration;
      const canEdit = Number.isFinite(duration) && duration > 0;
      previewPane.append(element("p", canEdit
        ? `Adjust start and end times in seconds (15–180 seconds per clip; source length ${duration.toFixed(1)} seconds). Original evidence may not describe an edited interval.`
        : "This older review has no saved source duration, so its intervals cannot be edited. You can still approve the original selections.", "hint"));
      const video = document.createElement("video");
      video.controls = true; video.preload = "metadata";
      video.setAttribute("aria-label", "Source video preview");
      video.src = `/api/jobs/${jobId}/review-source`;
      video.addEventListener("error", () => reviewNotice("Source preview unavailable; use the timestamps to review the original file."));
      previewPane.prepend(video);
      let endTime = null;
      let nextPreview = null;
      const advancePreview = () => {
        const next = nextPreview; nextPreview = null; endTime = next.end; video.currentTime = next.start;
        video.play().catch(error => reviewNotice(`Preview unavailable: ${error.message}`));
      };
      video.addEventListener("timeupdate", () => {
        if (endTime !== null && video.currentTime >= endTime) {
          if (nextPreview) advancePreview();
          else { video.pause(); endTime = null; }
        }
      });
      video.addEventListener("ended", () => { if (nextPreview) advancePreview(); });
      const editors = new Map();
      const variants = [];
      const count = element("span", "", "hint");
      const updateCount = () => {
        const selected = candidates.querySelectorAll('input[name="review-clip"]:checked').length;
        count.textContent = `${selected + variants.length} of ${review.max_clips} clips selected, including alternates`;
      };
      let variantNumber = 0;
      for (const clip of review.clips) {
        const row = element("div", undefined, "job");
        const jumpTo = element("button", `Candidate ${clip.clip_id}`, "secondary");
        jumpTo.type = "button";
        jumpTo.addEventListener("click", () => { row.scrollIntoView({block: "start"}); input.focus({preventScroll: true}); });
        jump.append(jumpTo);
        const label = element("label", undefined, "inline-check");
        const input = document.createElement("input");
        input.type = "checkbox"; input.checked = !clip.manual_review; input.value = String(clip.clip_id);
        input.name = "review-clip";
        input.addEventListener("change", updateCount);
        label.append(input, document.createTextNode(`${clip.manual_review ? "AI-rejected: " : "AI-selected: "}${clip.title || "Highlight"} (${clip.start_sec}s–${clip.end_sec}s)`));
        row.append(label, element("p", clip.reason || "Review this candidate."));
        addSelectionEvidence(row, clip.evidence);
        const story = clip.story_proposal;
        if (story && typeof story === "object") {
          row.append(element("p", `Experimental story proposal: ${story.setup} → ${story.payoff}. ${story.rationale}`, "hint"));
          row.append(element("p", Number.isFinite(story.split_sec)
            ? `Suggested split at ${story.split_sec}s. Check the original footage; this is not a confirmed outcome.`
            : "No usable payoff split was suggested.", "hint"));
        }
        let start = null, end = null;
        if (canEdit) {
          const track = element("div", undefined, "review-timeline");
          const segment = element("span", undefined, "review-segment");
          track.setAttribute("role", "img");
          track.append(segment);
          const fields = element("div", undefined, "review-fields");
          for (const [name, value] of [["Start", clip.start_sec], ["End", clip.end_sec]]) {
            const field = element("label", `${name} (seconds)`);
            const number = document.createElement("input");
            number.type = "number"; number.min = "0"; number.max = String(duration); number.step = "any";
            number.value = String(value); number.setAttribute("aria-label", `${name} in seconds for ${clip.title || "highlight"} ${clip.clip_id}`);
            field.append(number); fields.append(field);
            if (name === "Start") start = number; else end = number;
          }
          const updateTrack = () => {
            const a = Number(start.value), b = Number(end.value);
            const valid = start.value.trim() && end.value.trim() && Number.isFinite(a) && Number.isFinite(b)
              && a >= 0 && b > a && b <= duration;
            segment.hidden = !valid;
            if (valid) {
              segment.style.left = `${a / duration * 100}%`;
              segment.style.width = `${(b - a) / duration * 100}%`;
              track.setAttribute("aria-label", `Selected interval ${a} to ${b} seconds of ${duration.toFixed(1)} seconds`);
            } else track.setAttribute("aria-label", "Invalid interval");
          };
          start.addEventListener("input", updateTrack); end.addEventListener("input", updateTrack);
          updateTrack(); row.append(track, fields);
          editors.set(clip.clip_id, {start, end});
        }
        const preview = element("button", "Preview this interval", "secondary"); preview.type = "button";
        preview.addEventListener("click", async () => {
          try {
            const a = start ? Number(start.value) : clip.start_sec;
            const b = end ? Number(end.value) : clip.end_sec;
            if ((start && (!start.value.trim() || !end.value.trim())) || !Number.isFinite(a) || !Number.isFinite(b)
                || a < 0 || b <= a || (canEdit && b > duration)) throw new Error("Enter a valid source interval.");
            nextPreview = null; endTime = b; video.currentTime = a; await video.play();
          }
          catch (error) { reviewNotice(`Preview unavailable: ${error.message}`); }
        });
        row.append(preview);
        if (canEdit) {
          const add = element("button", "Add alternate cut", "secondary");
          add.type = "button";
          add.disabled = review.max_clips < 2;
          add.addEventListener("click", () => {
            if (!input.checked) { reviewNotice("Select this highlight before adding an alternate cut."); return; }
            if (variants.length >= review.max_clips - 1) { reviewNotice("The saved clip limit includes alternate cuts."); return; }
            const number = ++variantNumber;
            const variantRow = element("div", undefined, "job");
            variantRow.append(element("p", `Alternate cut ${number}: choose a substantially overlapping interval. Verify any suggested split against the source; a fallback split is 75% of the interval.`, "hint"));
            const modeLabel = element("label", "Editing style");
            const mode = document.createElement("select");
            mode.setAttribute("aria-label", `Style for alternate cut ${number} of highlight ${clip.clip_id}`);
            for (const [value, text] of [["trim", "Alternate trim"], ["result-first", "Result first (marked split)"]]) {
              const option = element("option", text); option.value = value; mode.append(option);
            }
            modeLabel.append(mode);
            const fields = element("div", undefined, "review-fields");
            const inputs = [];
            for (const [name, value] of [["Start", start.value], ["End", end.value]]) {
              const label = element("label", `${name} (seconds)`);
              const field = document.createElement("input");
              field.type = "number"; field.min = "0"; field.max = String(duration); field.step = "any"; field.value = value;
              field.setAttribute("aria-label", `${name} for alternate cut ${number} of highlight ${clip.clip_id}`);
              label.append(field); fields.append(label); inputs.push(field);
            }
            const splitLabel = element("label", "Result begins at (source seconds)");
            const split = document.createElement("input");
            split.type = "number"; split.min = "0"; split.max = String(duration); split.step = "any";
            const suggested = story && Number.isFinite(story.split_sec) && story.split_sec >= Number(start.value) + 2 && story.split_sec <= Number(end.value) - 2;
            split.value = String(suggested ? story.split_sec : Number(start.value) + (Number(end.value) - Number(start.value)) * 0.75);
            split.setAttribute("aria-label", `Result begins for alternate cut ${number} of highlight ${clip.clip_id}`);
            splitLabel.append(split);
            if (suggested) mode.value = "result-first";
            splitLabel.hidden = mode.value !== "result-first";
            mode.addEventListener("change", () => { splitLabel.hidden = mode.value !== "result-first"; });
            const item = {clipId: clip.clip_id, start: inputs[0], end: inputs[1], selected: input, mode, split};
            variants.push(item);
            updateCount();
            const show = element("button", "Preview alternate cut", "secondary"); show.type = "button";
            show.addEventListener("click", async () => {
              try {
                const a = Number(item.start.value), b = Number(item.end.value);
                if (!item.start.value.trim() || !item.end.value.trim() || !Number.isFinite(a) || !Number.isFinite(b)
                    || a < 0 || b <= a || b > duration) throw new Error("Enter a valid source interval.");
                if (item.mode.value === "result-first") {
                  const s = Number(item.split.value);
                  if (!item.split.value.trim() || !Number.isFinite(s) || s < a + 2 || s > b - 2)
                    throw new Error("Choose a split at least two seconds from each boundary.");
                  nextPreview = {start: a, end: s}; endTime = b; video.currentTime = s;
                } else { nextPreview = null; endTime = b; video.currentTime = a; }
                await video.play();
              } catch (error) { reviewNotice(`Preview unavailable: ${error.message}`); }
            });
            const remove = element("button", "Remove alternate cut", "secondary"); remove.type = "button";
            remove.addEventListener("click", () => { variants.splice(variants.indexOf(item), 1); variantRow.remove(); updateCount(); });
            variantRow.append(modeLabel, fields, splitLabel, show, remove); row.append(variantRow);
          });
          row.append(add);
        }
        candidates.append(row);
      }
      const approve = element("button", "Render selected highlights", "primary"); approve.type = "button";
      const footer = element("div", undefined, "review-footer");
      footer.append(count, approve); content.append(footer); updateCount();
      approve.addEventListener("click", async () => {
        status.textContent = "";
        approve.disabled = true;
        try {
          const selected = [...candidates.querySelectorAll('input[name="review-clip"]:checked')].map(input => Number(input.value));
          const payload = {selected};
          if (canEdit) {
            payload.edits = selected.map(id => {
              const {start, end} = editors.get(id);
              if (!start.value.trim() || !end.value.trim() || !start.validity.valid || !end.validity.valid) {
                throw new Error("Enter valid start and end times for every selected highlight.");
              }
              return {clip_id: id, start_sec: Number(start.value), end_sec: Number(end.value)};
            });
            payload.variants = variants.map(item => {
              if (!item.selected.checked) throw new Error("Select the highlight or remove its alternate cuts.");
              if (!item.start.value.trim() || !item.end.value.trim() || !item.start.validity.valid || !item.end.validity.valid)
                throw new Error("Enter valid start and end times for every alternate cut.");
              const variant = {clip_id: item.clipId, start_sec: Number(item.start.value), end_sec: Number(item.end.value)};
              if (item.mode.value === "result-first") {
                if (!item.split.value.trim() || !item.split.validity.valid) throw new Error("Enter a valid result-first split.");
                variant.mode = "result-first"; variant.split_sec = Number(item.split.value);
              }
              return variant;
            });
          }
          await api(`/api/jobs/${jobId}/review`, payload);
          dialog.close(); notify("Approved highlights are queued for rendering."); await refresh();
        } catch (error) { reviewNotice(error.message); approve.disabled = false; }
      });
    } catch (error) {
      content.textContent = `Review unavailable: ${error.message}`;
      reviewDialogs.delete(jobId);
      if (dialog.open) dialog.addEventListener("close", () => dialog.remove(), {once: true});
      else dialog.remove();
    }
  })();
}

const logStates = new Map();
function logState(id) {
  if (!logStates.has(id)) logStates.set(id, {text: "", follow: true});
  return logStates.get(id);
}

function applyLog(log, state) {
  log.textContent = state.text || "No output yet.";
  if (state.follow) log.scrollTop = log.scrollHeight;
  else if (state.top !== undefined) log.scrollTop = state.top;
}

async function pollLog(details) {
  const id = details.dataset.id, log = details.querySelector("pre.job-log"), state = logState(id);
  if (!log || !details.isConnected) return;
  try {
    const text = (await api(`/api/jobs/${id}/log`)).log || "";
    if (text !== state.text || !log.textContent) {
      const top = log.scrollTop;
      state.text = text; log.textContent = text || "No output yet.";
      if (state.follow) log.scrollTop = log.scrollHeight; else log.scrollTop = top;
    }
  } catch (error) { if (!state.text) log.textContent = error.message; }
}

setInterval(() => {
  for (const details of document.querySelectorAll("#jobs details[data-id][open]")) pollLog(details);
}, 2000);

function addSourceDetails(container, manifest) {
  if (!manifest.narration && !manifest.sources) return;
  const details = element("details");
  details.append(element("summary", "Review script and sources"));
  if (manifest.narration) details.append(element("p", manifest.narration));
  for (const source of manifest.sources || []) {
    const line = element("p");
    line.append(document.createTextNode(`${source.title || "Source"} ${source.published || ""} `));
    try {
      const url = new URL(source.url);
      if (url.protocol === "https:" || url.protocol === "http:") {
        const link = element("a", "Open source"); link.href = url.href; link.target = "_blank"; link.rel = "noopener noreferrer";
        line.append(link);
      }
    } catch { line.append(document.createTextNode("(invalid source URL)")); }
    if (source.excerpt) line.append(document.createTextNode(` — ${source.excerpt}`));
    details.append(line);
  }
  container.append(details);
}

function addSelectionEvidence(container, evidence) {
  if (!evidence || typeof evidence !== "object") return;
  const details = element("details");
  details.append(element("summary", "Review selection evidence"));
  if (evidence.creator_adjusted === true) {
    details.append(element("p", "These cues describe the original suggestion, not the creator-adjusted interval.", "hint"));
  }
  const proposalLabels = {"transcript-event": "Transcript event cue", audio: "Audio peak", dialogue: "Dialogue", timeline: "Timeline", semantic: "AI transcript discovery", motion: "Sampled motion change", "visual-scan": "Full-video visual scan"};
  if (proposalLabels[evidence.proposal_type]) {
    details.append(element("p", `Candidate type: ${proposalLabels[evidence.proposal_type]}`));
  }
  if (typeof evidence.visual_observation === "string" && evidence.visual_observation) {
    details.append(element("p", `Sampled-frame observation (may be wrong): ${evidence.visual_observation}`));
  }
  const sequence = evidence.sequence_observation;
  if (sequence && typeof sequence === "object") {
    details.append(element("p", `Possible format: ${sequence.possible_format || "uncertain"} (unverified)`));
    for (const [label, key] of [["Beginning", "beginning"], ["Middle", "middle"], ["End", "end"], ["Evidence", "evidence"]]) {
      if (typeof sequence[key] === "string" && sequence[key]) details.append(element("p", `${label}: ${sequence[key]}`));
    }
    details.append(element("p", "Based on nine sampled stills, not continuous video; review the source.", "hint"));
  }
  const scan = evidence.event_scan_observation;
  if (scan && scan.observation && typeof scan.observation === "object") {
    details.append(element("p", `Full-video scan, ${scan.start_sec}–${scan.end_sec}s: possible ${scan.observation.possible_format || "uncertain"} (unverified).`));
    if (typeof scan.observation.evidence === "string") details.append(element("p", `Model evidence: ${scan.observation.evidence}`));
    details.append(element("p", "Approximately one sampled frame per second; brief or intervening events may be missed.", "hint"));
  }
  if (typeof evidence.semantic_reason === "string" && evidence.semantic_reason) {
    details.append(element("p", `AI transcript rationale (review against source): ${evidence.semantic_reason}`));
  }
  if (Number.isFinite(evidence.start_sec) && Number.isFinite(evidence.end_sec)) {
    details.append(element("p", `Source window: ${evidence.start_sec.toFixed(1)}–${evidence.end_sec.toFixed(1)} seconds`));
  }
  if (typeof evidence.event === "string" && evidence.event) {
    const time = Number.isFinite(evidence.event_sec) ? ` at ${evidence.event_sec.toFixed(1)}s` : "";
    details.append(element("p", `Detected cue: ${evidence.event}${time}`));
  }
  if (Number.isFinite(evidence.intensity_z)) {
    details.append(element("p", `Audio intensity signal: ${evidence.intensity_z.toFixed(2)}`));
  }
  if (Number.isFinite(evidence.motion_strength)) {
    details.append(element("p", `Motion-change signal: ${evidence.motion_strength.toFixed(3)} (not proof of action)`));
  }
  if (typeof evidence.transcript === "string" && evidence.transcript) {
    details.append(element("p", `Transcript: ${evidence.transcript}`));
  }
  details.append(element("p", "These are estimated audio and transcript cues, not visual confirmation.", "hint"));
  container.append(details);
}

const openDates = new Set();
let dateDefaultSet = false;

function renderVideos(videos) {
  const list = $("videos"); list.replaceChildren();
  if (!videos.length) list.append(element("p", "No videos in the library yet.", "hint"));
  if (!dateDefaultSet && videos.length) { openDates.add(videos[0].date); dateDefaultSet = true; }
  const groups = new Map();
  for (const item of videos) {
    if (!groups.has(item.date)) groups.set(item.date, []);
    groups.get(item.date).push(item);
  }
  for (const [date, items] of groups) {
    const section = document.createElement("details"); section.className = "date-group";
    section.open = openDates.has(date);
    section.addEventListener("toggle", () => { if (section.open) openDates.add(date); else openDates.delete(date); });
    section.append(element("summary", `${date} (${items.length})`));
    const grid = element("div", undefined, "date-grid");
    section.append(grid); list.append(section);
    renderVideoCards(grid, items);
  }
}

function renderVideoCards(list, videos) {
  for (const item of videos) {
    const card = element("article", undefined, "video-card");
    const player = element("video"); player.controls = true; player.preload = "none";
    player.src = `/api/videos/${item.id}/file`;
    const body = element("div", undefined, "video-body");
    body.append(element("h3", item.title), element("p", `${item.kind} · ${item.name}`));
    if (item.metadata_error) body.append(element("p", item.metadata_error, "error"));
    if (item.upload) body.append(element("p", `Upload ${item.upload.state}: ${item.upload.detail}`));
    addSourceDetails(body, item.manifest);
    addSelectionEvidence(body, item.selection_evidence);
    const actions = element("div", undefined, "actions");
    for (const rating of ["keep", "reject"]) {
      const button = element("button", rating === "keep" ? "Keep" : "Reject", item.rating === rating ? "selected" : "secondary");
      button.type = "button";
      button.addEventListener("click", async () => {
        try { await api("/api/feedback", {video: item.id, rating}); notify(`Saved ${rating} feedback locally.`); await refresh(); }
        catch (error) { notify(error.message, true); }
      });
      actions.append(button);
    }
    const upload = element("button", "Upload", "primary");
    upload.type = "button";
    upload.disabled = !!item.upload && ["uploading", "uploaded", "unknown"].includes(item.upload.state);
    upload.addEventListener("click", () => {
      $("upload-video").value = item.id; $("upload-title").value = item.title.slice(0, 100);
      $("upload-description").value = "#shorts"; $("upload-privacy").value = "private"; $("upload-kids").checked = false;
      $("upload-dialog").showModal();
    });
    actions.append(upload); body.append(actions); card.append(player, body); list.append(card);
    if (item.upload && item.upload.state === "unknown") {
      const resolve = element("button", "Resolve uncertain upload", "secondary");
      resolve.type = "button";
      resolve.addEventListener("click", async () => {
        if (!confirm("Have you checked YouTube Studio and confirmed this video was NOT uploaded? This unlocks another upload attempt.")) return;
        try { await api("/api/upload/resolve", {video: item.id}); notify("Upload unlocked after your confirmation."); await refresh(); }
        catch (error) { notify(error.message, true); }
      });
      actions.append(resolve);
    }
  }
}

async function refreshTasteStatus() {
  try {
    const status = await api("/api/taste-model");
    $("taste-status").textContent = !status.trained ? `(${status.reason})`
      : status.usable ? `(active: ${status.ratings} ratings, CV AUC ${status.cv_auc})`
      : `(not active yet: ${status.reason})`;
  } catch { $("taste-status").textContent = "(status unavailable)"; }
}

async function refreshAnalyticsStatus() {
  const request = ++analyticsStatusRequest;
  try {
    const status = await api("/api/analytics-model");
    if (request !== analyticsStatusRequest) return;
    $("analytics-status").textContent = status.usable
      ? `(validated: ${status.clips} clips, source-held-out balanced accuracy ${status.source_held_out_balanced_accuracy})`
      : `(not active: ${status.reason})`;
    const insights = $("structure-insights");
    insights.replaceChildren();
    if (Array.isArray(status.structure_summary) && status.structure_summary.length) {
      insights.append(element("p", "First-week average-view-percentage by selected story guidance (not verified edits). Observational only; not causal or predictive."));
      for (const group of status.structure_summary) {
        const metric = group.median_retention == null
          ? "needs 5 clips from 3 source filenames" : `median ${group.median_retention}%`;
        insights.append(element("p", `${group.structure}: ${metric} · ${group.clips} clips · ${group.sources} source filenames`));
      }
    }
  } catch {
    if (request !== analyticsStatusRequest) return;
    $("analytics-status").textContent = "(status unavailable)";
  }
  try {
    const status = await api("/api/analytics-learning");
    if (request !== analyticsStatusRequest) return;
    analyticsState = status.state;
    const active = ["starting", "collecting", "waiting", "failed"].includes(status.state);
    $("analytics-toggle").textContent = active ? "Disable analytics learning" : "Enable analytics learning";
    $("analytics-toggle").disabled = analyticsBusy;
    const labels = {
      stopped: "Off", starting: "Starting...", collecting: "Collecting analytics...",
      waiting: "On — next collection in 24 hours", failed: "Stopped after an error"
    };
    $("analytics-learning-status").textContent = status.error
      ? `${status.error} Disable and enable to retry.` : labels[status.state] || "Status unavailable";
    $("analytics-learning-status").className = status.error ? "hint error" : "hint";
    $("analytics-log").textContent = status.log || "No collection log yet.";
  } catch (error) {
    if (request !== analyticsStatusRequest) return;
    $("analytics-toggle").disabled = true;
    $("analytics-learning-status").textContent = `Status unavailable: ${error.message}`;
  }
}

async function refresh() {
  try {
    const [jobs, videos] = await Promise.all([api("/api/jobs"), api("/api/videos")]);
    $("active-count").textContent = jobs.filter(job => ["queued", "running", "cancelling"].includes(job.state)).length;
    $("review-count").textContent = jobs.filter(job => job.state === "awaiting_review").length;
    $("video-count").textContent = videos.length;
    refreshTasteStatus();
    refreshAnalyticsStatus();
    const jobSignature = JSON.stringify(jobs);
    if (jobSignature !== lastJobSignature) { lastJobSignature = jobSignature; renderJobs(jobs); }
    const signature = JSON.stringify(videos);
    if (signature !== videoSignature) {
      videoSignature = signature;
      renderBroll(videos); renderMontage(videos); renderVideos(videos);
    }
  } catch (error) {
    for (const id of ["active-count", "review-count", "video-count"]) $(id).textContent = "—";
    notify(error.message, true);
  }
}

async function save() {
  const settings = readSettings();
  await api("/api/settings", settings);
  savedBroll = settings.b_roll;
}

$("settings-form").addEventListener("submit", async event => {
  event.preventDefault();
  try { await save(); notify("Preferences saved for future jobs."); }
  catch (error) { notify(error.message, true); }
});
$("discover-games").addEventListener("click", async () => {
  const button = $("discover-games"), area = $("game-recommendations");
  button.disabled = true;
  area.replaceChildren(element("p", "Scanning Xbox and recent news...", "hint"));
  try {
    const result = await api("/api/game-recommendations", {});
    area.replaceChildren(element("p", result.method, "hint"));
    area.append(element("p", `US chart checked ${new Date(result.generated_at).toLocaleString()}. Channel retention is shown only for at least 5 eligible clips from 3 sources; it does not affect ranking.`, "hint"));
    for (const warning of result.warnings) area.append(element("p", warning, "error"));
    for (const game of result.games) {
      const card = element("article", undefined, "panel");
      card.append(element("h3", `${game.title} · research score ${game.score}`));
      const chart = element("a", `Xbox chart position #${game.rank}`);
      chart.href = game.url; chart.target = "_blank"; chart.rel = "noopener noreferrer";
      card.append(chart);
      card.append(element("p", game.channel
        ? `Your channel: ${game.channel.clips} eligible clips, ${game.channel.sources} sources; median first-week view percentage ${game.channel.median_retention}%. Descriptive, not causal.`
        : "Your channel: not enough matching game-specific analytics yet.", "hint"));
      if (!game.news_available) card.append(element("p", "Recent news unavailable.", "hint"));
      else if (!game.news.length) card.append(element("p", "No matching recent news found.", "hint"));
      else for (const item of game.news) {
        const row = element("p"), link = element("a", item.title);
        link.href = item.url; link.target = "_blank"; link.rel = "noopener noreferrer";
        row.append(link, document.createTextNode(` · ${item.publisher} · ${item.published.slice(0, 10)}`));
        card.append(row);
      }
      const choose = element("button", "Use game in Create", "secondary"); choose.type = "button";
      choose.addEventListener("click", () => { $("game").value = game.title; location.hash = "create"; $("game").focus(); });
      card.append(choose); area.append(card);
    }
  } catch (error) { area.replaceChildren(element("p", `Scan failed: ${error.message}`, "error")); }
  finally { button.disabled = false; }
});
$("settings-form").addEventListener("invalid", event => {
  for (let parent = event.target.parentElement; parent; parent = parent.parentElement) {
    if (parent.tagName === "DETAILS") parent.open = true;
  }
}, true);
$("quiet-setup").addEventListener("click", () => {
  $("clip_duration").value = "25";
  $("motion_discovery").checked = true;
  $("review_highlights").checked = true;
  notify("Quiet gameplay setup applied. Save preferences or generate to use it.");
});
$("analytics-toggle").addEventListener("click", async () => {
  const active = ["starting", "collecting", "waiting", "failed"].includes(analyticsState);
  analyticsBusy = true;
  $("analytics-toggle").disabled = true;
  try {
    await api("/api/analytics-learning", {action: active ? "stop" : "start"});
    $("use_analytics_model").checked = !active;
    notify(active ? "Analytics learning disabled." : "Analytics learning enabled for future highlights.");
  } catch (error) { notify(error.message, true); }
  finally { analyticsBusy = false; await refreshAnalyticsStatus(); }
});
$("generate").addEventListener("click", async () => {
  if (!$("settings-form").reportValidity()) return;
  $("generate").disabled = true;
  try { await save(); const result = await api("/api/jobs", {}); notify(`Queued ${result.ids.length} job(s).`); await refresh(); }
  catch (error) { notify(error.message, true); }
  finally { $("generate").disabled = false; }
});
$("montage-suggest").addEventListener("click", async () => {
  const button = $("montage-suggest"); button.disabled = true;
  const original = [...montageOrder];
  try {
    notify("Requesting an ordering suggestion from the saved AI provider...");
    const result = await api("/api/montage/suggest", montageConfig());
    if (JSON.stringify(original) !== JSON.stringify(montageOrder)) {
      notify("Clip selection changed while AI was working; the suggestion was not applied.", true);
    } else {
      montageOrder = result.clips; renderMontageOrder();
      notify("Suggested order applied. Review or adjust it before queuing.");
    }
  } catch (error) { notify(error.message, true); }
  finally { button.disabled = false; }
});
$("montage-create").addEventListener("click", async () => {
  const button = $("montage-create"); button.disabled = true;
  try {
    await api("/api/montage", montageConfig());
    notify("Cinematic montage queued. Monitor its progress below."); await refresh();
  } catch (error) { notify(error.message, true); }
  finally { button.disabled = false; }
});
$("cancel-upload").addEventListener("click", () => $("upload-dialog").close());
$("upload-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    await api("/api/upload", {video: $("upload-video").value, title: $("upload-title").value,
      description: $("upload-description").value, privacy: $("upload-privacy").value, made_for_kids: $("upload-kids").checked});
    $("upload-dialog").close(); notify("Upload started. Monitor its status in the library."); await refresh();
  } catch (error) { notify(error.message, true); }
});

(async () => {
  try { populateSettings(await api("/api/settings")); await refresh(); setInterval(refresh, 4000); }
  catch (error) { notify(error.message, true); }
})();
