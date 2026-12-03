(() => {
  const CLIENT_BUILD_ID = "timeline-telemetry-13";
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const state = {
    timezone: "Asia/Kolkata", scenario: null, runs: [], activeRunId: "", frames: [], overviewFrames: [], frameTotal: 0, frameOffset: 0, alerts: [],
    scopeVersion: 0,
    status: null, siteMap: null, runSummary: null, page: "overview", running: false, videoRunning: false, videoSubmitting: false, selectedVideo: null,
    replayLaunchError: null, agentStatus: null,
    videoSequences: [], telemetryProfiles: [], selectedFrameId: null, timer: null, lastError: null, frameStep: 30, confidenceThreshold: 0.35, captionEnabled: false,
    evalRunId: undefined, evalUpdatedAt: 0,
    conversationId: localStorage.getItem("drone-analyst-conversation") || crypto.randomUUID(),
  };
  localStorage.setItem("drone-analyst-conversation", state.conversationId);
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
  const number = (value) => Number.isFinite(Number(value)) ? new Intl.NumberFormat("en-IN").format(Number(value)) : "—";
  const percent = (value) => Number.isFinite(Number(value)) ? `${(Number(value) * 100).toFixed(1)}%` : "—";
  const humanTime = (value, options = {}) => {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return esc(value);
    return new Intl.DateTimeFormat("en-IN", {
      timeZone: state.timezone || "UTC", hourCycle: "h23", year: "numeric", month: "short", day: "2-digit",
      hour: "2-digit", minute: "2-digit", ...options,
    }).format(date);
  };
  const setText = (selector, value) => { const node = $(selector); if (node) node.textContent = value ?? "—"; };
  const fmtMs = (value) => value == null ? "not recorded" : `${Number(value).toFixed(0)} ms`;
  const sampledCount = (count, step = state.frameStep) => count ? Math.ceil(Math.max(0, count - 1) / step) + 1 : 0;
  function selectedFrameStep() {
    const input = $("#frame-step");
    const requested = Number.parseInt(input?.value || "30", 10);
    state.frameStep = Number.isFinite(requested) ? Math.max(1, Math.min(300, requested)) : 30;
    if (input && String(state.frameStep) !== input.value) input.value = String(state.frameStep);
    return state.frameStep;
  }
  function selectedThreshold() {
    const input = $("#confidence-threshold");
    const requested = Number.parseFloat(input?.value || "0.35");
    state.confidenceThreshold = Number.isFinite(requested) ? Math.max(0.1, Math.min(0.9, requested)) : 0.35;
    if (input) input.value = state.confidenceThreshold.toFixed(2);
    setText("#confidence-value", state.confidenceThreshold.toFixed(2));
    return state.confidenceThreshold;
  }
  const activeRun = () => state.runs.find((run) => run.run_id === state.activeRunId) || null;
  const runQuery = () => state.activeRunId ? `run_id=${encodeURIComponent(state.activeRunId)}` : "";
  const scopedPath = (path) => state.activeRunId ? `${path}${path.includes("?") ? "&" : "?"}${runQuery()}` : path;
  function adoptRunSettings(run = activeRun()) {
    if (run?.mode !== "image_inference") return;
    const frameStep = Number(run.metadata?.frame_step);
    if (Number.isFinite(frameStep) && frameStep > 0) {
      state.frameStep = Math.max(1, Math.min(300, frameStep));
      $("#frame-step").value = String(state.frameStep);
    }
    const threshold = Number(run.metadata?.confidence_threshold);
    if (Number.isFinite(threshold) && threshold > 0) {
      state.confidenceThreshold = Math.max(0.1, Math.min(0.9, threshold));
      $("#confidence-threshold").value = state.confidenceThreshold.toFixed(2);
      setText("#confidence-value", state.confidenceThreshold.toFixed(2));
    }
    state.captionEnabled = run.metadata?.caption_enabled === true;
    $("#caption-enabled").checked = state.captionEnabled;
    const profileId = run.metadata?.telemetry_profile?.id || "";
    if ([...$("#telemetry-profile-select").options].some((option) => option.value === profileId)) {
      $("#telemetry-profile-select").value = profileId;
    }
  }

  function toast(message) {
    const node = $("#toast");
    node.textContent = message;
    node.classList.add("show");
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => node.classList.remove("show"), 3600);
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    });
    if (!response.ok) {
      let detail = `${response.status} ${response.statusText}`;
      let runId = null;
      try {
        const payload = await response.json();
        const responseDetail = payload.detail;
        if (responseDetail && typeof responseDetail === "object") {
          detail = responseDetail.message || detail;
          runId = responseDetail.run_id || null;
        } else detail = responseDetail || detail;
      } catch { /* use HTTP response */ }
      const error = new Error(String(detail));
      error.runId = runId;
      throw error;
    }
    return response.json();
  }

  function setConnection(online, label) {
    const node = $("#connection-state");
    node.classList.toggle("offline", !online);
    node.lastElementChild.textContent = label;
  }

  function clearScopedOutputs() {
    const results = $("#search-results");
    if (results) results.innerHTML = '<span class="search-hint">Search the currently selected run; results from a previous scope were cleared.</span>';
    const searchInput = $("#search-input");
    if (searchInput) searchInput.value = "";
    const analystInput = $("#agent-question");
    if (analystInput) analystInput.value = "";
    const answer = $("#agent-response");
    if (answer) {
      answer.replaceChildren();
      answer.classList.remove("show");
    }
    state.evalRunId = undefined;
    state.evalUpdatedAt = 0;
  }

  function setScopeFeedback(kind, message) {
    const node = $("#scope-feedback");
    if (!node) return;
    node.dataset.kind = kind;
    node.textContent = message;
  }

  function setActiveRun(runId, { refreshNow = true } = {}) {
    state.activeRunId = runId || "";
    const scopeVersion = ++state.scopeVersion;
    const run = activeRun();
    state.selectedFrameId = null;
    state.frameOffset = 0;
    adoptRunSettings();
    clearScopedOutputs();
    updateRunUrl();
    renderAgentSuggestions();
    setScopeFeedback("loading", `Loading ${run ? `${run.source_name} · ${run.run_id.slice(0, 10)}` : (state.activeRunId ? "selected run" : "all saved runs")}…`);
    if (refreshNow) refresh().catch((error) => {
      if (scopeVersion !== state.scopeVersion) return;
      setScopeFeedback("error", `Could not load this run scope: ${error.message}`);
      toast(error.message);
    });
  }

  function switchPage(page, updateLocation = true) {
    const allowed = new Set(["overview", "replay", "map", "frames", "alerts", "evaluation", "analyst", "runs"]);
    state.page = allowed.has(page) ? page : "overview";
    $$("[data-page]").forEach((node) => {
      const active = node.dataset.page === state.page;
      node.hidden = !active;
      node.classList.toggle("active", active);
    });
    $$(".nav-item").forEach((node) => node.classList.toggle("active", node.dataset.view === state.page));
    setText("#page-breadcrumb", state.page.replaceAll("-", " ").toUpperCase());
    if (updateLocation) { const url = new URL(location.href); url.hash = state.page; history.replaceState(null, "", url); }
    if (state.page === "evaluation") refreshEvaluation().catch((error) => toast(error.message));
    if (state.page === "runs") refreshAudit().catch((error) => toast(error.message));
    if (state.page === "map") refreshSiteMap().catch((error) => toast(error.message));
    if (state.page === "frames") renderFrameIndex();
  }

  function updateRunUrl() {
    const url = new URL(location.href);
    if (state.activeRunId) url.searchParams.set("run", state.activeRunId);
    else url.searchParams.delete("run");
    history.replaceState(null, "", `${url.pathname}${url.search}#${state.page}`);
  }

  function renderRunPicker() {
    const select = $("#run-select");
    const options = ['<option value="">All saved runs · cumulative</option>'];
    for (const run of state.runs) {
      const legacy = run.metadata?.legacy_group;
      const runTag = run.run_id ? run.run_id.slice(0, 10) : "unknown-id";
      const label = `${runTag} · ${run.source_name} · ${run.mode} · ${number(run.frame_count)} frames · ${run.status}${legacy ? " · legacy boundaries unknown" : ""}`;
      options.push(`<option value="${esc(run.run_id)}">${esc(label)}</option>`);
    }
    select.innerHTML = options.join("");
    select.value = state.activeRunId;
    setText("#nav-alert-count", number(state.status?.counts?.alerts ?? 0));
  }

  function renderAgentSuggestions() {
    const imageRun = activeRun()?.mode === "image_inference";
    const choices = imageRun
      ? [["Show all truck detections", "Truck detections"], ["Show all person detections", "Person detections"], ["What alerts were recorded?", "Saved alerts"]]
      : [["Show all truck detections", "Truck detections"], ["What events were recorded?", "Recorded events"], ["How many truck entries?", "Truck entries"]];
    $$("[data-question]").forEach((button, index) => {
      const choice = choices[index];
      if (!choice) return;
      button.dataset.question = choice[0];
      button.innerHTML = `${esc(choice[1])} <span>↗</span>`;
    });
  }

  function renderAgentStatus() {
    const info = state.agentStatus;
    setText("#agent-engine-status", info
      ? `${info.langchain_available ? "LangChain StructuredTools" : "Direct database tools"} · deterministic query planner · no LLM`
      : "Evidence query engine status unavailable · answers are limited to stored rows");
  }

  function renderSelectedSource() {
    const run = activeRun();
    const latest = state.status?.latest_frame;
    const isImage = run?.mode === "image_inference" || latest?.source_mode === "image_inference";
    setText("#site-name", run?.source_name || "All saved runs");
    setText("#site-timezone", isImage ? "Dataset replay · no site clock" : state.scenario?.timezone || "Scenario clock unavailable");
    setText("#drone-name", isImage ? "Dataset imagery" : run?.mode === "text" ? "Configured text scenario" : "Evidence workspace");
    const profile = run?.metadata?.telemetry_profile;
    setText("#drone-detail", isImage
      ? profile ? `Simulated telemetry · ${profile.label} · sample aligned` : "No telemetry attached · dataset imagery only"
      : run?.metadata?.legacy_group ? "Legacy group · run boundaries unknown" : "Local analysis · not a live drone feed");
  }

  function renderMetricCards(counts = {}) {
    setText("#metric-frames", number(counts.frames ?? 0));
    setText("#metric-objects", number(counts.objects ?? 0));
    setText("#metric-events", number(counts.events ?? 0));
    setText("#metric-alerts", number(counts.alerts ?? 0));
    setText("#alert-count-pill", number(counts.alerts ?? 0));
    setText("#alert-page-total", number(counts.alerts ?? 0));
  }

  function renderAlerts(alerts = []) {
    const preview = $("#alert-list");
    const full = $("#all-alerts");
    const empty = '<div class="empty-state"><span>✿</span><b>No saved alert rows in this scope</b><small>Alerts appear only after a configured deterministic rule fires.</small></div>';
    const markup = alerts.length ? alerts.map((alert) => `
      <article class="alert-row ${esc(alert.severity)}">
        <div class="alert-meta"><span>${esc(alert.severity)}</span><time>${humanTime(alert.ts, { second: "2-digit" })}</time></div>
        <p>${esc(alert.sentence)}</p>
        <small>${esc(String(alert.rule || "rule").replaceAll("_", " "))} · ${alert.telemetry_source ? "simulated telemetry input · " : ""}${alert.frame_id == null ? "no frame link" : `<button class="inline-link" data-frame-jump="${esc(alert.frame_id)}" type="button">frame ${esc(alert.frame_id)}</button>`}</small>
      </article>`).join("") : empty;
    preview.innerHTML = alerts.length ? alerts.slice(0, 4).map((alert) => `
      <article class="alert-row ${esc(alert.severity)}"><div class="alert-meta"><span>${esc(alert.severity)}</span><time>${humanTime(alert.ts, { hour: "2-digit", minute: "2-digit" })}</time></div><p>${esc(alert.sentence)}</p><small>${esc(String(alert.rule || "rule").replaceAll("_", " "))} · ${alert.telemetry_source ? "simulated telemetry input · " : ""}${alert.frame_id == null ? "no frame link" : `<button class="inline-link" data-frame-jump="${esc(alert.frame_id)}" type="button">frame ${esc(alert.frame_id)}</button>`}</small></article>`).join("") : empty;
    full.innerHTML = markup;
  }

  function sourceLabel(frame) {
    if (frame.source_mode === "image_inference") return `${frame.source_ref?.split("/").at(-2) || "dataset sequence"} · source ${String(frame.source_frame ?? "—").padStart(7, "0")}`;
    return `${frame.source_mode || "text"} · ${frame.description_source || "source not recorded"}`;
  }

  function telemetrySummary(frame) {
    const run = state.runs.find((item) => item.run_id === frame.run_id) || activeRun();
    const profile = run?.metadata?.telemetry_profile;
    const hasValues = frame.battery != null || frame.altitude != null;
    if (!hasValues) return frame.source_mode === "image_inference" ? "No telemetry attached" : "No numeric telemetry stored";
    const values = [
      frame.battery == null ? null : `battery ${number(frame.battery)}%`,
      frame.altitude == null ? null : `altitude ${number(frame.altitude)} m`,
    ].filter(Boolean).join(" · ");
    if (frame.telemetry_source) {
      return `SIMULATED · ${profile?.label || frame.telemetry_source} · sample ${number(frame.telemetry_sample_index)} · ${values}`;
    }
    return `${frame.source_mode === "text" ? "SIMULATED SCENARIO" : "RECORDED"} · ${values}`;
  }

  function renderFrameList(frames, targetSelector, limit = 8) {
    const node = $(targetSelector);
    if (!frames.length) {
      node.innerHTML = '<div class="empty-state compact"><span>▤</span><b>No frame rows in this run</b><small>Run an image sequence or the configured text scenario to create evidence.</small></div>';
      return;
    }
    node.innerHTML = frames.slice(0, limit).map((frame) => `
      <button class="frame-row" data-frame-id="${esc(frame.frame_id)}" type="button">
        <span class="frame-index">${String(frame.sample_index || frame.frame_id).padStart(2, "0")}</span>
        <span><b>${esc(frame.description || "Frame record")}</b><small>${humanTime(frame.ts)} · ${esc(sourceLabel(frame))}</small></span>
        <span class="frame-zone">${esc(frame.zone || "NO ZONE")}</span>
      </button>`).join("");
  }

  function renderReplayTimeline() {
    const run = activeRun();
    const frames = state.overviewFrames || [];
    setText("#replay-timeline-heading", run ? `${run.source_name} · frame timeline` : "Latest records · all saved runs");
    const profile = run?.metadata?.telemetry_profile;
    const clockNote = run?.mode === "image_inference"
      ? "Frame timestamps are generated from replay start and configured interval; source capture times are unavailable."
      : run?.mode === "text"
        ? "Timestamps come from the authored scenario fixture."
        : "All-run rows are sorted by their stored timestamp and retain their source run; image replay timestamps are generated, not capture times.";
    setText("#replay-timeline-note", frames.length
      ? `${frames.length} most recently indexed row(s) in the current scope. ${clockNote} Each row preserves source-frame provenance; ${profile ? `${profile.label} is simulated and aligned by normalized sample position, not capture time.` : "rows without attached telemetry remain image-only or scenario-only."}`
      : "No stored frame rows are available in this scope. Choose a sequence, run analysis, or select a saved run to inspect its timeline.");
    const target = $("#replay-timeline-list");
    if (!frames.length) {
      target.innerHTML = '<div class="empty-state compact"><span>◷</span><b>No saved frame records in this scope</b><small>Choose a sequence and analyze sampled frames to create a trace.</small></div>';
      return;
    }
    target.innerHTML = frames.slice().sort((a, b) => {
      if (!run) return new Date(a.ts).getTime() - new Date(b.ts).getTime();
      return Number(a.sample_index ?? a.frame_id) - Number(b.sample_index ?? b.frame_id);
    }).map((frame) => {
      const labels = [...new Set((frame.objects || []).map((item) => item.label))];
      const alert = state.alerts.find((item) => Number(item.frame_id) === Number(frame.frame_id));
      const runStamp = !run && frame.run_id ? ` · run ${frame.run_id.slice(0, 8)}` : "";
      return `<button class="replay-timeline-row" data-frame-id="${esc(frame.frame_id)}" type="button"><span class="timeline-sample">S${esc(frame.sample_index ?? "—")}</span><span class="timeline-frame"><b>${esc(frame.description || "Frame record")}</b><small>${humanTime(frame.ts, { second: "2-digit" })} · ${esc(sourceLabel(frame))}${esc(runStamp)}</small><small>${number((frame.objects || []).length)} stored candidate/entity row(s)${labels.length ? ` · ${esc(labels.join(", "))}` : ""}${alert ? ` · ALERT: ${esc(alert.rule)}` : ""}</small></span><span class="timeline-telemetry">${esc(telemetrySummary(frame))}</span></button>`;
    }).join("");
  }

  function renderOverviewLatest(frame) {
    const target = $("#overview-latest");
    if (!frame) {
      target.className = "latest-summary empty-state compact";
      target.innerHTML = '<span>▤</span><b>No frame in this run</b><small>Choose a run or start a replay to populate this view.</small>';
      setText("#overview-latest-time", "NO FRAME");
      return;
    }
    target.className = "latest-summary";
    const modeLabel = frame.source_mode === "image_inference" ? "MODEL OUTPUT CANDIDATE" : "SCENARIO INPUT";
    target.innerHTML = `<div class="latest-summary-top"><span class="frame-kind">${esc(modeLabel)}</span><span>${esc(sourceLabel(frame))}</span></div><h3>${esc(frame.description || "Frame record")}</h3><p>${esc(frame.caption ? `Caption candidate: “${frame.caption}” · ${frame.caption_status || "unreviewed"}` : frame.source_mode === "image_inference" ? "No caption stored for this sampled frame." : "Authored text fixture; not an image detection.")}</p><p class="telemetry-inline">${esc(telemetrySummary(frame))}</p><div class="object-chips">${(frame.objects || []).slice(0, 8).map((item) => `<span class="object-chip">${esc(item.label)}${item.confidence == null ? "" : ` · ${percent(item.confidence)}`}</span>`).join("") || '<span class="object-chip muted">No object rows</span>'}</div>`;
    setText("#overview-latest-time", humanTime(frame.ts, { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
  }

  function renderZoneLists() {
    const run = activeRun();
    const configured = run
      ? Array.isArray(run.metadata?.zones) ? run.metadata.zones : run.mode === "text" ? state.scenario?.zones || [] : []
      : [];
    const hasZones = Array.isArray(configured) && configured.length > 0;
    const content = hasZones
      ? configured.map((zone) => `<span class="zone-pill">${esc(typeof zone === "string" ? zone : zone.name || JSON.stringify(zone))}</span>`).join("")
      : '<span class="muted-copy">No property zones are associated with this source.</span>';
    $("#zone-list").innerHTML = content;
    $("#scenario-zones").innerHTML = (state.scenario?.zones || []).length
      ? state.scenario.zones.map((zone) => `<span class="zone-pill">${esc(typeof zone === "string" ? zone : zone.name || JSON.stringify(zone))}</span>`).join("")
      : '<span class="muted-copy">No zones were configured in the current scenario.</span>';
  }

  function renderOverview(status) {
    const run = activeRun();
    renderMetricCards(status.counts || {});
    setText("#overview-run-title", run ? run.source_name : "All saved runs");
    const legacy = run?.metadata?.legacy_group;
    setText("#overview-run-status", run ? `${String(run.status).toUpperCase()}${legacy ? " · LEGACY GROUP" : ""}` : "CUMULATIVE VIEW");
    $("#overview-run-status").classList.toggle("done", run?.status === "complete");
    $("#overview-run-status").classList.toggle("live", run?.status === "running");
    const details = run
      ? `${run.mode === "image_inference" ? "Ordered image replay" : run.mode === "text" ? "Configured text scenario" : "Stored run"} · started ${humanTime(run.started_at)} · ${number(run.processed_frames)} of ${number(run.expected_frames ?? run.processed_frames)} frames processed.${legacy ? " Original run boundaries are unknown; this is a legacy grouping." : ""}`
      : `${state.runs.length} saved run(s) are included. Counts are cumulative across all source modes.`;
    setText("#overview-run-detail", details);
    setText("#overview-run-summary", state.runSummary?.sentence || "Select one saved run to see its evidence summary.");
    const recommendation = state.runSummary?.recommendation || "A run-specific review cue appears after a saved run is selected.";
    const recommendationEvidence = state.runSummary?.recommendation_evidence || [];
    $("#overview-run-recommendation").innerHTML = `${esc(recommendation)}${recommendationEvidence.filter((item) => item.frame_id != null).slice(0, 2).map((item) => ` <button class="inline-link" data-frame-jump="${esc(item.frame_id)}" type="button">open frame ${esc(item.frame_id)}</button>`).join("")}`;
    const metadata = run?.metadata || {};
    const telemetryProfile = metadata.telemetry_profile;
    $("#replay-evidence-note").innerHTML = run?.mode === "image_inference"
      ? `<b>Evidence rule</b> The selected image run stores source frame, sample position, model output, and annotations. ${telemetryProfile ? `It also stores ${esc(telemetryProfile.label)} from ${esc(telemetryProfile.source)}; values are simulated and aligned by sample position, not capture time. No property zone or GPS is inferred.` : "No telemetry profile is attached; detections remain unlocated model candidates."}`
      : `<b>Evidence rule</b> Select an image run to inspect its source frames and telemetry provenance. Scenario telemetry belongs only to the authored text fixture.`;
    const modelValue = run?.mode === "image_inference"
      ? `${metadata.detector_model || "detector not recorded"} · cutoff ${metadata.confidence_threshold ?? "not recorded"} · ${metadata.caption_model || "captioner not recorded"}`
      : run?.mode === "text" ? "Deterministic parser and context rules" : "Mixed saved sources";
    const sourceValue = run?.mode === "image_inference" ? `${number(metadata.source_frame_count)} source JPGs · step ${number(metadata.frame_step)}${telemetryProfile ? " · simulated telemetry attached" : " · image-only"}` : run?.mode === "text" ? `${number(run.expected_frames)} configured records` : "All saved frame rows";
    $("#overview-run-provenance").innerHTML = `
      <div><small>RUN ID</small><b>${esc(run?.run_id || "All runs")}</b></div>
      <div><small>INPUT</small><b>${esc(sourceValue)}</b></div>
      <div><small>MODELS / RULES</small><b>${esc(modelValue)}</b></div>
      <div><small>MEAN DETECTOR TIME</small><b>${run?.avg_detector_ms == null ? "not recorded" : fmtMs(run.avg_detector_ms)}</b></div>`;
    renderZoneLists();
    renderOverviewLatest(status.latest_frame);
    renderSelectedSource();
    renderReplayTimeline();
  }

  function bboxPercent(item, frame) {
    const x = Number(item.bbox_x), y = Number(item.bbox_y), w = Number(item.bbox_w), h = Number(item.bbox_h);
    const width = Number(frame.image_width), height = Number(frame.image_height);
    if (![x, y, w, h, width, height].every(Number.isFinite) || width <= 0 || height <= 0 || w <= 0 || h <= 0) return null;
    return { left: Math.max(0, x / width * 100), top: Math.max(0, y / height * 100), width: Math.min(100, w / width * 100), height: Math.min(100, h / height * 100) };
  }

  function objectRows(rows, title, frame, kind) {
    if (!rows.length) {
      const emptyMessage = kind === "annotation" && frame.ground_truth_available
        ? "The annotation file was loaded; this source frame has no eligible object rows."
        : `No ${kind} records are attached to this frame.`;
      return `<div class="label-group"><div class="eyebrow">${esc(title)} · 0</div><p class="muted-copy">${esc(emptyMessage)}</p></div>`;
    }
    return `<div class="label-group"><div class="eyebrow">${esc(title)} · ${rows.length}</div><div class="label-list">${rows.map((item) => {
      const coords = bboxPercent(item, frame);
      const box = coords ? `<span class="bbox-chip">x ${number(item.bbox_x)}, y ${number(item.bbox_y)}, w ${number(item.bbox_w)}, h ${number(item.bbox_h)}</span>` : "";
      const confidence = item.confidence == null ? "" : ` · ${percent(item.confidence)}`;
      return `<div class="label-row"><b>${esc(item.name || item.label)}</b><span>${esc(item.label)}${confidence}</span><small>${esc(item.source || (kind === "annotation" ? "dataset_annotation" : "source unavailable"))}</small>${box}</div>`;
    }).join("")}</div></div>`;
  }

  function renderEvidence(frame) {
    const target = $("#frame-evidence");
    if (!frame) {
      target.className = "frame-evidence empty-state compact";
      target.innerHTML = '<span>◉</span><b>No frame selected</b><small>Select a saved row to view its source image and associated records.</small>';
      setText("#evidence-heading", "Choose an indexed frame");
      setText("#evidence-source-kind", "NO SELECTION");
      return;
    }
    target.className = "frame-evidence";
    const isImage = frame.source_mode === "image_inference";
    const candidateBoxes = (frame.objects || []).map((item) => {
      const box = bboxPercent(item, frame);
      return box ? `<span class="bbox ${item.source === "visdrone_ground_truth" ? "bbox-gt" : ""}" style="left:${box.left}%;top:${box.top}%;width:${box.width}%;height:${box.height}%"><b>${esc(item.label)}${item.confidence == null ? "" : ` ${Math.round(item.confidence * 100)}%`}</b></span>` : "";
    }).join("");
    const groundTruthBoxes = (frame.ground_truth || []).map((item) => {
      const box = bboxPercent(item, frame);
      return box ? `<span class="bbox bbox-gt" style="left:${box.left}%;top:${box.top}%;width:${box.width}%;height:${box.height}%"><b>GT · ${esc(item.label)}</b></span>` : "";
    }).join("");
    const imageWidth = Number(frame.image_width) > 0 ? Number(frame.image_width) : 16;
    const imageHeight = Number(frame.image_height) > 0 ? Number(frame.image_height) : 9;
    const imageMarkup = frame.image_path
      ? `<div class="source-image-wrap" style="aspect-ratio:${imageWidth} / ${imageHeight}"><img class="source-frame-image" src="${esc(frame.image_path)}" alt="Source frame ${esc(frame.source_frame ?? frame.frame_id)}"><div class="frame-box-layer">${candidateBoxes}${groundTruthBoxes}</div><span class="image-source-stamp">${esc(sourceLabel(frame))}</span></div><div class="box-legend"><span class="model-legend">Model candidates</span><span class="annotation-legend">Dataset annotations</span></div>`
      : `<div class="no-source-image"><span>▤</span><b>No image file is attached to this row</b><small>${isImage ? "The image path was not stored." : "This row comes from an authored text scenario, not an image."}</small></div>`;
    const flags = frame.flags || [];
    const sequenceName = frame.source_ref?.split("/").at(-2);
    const annotationSource = frame.ground_truth_available
      ? sequenceName ? `VisDrone2019-VID-val/annotations/${sequenceName}.txt` : "Loaded for this frame"
      : "Not attached / unknown";
    const caption = isImage
      ? `<div class="caption-candidate"><div class="eyebrow">VLM CAPTION CANDIDATE · ${esc(frame.caption_status || "not generated")}</div><p>${frame.caption ? `“${esc(frame.caption)}”` : "No caption was stored for this frame."}</p><small>${esc(frame.caption_source || "No caption model recorded")} · ${frame.caption_ms == null ? "latency not recorded" : fmtMs(frame.caption_ms)}</small></div>`
      : `<div class="caption-candidate"><div class="eyebrow">SOURCE TEXT</div><p>${esc(frame.description || "No description stored.")}</p><small>This is scenario-authored text; it is not a model caption.</small></div>`;
    const telemetry = `<div class="frame-telemetry"><div class="eyebrow">FRAME-ALIGNED TELEMETRY</div><b>${esc(telemetrySummary(frame))}</b><small>${frame.telemetry_source ? `This simulated profile sample is attached to replay sample ${number(frame.sample_index)} by sample order; it is not synchronized to the dataset capture clock and provides no property location.` : isImage ? "The source dataset supplies no drone telemetry for this frame." : "Values come from the configured authored scenario fixture."}</small></div>`;
    const objectTitle = isImage ? "MODEL CANDIDATE ROWS" : "AUTHORED SCENARIO ENTITIES";
    target.innerHTML = `${imageMarkup}<div class="frame-evidence-header"><span>FRAME ${esc(frame.frame_id)}</span><span>${humanTime(frame.ts, { second: "2-digit" })}</span></div><h3>${esc(frame.description || "Frame record")}</h3><div class="frame-provenance-row"><span><small>RUN</small><b>${esc(frame.run_id || "legacy / unassigned")}</b></span><span><small>SOURCE</small><b>${esc(sourceLabel(frame))}</b></span><span><small>MODEL LATENCY</small><b>${fmtMs(frame.detector_ms)}</b></span><span><small>ANNOTATION SOURCE</small><b>${esc(annotationSource)}</b></span></div>${telemetry}${caption}<div class="label-columns">${objectRows(frame.objects || [], objectTitle, frame, "object")}${objectRows(frame.ground_truth || [], "DATASET GROUND TRUTH", frame, "annotation")}</div>${flags.length ? `<div class="frame-flags"><div class="eyebrow">REVIEW FLAGS · ${flags.length}</div>${flags.map((flag) => `<p>⚑ ${esc(flag.detail || flag)}</p>`).join("")}</div>` : `<p class="muted-copy">No automated caption review flags are stored for this frame. This does not establish model correctness.</p>`}`;
    setText("#evidence-heading", `Frame ${frame.frame_id} · ${frame.source_mode === "image_inference" ? "image inference" : "text scenario"}`);
    setText("#evidence-source-kind", isImage ? "IMAGE CANDIDATES" : "AUTHORED TEXT");
    const ignoredRegions = frame.ignore_regions || [];
    const ignoreLayer = target.querySelector(".frame-box-layer");
    if (ignoreLayer && ignoredRegions.length) {
      ignoreLayer.insertAdjacentHTML("beforeend", ignoredRegions.map((item) => {
        const box = bboxPercent(item, frame);
        return box ? `<span class="bbox bbox-ignore" title="Not scored: ${esc(item.ignore_reason)}" style="left:${box.left}%;top:${box.top}%;width:${box.width}%;height:${box.height}%"><b>IGNORE</b></span>` : "";
      }).join(""));
      target.querySelector(".box-legend")?.insertAdjacentHTML("beforeend", '<span class="ignore-legend">Evaluation ignore region</span>');
      target.insertAdjacentHTML("beforeend", `<p class="callout-note">${ignoredRegions.length} annotation region(s) are preserved separately and excluded from scoring.</p>`);
    }
  }

  function renderFrameIndex() {
    setText("#frame-list-heading", state.activeRunId ? activeRun()?.source_name || "Selected run" : "All saved runs");
    const run = activeRun();
    setText("#search-scope", run ? `${run.mode === "image_inference" ? "IMAGE" : "TEXT"} · ONE RUN` : "ALL SAVED RUNS");
    setText("#search-scope-note", run
      ? `Searching “${run.source_name}” only. To find a frame from another run, choose All saved runs in the selector above.`
      : "Searching all saved runs. Results keep their source run and frame provenance.");
    renderFrameList(state.frames, "#all-frame-list", 50);
    const first = state.frameTotal ? state.frameOffset + 1 : 0;
    const last = Math.min(state.frameOffset + state.frames.length, state.frameTotal);
    setText("#frame-page-label", `${number(first)}–${number(last)} of ${number(state.frameTotal)}`);
    $("#frame-page-prev").disabled = state.frameOffset <= 0;
    $("#frame-page-next").disabled = state.frameOffset + state.frames.length >= state.frameTotal;
    const selected = state.frames.find((row) => String(row.frame_id) === String(state.selectedFrameId));
    if (selected) renderEvidence(selected);
  }

  function renderReplay(status) {
    const video = status.video || {};
    if (video.run_id && video.run_id === state.activeRunId) state.replayLaunchError = null;
    const models = video.models || {};
    const detector = models.detector || {};
    const captioner = models.captioner || {};
    const selectedRun = activeRun();
    const selectedThresholdValue = selectedRun?.mode === "image_inference" ? selectedRun.metadata?.confidence_threshold : null;
    const replayBusy = Boolean(video.running || state.videoSubmitting || status.simulation?.running);
    $("#video-sequence-select").disabled = replayBusy;
    $("#frame-step").disabled = replayBusy;
    $("#telemetry-profile-select").disabled = replayBusy;
    setText("#detector-model", detector.id || "Model not reported");
    setText("#caption-model", captioner.id || "Model not reported");
    setText("#detector-state", `${detector.device || "CPU"} · ${detector.loaded ? "weights loaded" : "lazy load on replay"} · ${selectedThresholdValue == null ? "runtime" : "selected run"} cutoff ${selectedThresholdValue ?? detector.threshold ?? "—"}`);
    setText("#caption-state", `${captioner.device || "CPU"} · ${captioner.loaded ? "weights loaded" : "lazy load on key frame"}`);
    const selected = state.selectedVideo;
    const selectedProfile = state.telemetryProfiles.find((item) => item.id === $("#telemetry-profile-select").value);
    const button = $("#video-replay-button");
    if (selected) {
      const selectedCount = sampledCount(selected.frame_count);
      setText("#sample-plan", `${number(selected.frame_count)} available JPGs · ${number(selectedCount)} samples · every ${state.frameStep}th available frame plus the last. ${selectedProfile ? `${selectedProfile.label} is simulated and sample-aligned.` : "No telemetry attached."}`);
    }
    button.disabled = state.videoSubmitting || Boolean(status.simulation?.running) || (!video.running && !selected);
    button.innerHTML = state.videoSubmitting ? "Starting replay…" : video.running ? "Stop image replay <span>■</span>" : selected ? `Analyze ${number(sampledCount(selected.frame_count))} sampled frames${selectedProfile ? " + simulated telemetry" : ""} <span>↗</span>` : "Analyze sampled frames <span>↗</span>";
    const stageLabels = { "starting replay": "Starting replay worker", "loading detector": "Loading detector", "reading frame": "Reading source JPG", "detecting objects": "Running detector", "captioning key frame": "Running key-frame captioner", "waiting for next sample": "Frame stored · waiting for next sample", complete: "Replay complete" };
    const warningList = $("#replay-warning-list");
    warningList.innerHTML = (video.warnings || []).map((warning) => `<div class="warning-item">${esc(warning)}</div>`).join("");
    const selectedIsOther = selected && video.sequence && video.sequence !== selected.name;
    const progress = state.videoSubmitting
      ? "Submitting the replay request to the connected API. A new run ID should appear in the selector as soon as it is created."
      : state.replayLaunchError ? `Replay request failed: ${state.replayLaunchError}`
      : video.running
      ? `${stageLabels[video.stage] || "Processing"} · ${number(video.current_index || 0)} / ${number(video.total || 0)} samples · source frame ${video.current_source_frame == null ? "—" : String(video.current_source_frame).padStart(7, "0")}`
      : video.error ? `Replay stopped with an error: ${video.error}`
        : selectedIsOther ? `${number(selected.frame_count)} source JPGs selected. Previewing does not run inference; press Analyze to process this sequence.`
        : video.total ? `${stageLabels[video.stage] || "Replay stopped"} · ${number(video.current_index || 0)} / ${number(video.total)} samples · ${number(video.detection_count || 0)} candidate detections · ${number(video.caption_count || 0)} captions`
          : selected ? `${number(selected.frame_count)} source JPGs. Previewing does not run inference; press Analyze to process the sampled frames.`
            : "Choose a sequence present in the local dataset.";
    $("#video-replay-status").textContent = progress;
    $("#video-replay-status").dataset.kind = state.replayLaunchError || video.error ? "error" : video.warnings?.length ? "warning" : video.running || state.videoSubmitting ? "active" : "idle";
    setText("#pipeline-run-id", video.run_id ? (video.run_id === state.activeRunId ? `WORKER RUN ${video.run_id}` : `SELECTED ${state.activeRunId || "ALL"} · WORKER ${video.run_id}`) : "NO IMAGE REPLAY RUN");
    const stages = [
      ["01", "Source", selected?.name || video.sequence || "No sequence selected", selected ? `${number(selected.frame_count)} JPG frames available` : "Loaded from local archive"],
      ["02", "Sampling", "Available frame indices", `Step ${state.frameStep} · include last available frame`],
      ["03", "Inference", detector.id || "YOLOS Tiny", `cutoff ${selectedThresholdValue ?? detector.threshold ?? "—"} · ${fmtMs(video.detector_latency_ms_last)} last frame`],
      ["04", "Optional caption", captioner.id || "SmolVLM 256M", video.caption_enabled ? `${fmtMs(video.caption_latency_ms_last)} last captioned frame` : "Off for this run · no caption inference"],
      ["05", "Persistence", "SQLite + JSONL audit", video.telemetry_profile ? "Frame, candidate, annotation, and telemetry profile provenance" : "Run-scoped frame, object, and annotation rows"],
    ];
    $("#pipeline-stages").innerHTML = stages.map(([numberLabel, title, detail, note]) => `<div class="pipeline-stage"><span>${numberLabel}</span><div><b>${esc(title)}</b><strong>${esc(detail)}</strong><small>${esc(note)}</small></div></div>`).join("");
  }

  function renderScenario() {
    const scenario = state.scenario;
    if (!scenario) return;
    setText("#scenario-heading", scenario.name || "Configured text scenario");
    setText("#scenario-detail", `${number(scenario.record_count)} authored records · timezone ${scenario.timezone || "not specified"} · source ${scenario.source || "configured JSON"}. This is deterministic simulated input, separate from image inference.`);
    renderZoneLists();
  }

  function renderSiteMap(payload) {
    if (!payload?.layout) return;
    const layout = payload.layout;
    const zones = Array.isArray(layout.zones) ? layout.zones : [];
    const activity = Array.isArray(payload.activity) ? payload.activity : [];
    const counts = new Map();
    for (const row of activity) {
      const key = row.map_zone_id;
      if (!key) continue;
      const item = counts.get(key) || { events: 0, alerts: 0 };
      item[row.category === "alert" ? "alerts" : "events"] += 1;
      counts.set(key, item);
    }
    const box = (Array.isArray(layout.view_box) && layout.view_box.length === 4 && layout.view_box.every(Number.isFinite))
      ? layout.view_box.join(" ") : "0 0 1000 680";
    const points = (items) => Array.isArray(items) ? items.map((point) => {
      const x = Number(point?.[0]), y = Number(point?.[1]);
      return Number.isFinite(x) && Number.isFinite(y) ? `${x},${y}` : "";
    }).filter(Boolean).join(" ") : "";
    const pathForRings = (rings) => (Array.isArray(rings) ? rings : []).map((ring) => {
      const values = points(ring).split(" ").filter(Boolean);
      return values.length ? `M ${values.join(" L ")} Z` : "";
    }).filter(Boolean).join(" ");
    const features = (layout.features || []).map((feature) => {
      const geometry = points(feature.points);
      if (!geometry) return "";
      if (feature.kind === "boundary") return `<polyline class="schematic-boundary" points="${geometry}"/>`;
      if (feature.kind === "road") return `<polyline class="schematic-road" points="${geometry}"/>`;
      return "";
    }).join("");
    const structures = (layout.structures || []).map((structure) => {
      const geometry = points(structure.polygon);
      if (!geometry) return "";
      const xs = structure.polygon.map((point) => Number(point[0]));
      const ys = structure.polygon.map((point) => Number(point[1]));
      const x = Math.min(...xs), y = Math.min(...ys), width = Math.max(...xs) - x;
      return `<polygon class="schematic-structure" points="${geometry}"/><text class="schematic-structure-label" x="${x + width / 2}" y="${y - 9}">${esc(structure.name || "Structure")}</text>`;
    }).join("");
    const zoneShapes = zones.map((zone) => {
      let shape = "";
      if (Array.isArray(zone.rings) && zone.rings.length) {
        shape = `<path class="schematic-zone zone-${esc(zone.kind || "default")}" fill-rule="evenodd" d="${pathForRings(zone.rings)}"/>`;
      } else {
        const geometry = points(zone.polygon);
        if (geometry) shape = `<polygon class="schematic-zone zone-${esc(zone.kind || "default")}" points="${geometry}"/>`;
      }
      const labelPoint = points([zone.label_anchor]).split(",");
      const activityPoint = points([zone.activity_anchor]).split(",");
      const label = labelPoint.length === 2 ? `<text class="schematic-zone-label" x="${labelPoint[0]}" y="${labelPoint[1]}">${esc(zone.name || zone.id || "Zone").toUpperCase()}</text>` : "";
      const tally = counts.get(zone.id) || { events: 0, alerts: 0 };
      const total = tally.events + tally.alerts;
      const marker = total && activityPoint.length === 2
        ? `<g class="schematic-activity-marker" transform="translate(${activityPoint[0]} ${activityPoint[1]})"><circle r="23"/><text y="5">${total > 99 ? "99+" : total}</text><title>${total} zone-level record(s): ${tally.alerts} alert(s), ${tally.events} event(s)</title></g>`
        : "";
      return `${shape}${label}${marker}`;
    }).join("");
    const [x, y, width, height] = box.split(" ").map(Number);
    const svg = `<svg class="site-map-svg" viewBox="${box}" role="img" aria-labelledby="site-map-svg-title site-map-svg-desc"><title id="site-map-svg-title">${esc(layout.title || "Zone schematic")}</title><desc id="site-map-svg-desc">Illustrative, not-to-scale site diagram. Activity markers summarize named zones; they are not GPS positions.</desc><defs><pattern id="map-grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M 24 0 L 0 0 0 24" fill="none" stroke="#d7dfca" stroke-width="1"/></pattern></defs><rect x="${x}" y="${y}" width="${width}" height="${height}" class="schematic-ground"/><rect x="${x}" y="${y}" width="${width}" height="${height}" fill="url(#map-grid)"/>${features}${structures}${zoneShapes}<g class="schematic-compass" transform="translate(${x + width - 55} ${y + 55})"><path d="M0 26 L12 0 L24 26 L12 20 Z"/><text x="12" y="42" text-anchor="middle">N</text></g><text class="schematic-stamp" x="${x + width - 20}" y="${y + height - 14}" text-anchor="end">LOCAL SVG · DIAGRAM UNITS</text></svg>`;
    const canvas = $("#site-map-canvas");
    if (canvas) canvas.innerHTML = svg;

    const imageOnly = payload.location_status === "unavailable";
    const selectedRun = payload.run;
    setText("#site-map-title", layout.title || "Example property layout");
    setText("#site-map-status", imageOnly ? "LOCATION UNAVAILABLE" : selectedRun ? "SCHEMATIC · ZONE CONTEXT" : "ALL TEXT RUNS · ZONE SUMMARY");
    setText("#site-map-note", payload.location_message || layout.source_note || "Illustrative layout; no scale or geographic coordinates.");
    const unmapped = $("#site-map-unmapped");
    if (unmapped) {
      unmapped.hidden = !payload.unmapped_activity_count;
      unmapped.textContent = payload.unmapped_activity_count ? `${number(payload.unmapped_activity_count)} zone-linked record(s) were omitted because their zone is not in this schematic.` : "";
    }

    const activityList = $("#map-activity-list");
    if (imageOnly) {
      const candidates = payload.visual_observations || [];
      setText("#map-activity-eyebrow", "IMAGE MODEL OUTPUT · UNLOCATED");
      setText("#map-activity-title", "Visual candidates for review");
      setText("#map-activity-count", `${number(candidates.length)} shown`);
      setText("#map-activity-note", "These are stored detector outputs, not zone-entry alerts. Each row opens its exact source frame.");
      activityList.innerHTML = candidates.length ? candidates.map((item) => `
        <article class="map-activity-card visual-candidate">
          <div><span class="activity-kind">MODEL CANDIDATE</span><time>${humanTime(item.ts, { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time></div>
          <p>${esc(item.name || item.label || "Unclassified candidate")}${item.confidence == null ? "" : ` · ${percent(item.confidence)} confidence`}</p>
          <small>${esc(item.source_ref || `source frame ${item.source_frame ?? "unknown"}`)} · ${esc(item.source || "model source unavailable")}</small>
          <button class="inline-link" data-frame-jump="${esc(item.frame_id)}" type="button">Open frame ${esc(item.frame_id)} →</button>
        </article>`).join("") : '<div class="empty-state compact"><span>◉</span><b>No stored model candidates in this run</b><small>Replay a sequence to populate this review list. No map location will be inferred.</small></div>';
    } else {
      setText("#map-activity-eyebrow", selectedRun ? String(selectedRun.source_name || "SELECTED RUN").toUpperCase() : "CUMULATIVE TEXT RUNS");
      setText("#map-activity-title", "Zone events and rule alerts");
      setText("#map-activity-count", `${number(activity.length)} records`);
      setText("#map-activity-note", "Activity comes from stored scenario records. Open a linked frame to inspect the source text and rule output.");
      activityList.innerHTML = activity.length ? activity.slice(0, 120).map((item) => `
        <article class="map-activity-card ${item.category === "alert" ? "rule-alert" : "rule-event"}">
          <div><span class="activity-kind">${esc(item.category === "alert" ? `${item.severity || "rule"} alert` : item.action || "event")}</span><time>${humanTime(item.ts, { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time></div>
          <p>${esc(item.sentence || "Stored zone activity")}</p>
          <small>${esc(item.zone || "zone unavailable")}${item.run_id ? ` · ${esc(item.run_id.slice(0, 10))}` : ""} · ${item.frame_id == null ? "no frame link" : `<button class="inline-link" data-frame-jump="${esc(item.frame_id)}" type="button">frame ${esc(item.frame_id)}</button>`}</small>
        </article>`).join("") : '<div class="empty-state compact"><span>◈</span><b>No zone-linked activity in this scope</b><small>Run the authored scenario to see its deterministic events. Unlocated image observations do not become zone alerts.</small></div>';
    }
  }

  async function refreshSiteMap() {
    const scopeVersion = state.scopeVersion;
    const payload = await api(scopedPath("/api/site-map"));
    if (scopeVersion !== state.scopeVersion) return;
    state.siteMap = payload;
    renderSiteMap(payload);
  }

  function renderStatus(status) {
    state.status = status;
    const sim = status.simulation || {};
    const video = status.video || {};
    state.running = Boolean(sim.running || video.running);
    state.videoRunning = Boolean(video.running);
    renderMetricCards(status.counts || {});
    renderOverview(status);
    renderReplay(status);
    renderFrameList(state.overviewFrames, "#frame-list", 8);
    const totalFrames = Number(status.counts?.frames || 0);
    const previewFrames = Math.min(8, totalFrames);
    setText("#recent-frame-scope", state.activeRunId
      ? `Showing ${number(previewFrames)} of ${number(totalFrames)} frames in this run.`
      : `Showing the newest ${number(previewFrames)} of ${number(totalFrames)} frames across saved runs.`);
    renderAlerts(state.alerts);
    const textButton = $("#run-button");
    const scenarioButton = $("#scenario-run-button");
    for (const button of [textButton, scenarioButton]) {
      if (!button) continue;
      button.disabled = state.videoRunning;
      button.classList.toggle("running", sim.running);
      button.innerHTML = sim.running ? "<span>■</span> Stop text scenario" : "<span>▶</span> Run text scenario";
    }
    const database = status.database || {};
    const databaseLabel = database.target || "database target not reported";
    const currentBuild = status.build_id || "older-server";
    setConnection(currentBuild === CLIENT_BUILD_ID, currentBuild === CLIENT_BUILD_ID
      ? `LOCAL API · ${database.project_default ? "PROJECT DB" : "DB OVERRIDE"}`
      : "API/UI VERSION MISMATCH · RESTART SERVER");
    const connection = $("#connection-state");
    connection.title = `API build ${currentBuild} · database ${databaseLabel}${database.project_default ? " · project default" : " · configured override"}`;
    setText("#database-target", database.exists
      ? `${databaseLabel} · ${database.project_default ? "project database" : "configured database"} · ${number(database.size_bytes)} bytes`
      : `${databaseLabel} · database file unavailable`);
    renderAgentStatus();
    renderAgentSuggestions();
    setText("#footer-mode", `${activeRun()?.mode === "image_inference" ? "IMAGE REPLAY" : activeRun()?.mode === "text" ? "TEXT SCENARIO" : "ALL SAVED SOURCES"} · SQLITE EVIDENCE INDEX · ${status.fts5 ? "FTS5 SEARCH" : "SQL SEARCH"}`);
    if (sim.error && sim.error !== state.lastError) toast(sim.error);
    if (video.error && video.error !== state.lastError) toast(video.error);
    state.lastError = video.error || sim.error || null;
  }

  async function refresh({ includeRuns = false } = {}) {
    const scopeVersion = state.scopeVersion;
    const [status, alerts, frames, overviewFrames, runs, mapData, runSummary] = await Promise.all([
      api(scopedPath("/api/status")),
      api(scopedPath("/api/alerts?limit=200")),
      api(scopedPath(`/api/frames?limit=50&offset=${state.frameOffset}`)),
      api(scopedPath("/api/frames?limit=8&offset=0")),
      api("/api/runs?limit=200"),
      state.page === "map" ? api(scopedPath("/api/site-map")) : Promise.resolve(null),
      api(scopedPath("/api/run-summary")),
    ]);
    if (scopeVersion !== state.scopeVersion) return;
    state.status = status;
    state.alerts = alerts;
    state.frames = frames;
    state.overviewFrames = overviewFrames;
    state.frameTotal = status.counts?.frames ?? 0;
    state.runs = runs;
    state.runSummary = runSummary;
    if (mapData) state.siteMap = mapData;
    renderRunPicker();
    renderStatus(status);
    const selectedRun = activeRun();
    const scopeLabel = selectedRun ? `${selectedRun.source_name} · ${selectedRun.run_id.slice(0, 10)}` : "all saved runs (cumulative)";
    setScopeFeedback("ready", `Showing ${scopeLabel} · scope synced with the connected database.`);
    if (state.page === "map") renderSiteMap(state.siteMap);
    if (!state.selectedFrameId) {
      state.selectedFrameId = status.latest_frame?.frame_id ?? frames[0]?.frame_id ?? null;
    }
    renderFrameIndex();
    if (state.page === "evaluation") await refreshEvaluation();
    if (state.page === "runs") await refreshAudit();
  }

  async function loadRunsAndInitialize() {
    state.runs = await api("/api/runs?limit=200");
    const requested = new URL(location.href).searchParams.get("run");
    const hashPage = location.hash.slice(1);
    if (requested && state.runs.some((run) => run.run_id === requested)) state.activeRunId = requested;
    else if (state.runs.length) state.activeRunId = state.runs[0].run_id;
    adoptRunSettings();
    renderRunPicker();
    await refresh();
    if (["overview", "replay", "map", "frames", "alerts", "evaluation", "analyst", "runs"].includes(hashPage)) switchPage(hashPage, false);
  }

  async function loadSequences() {
    const select = $("#video-sequence-select");
    try {
      const [sequenceResult, profileResult] = await Promise.allSettled([
        api("/api/video/sequences"),
        api("/api/telemetry/profiles"),
      ]);
      if (sequenceResult.status === "rejected") throw sequenceResult.reason;
      state.videoSequences = sequenceResult.value;
      state.telemetryProfiles = profileResult.status === "fulfilled" ? profileResult.value : [];
      const profiles = state.telemetryProfiles;
      select.innerHTML = state.videoSequences.length
        ? state.videoSequences.map((item) => `<option value="${esc(item.name)}">${esc(item.name)} · ${number(item.frame_count)} source JPGs</option>`).join("")
        : '<option value="">No image sequences are available</option>';
      const profileSelect = $("#telemetry-profile-select");
      profileSelect.innerHTML = `<option value="">No telemetry · image-only replay</option>${profiles.map((item) => `<option value="${esc(item.id)}">${esc(item.label)} · SIMULATED</option>`).join("")}`;
      const savedProfile = localStorage.getItem("drone-replay-telemetry-profile");
      const selectedProfile = profiles.some((item) => item.id === savedProfile) ? savedProfile : profiles[0]?.id || "";
      profileSelect.value = selectedProfile;
      const profile = state.telemetryProfiles.find((item) => item.id === profileSelect.value);
      setText("#telemetry-profile-note", profile?.description || "No telemetry will be attached. Image detections remain unlocated.");
      if (profileResult.status === "rejected") {
        setText("#telemetry-profile-note", `Simulated telemetry unavailable: ${profileResult.reason?.message || "profile source could not be loaded"}. Image-only replay remains available.`);
      }
      renderVideoSelection();
    } catch (error) {
      select.innerHTML = '<option value="">Local image dataset unavailable</option>';
      $("#video-replay-status").textContent = error.message;
      $("#video-replay-status").dataset.kind = "error";
    }
  }

  function renderVideoSelection() {
    const selectedName = $("#video-sequence-select").value;
    const selected = state.videoSequences.find((item) => item.name === selectedName) || null;
    state.selectedVideo = selected;
    const preview = $("#sequence-preview");
    const button = $("#video-replay-button");
    if (!selected) { preview.hidden = true; button.disabled = true; return; }
    preview.hidden = false;
    setText("#sequence-preview-title", selected.name);
    setText("#sequence-preview-detail", `${number(selected.frame_count)} source JPGs · ${number(sampledCount(selected.frame_count))} samples · indices ${String(selected.first_frame).padStart(7, "0")}–${String(selected.last_frame).padStart(7, "0")}`);
    const image = `${String(selected.first_frame).padStart(7, "0")}.jpg`;
    $("#sequence-preview-image").src = `/api/video/image/${encodeURIComponent(selected.name)}/${image}`;
    $("#sequence-preview-image").alt = `First available source image from ${selected.name}`;
    const count = sampledCount(selected.frame_count);
    const profile = state.telemetryProfiles.find((item) => item.id === $("#telemetry-profile-select").value);
    button.disabled = Boolean(state.status?.simulation?.running || state.status?.video?.running || state.videoSubmitting);
    button.innerHTML = state.videoSubmitting ? "Starting replay…" : state.status?.video?.running ? "Image replay running…" : `Analyze ${number(count)} sampled frames${profile ? " + simulated telemetry" : ""} <span>↗</span>`;
    setText("#sample-plan", `${number(selected.frame_count)} source JPGs · ${number(count)} planned samples · every ${state.frameStep}th available index plus the last. ${profile ? `Selected telemetry: ${profile.label} · SIMULATED · sample-position aligned.` : "No telemetry attached."} Preview only; click Analyze to create a run and update the dashboard.`);
  }

  async function runTextScenario() {
    try {
      if (state.status?.video?.running) return toast("Stop image replay before starting the text scenario.");
      const result = state.status?.simulation?.running
        ? await api("/api/simulation/stop", { method: "POST" })
        : await api("/api/simulation/start", { method: "POST", body: JSON.stringify({ interval_seconds: 0.7 }) });
      if (result.run_id) setActiveRun(result.run_id, { refreshNow: false });
      await refresh({ includeRuns: true });
    } catch (error) { toast(error.message); }
  }

  async function runVideoReplay() {
    let createdRunId = null;
    let launchAccepted = false;
    let runScopeSynced = false;
    try {
      if (state.status?.simulation?.running) return toast("Stop the text scenario before starting image replay.");
      if (state.status?.video?.running) {
        await api("/api/video/stop", { method: "POST" });
        setText("#video-replay-status", "Stop requested. The current frame will finish, then this run will be marked stopped.");
        $("#video-replay-status").dataset.kind = "active";
      } else {
        if (!state.selectedVideo) throw new Error("Choose a sequence from the local dataset before starting replay.");
        state.replayLaunchError = null;
        state.videoSubmitting = true;
        renderReplay(state.status || {});
        const result = await api("/api/video/start", { method: "POST", body: JSON.stringify({ sequence: $("#video-sequence-select").value, interval_seconds: 1.0, frame_step: selectedFrameStep(), confidence_threshold: selectedThreshold(), caption_enabled: $("#caption-enabled").checked, telemetry_profile_id: $("#telemetry-profile-select").value || null }) });
        if (!result.run_id) throw new Error("The API accepted no run ID. No replay was recorded; check the connected API build and database target.");
        createdRunId = result.run_id;
        launchAccepted = true;
        state.videoSubmitting = false;
        setActiveRun(result.run_id, { refreshNow: false });
        setText("#video-replay-status", `Replay run ${result.run_id} created · ${number(result.total)} sampled frames · dashboard scope switched to this run.`);
        $("#video-replay-status").dataset.kind = "active";
      }
      await refresh({ includeRuns: true });
      runScopeSynced = true;
    } catch (error) {
      if (error.runId) {
        createdRunId = error.runId;
        try {
          state.runs = await api("/api/runs?limit=200");
          if (state.runs.some((run) => run.run_id === createdRunId)) {
            setActiveRun(createdRunId, { refreshNow: false });
            await refresh({ includeRuns: true });
            runScopeSynced = true;
          }
        } catch { /* Keep the original launch failure as the primary message. */ }
      }
      state.replayLaunchError = error.runId
        ? `Run ${createdRunId} was saved, but its worker failed to start: ${error.message}`
        : launchAccepted
          ? `Run ${createdRunId} was accepted, but the dashboard could not refresh: ${error.message}. Check the API build and database target.`
          : error.message;
      if (createdRunId && !runScopeSynced) {
        setScopeFeedback("error", `Could not confirm run ${createdRunId} in the dashboard scope. Check the API build and database target, then refresh run history.`);
      }
      setText("#video-replay-status", `Replay did not start: ${state.replayLaunchError}`);
      $("#video-replay-status").dataset.kind = "error";
      toast(`Replay did not start: ${state.replayLaunchError}`);
    } finally {
      state.videoSubmitting = false;
      renderReplay(state.status || {});
      if (state.replayLaunchError) {
        setText("#video-replay-status", `Replay did not start: ${state.replayLaunchError}`);
        $("#video-replay-status").dataset.kind = "error";
      }
    }
  }

  async function searchFrames(query) {
    const clean = query.trim();
    if (!clean) return toast("Enter a label, caption term, source frame, or timestamp.");
    const scopeVersion = state.scopeVersion;
    const runId = state.activeRunId;
    try {
      const result = await api(scopedPath(`/api/search?q=${encodeURIComponent(clean)}`));
      if (scopeVersion !== state.scopeVersion || runId !== state.activeRunId) return;
      const rows = result.frames || [];
      $("#search-results").innerHTML = rows.length
        ? `<div class="result-heading">${number(rows.length)} MATCHING FRAME ROWS</div>${rows.slice(0, 30).map((frame) => `<button class="search-result" data-frame-id="${esc(frame.frame_id)}" type="button"><span class="result-time">${humanTime(frame.ts)}</span><b>${esc(frame.description || "Frame record")}</b><small>${esc(sourceLabel(frame))} · ${esc(frame.zone || "no zone")}</small></button>`).join("")}`
        : `<span class="search-hint">No indexed frame matched “${esc(clean)}”${state.activeRunId ? ` in “${esc(activeRun()?.source_name || "the selected run") }”. Switch the run selector to All saved runs to search older runs.` : " across the saved runs."}</span>`;
      if (state.page !== "frames") switchPage("frames");
    } catch (error) { toast(error.message); }
  }

  async function loadFrame(frameId) {
    const scopeVersion = state.scopeVersion;
    const runId = state.activeRunId;
    const frame = await api(`/api/frames/${encodeURIComponent(frameId)}`);
    if (scopeVersion !== state.scopeVersion || runId !== state.activeRunId) return;
    if (!frame) return toast(`Frame ${frameId} is not available in the selected scope.`);
    if (state.activeRunId && frame.run_id !== state.activeRunId) return toast(`Frame ${frameId} belongs to a different run.`);
    state.selectedFrameId = frame.frame_id;
    if (state.page !== "frames") switchPage("frames");
    renderEvidence(frame);
  }

  async function refreshEvaluation({ force = false } = {}) {
    const target = $("#evaluation-content");
    $("#evaluation-diagnostics").innerHTML = "";
    const run = activeRun();
    const scopeVersion = state.scopeVersion;
    if (!run || run.mode !== "image_inference") {
      target.innerHTML = '<div class="panel empty-state"><span>⌁</span><b>Select an image-inference run</b><small>Text scenarios have no detector ground truth and are not scored.</small></div>';
      return;
    }
    if (!force && state.evalRunId === run.run_id && Date.now() - state.evalUpdatedAt < 10000) return;
    state.evalRunId = run.run_id;
    state.evalUpdatedAt = Date.now();
    const metrics = await api(scopedPath("/api/evaluation/detections"));
    if (scopeVersion !== state.scopeVersion || run.run_id !== state.activeRunId) return;
    if (!metrics.frames_evaluated) {
      target.innerHTML = `<div class="panel empty-state"><span>⌁</span><b>No annotated image frames are available for evaluation</b><small>${number(metrics.frames_without_ground_truth || 0)} image frame(s) have no available annotation record. Run image inference with attached VisDrone annotations to calculate metrics.</small></div>`;
      state.evalUpdatedAt = Date.now();
      return;
    }
    const classes = Object.entries(metrics.per_class || {}).sort((left, right) => (right[1].tp + right[1].fp + right[1].fn) - (left[1].tp + left[1].fp + left[1].fn));
    const localization = metrics.class_agnostic_metrics || {};
    $("#evaluation-diagnostics").innerHTML = `<p class="callout-note evaluation-diagnostic">Class-agnostic localization F1: <b>${percent(localization.f1)}</b> · ${number(metrics.ignored_prediction_boxes || 0)} candidate box(es) overlapping dataset ignore regions excluded from scoring. Same sampled frames; diagnostic only.</p>`;
    target.innerHTML = `<section class="metrics-grid eval-metrics"><article class="metric-card metric-cream"><div class="metric-label">F1 SCORE <span>↗</span></div><b>${percent(metrics.f1)}</b><small>Class-aware matching at IoU ${metrics.iou_threshold}</small></article><article class="metric-card metric-green"><div class="metric-label">PRECISION <span>✳</span></div><b>${percent(metrics.precision)}</b><small>${number(metrics.false_positives)} unmatched prediction boxes</small></article><article class="metric-card metric-yellow"><div class="metric-label">RECALL <span>↗</span></div><b>${percent(metrics.recall)}</b><small>${number(metrics.false_negatives)} unmatched annotation boxes</small></article><article class="metric-card metric-orange"><div class="metric-label">EVALUATED FRAMES <span>!</span></div><b>${number(metrics.frames_evaluated)}</b><small>${number(metrics.annotation_boxes)} labels · ${number(metrics.prediction_boxes)} candidates</small></article></section><article class="panel evaluation-table-panel"><div class="panel-heading"><div><div class="eyebrow">CLASS BREAKDOWN</div><h2>Prediction and annotation matches</h2></div><span class="search-count">ONE-TO-ONE · IOU ≥ ${metrics.iou_threshold}</span></div><div class="table-scroll"><table class="data-table"><thead><tr><th>Class</th><th>TP</th><th>FP</th><th>FN</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead><tbody>${classes.map(([label, score]) => { const p = score.tp + score.fp ? score.tp / (score.tp + score.fp) : 0; const r = score.tp + score.fn ? score.tp / (score.tp + score.fn) : 0; return `<tr><td>${esc(label)}</td><td>${number(score.tp)}</td><td>${number(score.fp)}</td><td>${number(score.fn)}</td><td>${percent(p)}</td><td>${percent(r)}</td><td>${percent(p + r ? 2 * p * r / (p + r) : 0)}</td></tr>`; }).join("") || '<tr><td colspan="7">No prediction or annotation boxes stored.</td></tr>'}</tbody></table></div><p class="callout-note">Computed from ${number(metrics.frames_evaluated)} frames whose annotation source is known, with ${number(metrics.frames_without_ground_truth || 0)} image frame(s) excluded for unavailable annotations. This describes only the selected run; it is not evidence of general accuracy. Inspect individual frames before drawing conclusions.</p></article>`;
  }

  async function askAnalyst(question) {
    const clean = question.trim();
    if (!clean) return;
    const scopeVersion = state.scopeVersion;
    const runId = state.activeRunId;
    const output = $("#agent-response");
    output.classList.add("show");
    output.textContent = "Querying the selected run's stored evidence…";
    try {
      const result = await api("/api/agent/query", { method: "POST", body: JSON.stringify({ question: clean, run_id: runId || null, conversation_id: state.conversationId }) });
      if (scopeVersion !== state.scopeVersion || runId !== state.activeRunId) return;
      const evidence = (result.evidence || []).map((item) => {
        const frameId = item.frame_id;
        const details = item.description || item.sentence || item.text || item.rule || item.name || "Stored evidence row";
        const source = item.source_ref || item.zone || item.type || item.severity || "indexed record";
        return `<button class="agent-evidence-row" ${frameId == null ? "disabled" : `data-frame-jump="${esc(frameId)}"`} type="button"><span>${frameId == null ? "Stored summary" : `Frame ${esc(frameId)}`} · ${humanTime(item.ts || item.timestamp || item.ts_from)}</span><b>${esc(details)}</b><small>${esc(source)}</small></button>`;
      }).join("");
      output.innerHTML = `<b>${esc(result.answer)}</b><small class="agent-tool-note">Tool: ${esc(result.tool)} · ${esc(result.engine)}${result.context_applied ? " · follow-up context applied" : ""}</small>${evidence ? `<div class="agent-evidence">${evidence}</div>` : ""}`;
      setText("#agent-engine-status", result.langchain_available ? "LangChain StructuredTools · evidence-only bounded query router" : "LangChain package unavailable · deterministic direct tool fallback active");
    } catch (error) {
      if (scopeVersion !== state.scopeVersion || runId !== state.activeRunId) return;
      output.innerHTML = `<b>Query failed: ${esc(error.message)}</b><small class="agent-tool-note">No answer was produced. Check the local API connection and selected run.</small>`;
      output.classList.add("show");
    }
  }

  async function refreshAgentStatus() {
    try {
      state.agentStatus = await api("/api/agent/status");
      renderAgentStatus();
    } catch {
      state.agentStatus = null;
      renderAgentStatus();
    }
  }

  async function refreshAudit() {
    const scopeVersion = state.scopeVersion;
    const runId = state.activeRunId;
    const list = $("#run-history-list");
    list.innerHTML = state.runs.length ? state.runs.map((run) => {
      const legacy = run.metadata?.legacy_group;
      const checked = run.run_id === state.activeRunId;
      return `<button class="run-row ${checked ? "selected" : ""}" data-run-id="${esc(run.run_id)}" type="button"><span class="run-row-icon">${run.mode === "image_inference" ? "◉" : "▤"}</span><span class="run-row-body"><b>${esc(run.source_name)}</b><small>${esc(run.mode)} · ${esc(run.status)} · ${humanTime(run.started_at)}</small><small>${number(run.frame_count)} frames · ${number(run.object_count)} objects · ${number(run.alert_count)} alerts${legacy ? " · original run boundaries unknown" : ""}</small></span><span class="run-row-id">${esc(run.run_id.slice(0, 10))}…</span></button>`;
    }).join("") : '<div class="empty-state compact"><span>◷</span><b>No saved runs yet</b><small>Start a text scenario or image replay.</small></div>';
    const run = activeRun();
    setText("#audit-run-label", run ? run.run_id : "ALL RUNS");
    const rows = await api(scopedPath("/api/audit?limit=150"));
    if (scopeVersion !== state.scopeVersion || runId !== state.activeRunId) return;
    const target = $("#audit-list");
    target.innerHTML = rows.length ? rows.slice().reverse().map((row) => `<article class="audit-row"><div><b>${esc(row.type || "audit event")}</b><time>${humanTime(row.time, { second: "2-digit" })}</time></div><pre>${esc(JSON.stringify(row.data || {}, null, 2))}</pre></article>`).join("") : `<div class="empty-state compact"><span>◷</span><b>${run?.metadata?.legacy_group ? "Legacy group has no per-run audit IDs" : "No audit events for this run"}</b><small>${run?.metadata?.legacy_group ? "Earlier rows were written before audit records included run IDs." : "Audit events appear as a replay is processed."}</small></div>`;
  }

  document.addEventListener("click", (event) => {
    const nav = event.target.closest("[data-view]");
    if (nav) { switchPage(nav.dataset.view); return; }
    const jump = event.target.closest("[data-frame-jump]");
    if (jump) { event.preventDefault(); loadFrame(jump.dataset.frameJump).catch((error) => toast(error.message)); return; }
    const frame = event.target.closest("[data-frame-id]");
    if (frame) { loadFrame(frame.dataset.frameId).catch((error) => toast(error.message)); return; }
    const run = event.target.closest("[data-run-id]");
    if (run) {
      setActiveRun(run.dataset.runId);
    }
  });

  $("#run-select").addEventListener("change", () => {
    setActiveRun($("#run-select").value);
  });
  $("#run-button").addEventListener("click", runTextScenario);
  $("#scenario-run-button").addEventListener("click", runTextScenario);
  $("#video-replay-button").addEventListener("click", runVideoReplay);
  $("#video-sequence-select").addEventListener("change", () => { state.replayLaunchError = null; renderVideoSelection(); });
  $("#telemetry-profile-select").addEventListener("change", (event) => {
    localStorage.setItem("drone-replay-telemetry-profile", event.currentTarget.value);
    const profile = state.telemetryProfiles.find((item) => item.id === event.currentTarget.value);
    setText("#telemetry-profile-note", profile?.description || "No telemetry will be attached. Image detections remain unlocated.");
    renderVideoSelection();
  });
  $("#frame-step").addEventListener("change", () => { selectedFrameStep(); renderVideoSelection(); renderReplay(state.status || {}); });
  $("#confidence-threshold").addEventListener("input", selectedThreshold);
  $("#caption-enabled").addEventListener("change", (event) => { state.captionEnabled = event.currentTarget.checked; });
  $("#refresh-frames").addEventListener("click", () => refresh().catch((error) => toast(error.message)));
  $("#frame-page-refresh").addEventListener("click", () => refresh().catch((error) => toast(error.message)));
  $("#frame-page-prev").addEventListener("click", () => { state.frameOffset = Math.max(0, state.frameOffset - 50); refresh().catch((error) => toast(error.message)); });
  $("#frame-page-next").addEventListener("click", () => { if (state.frameOffset + state.frames.length < state.frameTotal) { state.frameOffset += 50; refresh().catch((error) => toast(error.message)); } });
  $("#refresh-runs").addEventListener("click", async () => { try { state.runs = await api("/api/runs?limit=200"); await refresh(); await refreshAudit(); } catch (error) { toast(error.message); } });
  $("#search-form").addEventListener("submit", (event) => { event.preventDefault(); searchFrames($("#search-input").value); });
  $("#agent-form").addEventListener("submit", (event) => { event.preventDefault(); askAnalyst($("#agent-question").value); });
  $$("[data-question]").forEach((button) => button.addEventListener("click", () => { $("#agent-question").value = button.dataset.question; askAnalyst(button.dataset.question); }));
  window.addEventListener("popstate", () => switchPage(location.hash.slice(1), false));
  window.addEventListener("hashchange", () => switchPage(location.hash.slice(1), false));

  async function initialize() {
    try {
      const [scenario, sequenceResult] = await Promise.all([api("/api/scenario"), loadSequences()]);
      state.scenario = scenario;
      state.timezone = scenario.timezone || "Asia/Kolkata";
      renderScenario();
      await loadRunsAndInitialize();
      await refreshAgentStatus();
    } catch (error) {
      setConnection(false, "LOCAL API UNAVAILABLE");
      setScopeFeedback("error", `Could not load the project data: ${error.message}`);
      toast(`Could not load local project data: ${error.message}`);
    }
    const poll = async () => {
      try { await refresh(); }
      catch { setConnection(false, "RECONNECTING TO LOCAL API"); }
      state.timer = setTimeout(poll, state.running ? 1200 : 5000);
    };
    state.timer = setTimeout(poll, 1400);
  }
  initialize();
})();
