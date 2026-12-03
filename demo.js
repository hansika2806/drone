(() => {
  "use strict";

  const STORAGE_KEY = "skyward-browser-demo-v1";
  const PAGE_NAMES = { overview: "OVERVIEW", replay: "REPLAY", map: "ZONE MAP", frames: "FRAME INDEX", alerts: "ALERT LOG", evaluation: "EVALUATION", analyst: "ASK ANALYST", runs: "RUN HISTORY" };
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const state = {
    scenario: null, rules: null, map: null, evaluationExample: null, runs: [], activeRunId: "", page: "overview", selectedFrameId: null,
    frameOffset: 0, framePageSize: 50, localFiles: [], localAssets: new Map(), audits: [], evaluation: null, evaluationInput: null,
    evaluationLabel: "", processing: false, conversation: [], searchResults: [],
  };
  const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

  function formatTime(value, options = {}) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", ...options }).format(date);
  }
  function fmtCount(value) { return new Intl.NumberFormat("en-IN").format(Number(value) || 0); }
  function fmtPercent(value) { return Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : "—"; }
  function makeId(prefix = "run") { return `${prefix}-${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`; }
  function toast(message) {
    const node = $("#toast");
    node.textContent = message;
    node.classList.add("show");
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => node.classList.remove("show"), 3200);
  }
  function setFeedback(message, kind = "ready") {
    const node = $("#scope-feedback");
    node.textContent = message;
    node.dataset.kind = kind;
  }
  function audit(type, details = {}) {
    state.audits.unshift({ id: makeId("audit"), time: new Date().toISOString(), type, details });
    state.audits = state.audits.slice(0, 150);
    saveState();
  }
  function loadState() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
      state.runs = Array.isArray(saved.runs) ? saved.runs.filter((run) => run && run.mode === "text_fixture").map((run) => ({ ...run, status: run.status === "running" ? "interrupted" : run.status })) : [];
      state.audits = Array.isArray(saved.audits) ? saved.audits.slice(0, 150) : [];
      state.activeRunId = state.runs[0]?.run_id || "";
    } catch {
      state.runs = [];
      state.audits = [];
    }
  }
  function saveState() {
    try {
      // Imported image runs are deliberately session-only; their object URLs cannot survive reload.
      const persistentRuns = state.runs.filter((run) => run.mode === "text_fixture").slice(0, 25);
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ runs: persistentRuns, audits: state.audits.slice(0, 150) }));
    } catch { /* The current tab remains usable if storage is unavailable or full. */ }
  }
  async function loadJson(path) {
    const response = await fetch(path, { cache: "no-store" });
    if (!response.ok) throw new Error(`Could not load ${path} (${response.status}). Start a static web server in the browser-demo folder.`);
    return response.json();
  }
  const allRuns = () => state.runs.slice().sort((a, b) => b.started_at.localeCompare(a.started_at));
  const selectedRun = () => state.runs.find((run) => run.run_id === state.activeRunId) || null;
  function scopedRuns() { return state.activeRunId === "__all__" ? allRuns() : selectedRun() ? [selectedRun()] : []; }
  function scopedFrames() { return scopedRuns().flatMap((run) => run.frames).sort((a, b) => b.timestamp.localeCompare(a.timestamp) || b.source_frame - a.source_frame); }
  function scopedAlerts() { return scopedRuns().flatMap((run) => run.alerts); }
  function scopedEvents() { return scopedRuns().flatMap((run) => run.events); }
  function scopedObjects() { return scopedFrames().flatMap((frame) => frame.objects.map((obj) => ({ ...obj, frame_id: frame.frame_id, source_frame: frame.source_frame, timestamp: frame.timestamp, run_id: frame.run_id }))); }
  function findFrame(frameId) { return state.runs.flatMap((run) => run.frames).find((frame) => String(frame.frame_id) === String(frameId)) || null; }
  function runForFrame(frame) { return frame ? state.runs.find((run) => run.run_id === frame.run_id) : null; }

  function localParts(timestamp) {
    const date = new Date(timestamp);
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(date).map((p) => [p.type, p.value]));
    return { day: `${parts.year}-${parts.month}-${parts.day}`, hour: Number(parts.hour), minute: Number(parts.minute), clock: `${parts.hour}:${parts.minute}` };
  }
  function normalizeZone(value) {
    if (!value) return null;
    const normalized = String(value).trim().toLowerCase().replace(/\s+/g, " ");
    if (normalized.includes("gate")) return "main gate";
    if (normalized.includes("garage")) return "garage";
    if (normalized.includes("perimeter")) return "perimeter";
    if (normalized.includes("loading bay") || normalized.includes("loading dock")) return "loading dock";
    return normalized;
  }
  function observeFixtureRecord(record, frameId, context) {
    const events = [];
    const alerts = [];
    const seen = new Set();
    const time = new Date(record.time || record.timestamp);
    const parts = localParts(time);
    const night = parts.hour >= 22 || parts.hour < 6;
    const day = parts.day;
    const telemetry = record.telemetry || {};
    const explicitClear = new Set((record.clear_zones || []).map(normalizeZone));
    for (const entityInput of Array.isArray(record.entities) ? record.entities : []) {
      const entity = { ...entityInput, label: String(entityInput.label || "unknown").toLowerCase(), zone: normalizeZone(entityInput.zone || telemetry.zone) };
      if (seen.has(entity.id)) continue;
      seen.add(entity.id);
      // The source fixture includes explicit zones; a missing zone cannot create a property event.
      if (!entity.zone) continue;
      let prior = context.entities.get(entity.id);
      const newEntry = !prior || !prior.active;
      const reentered = Boolean(prior && !prior.active);
      if (prior?.active) {
        const gapSeconds = (time - new Date(prior.last_seen)) / 1000;
        if (gapSeconds > Number(state.rules.reentry_absence_seconds)) {
          const gapMinutes = Math.max(1, Math.floor(gapSeconds / 60));
          events.push({ kind: "observation_gap", entity_id: entity.id, zone: prior.zone, sentence: `${entity.name} was observed again after a ${gapMinutes}-minute gap. No explicit clear-zone record confirmed when it left.`, frame_id: frameId });
          prior.first_seen = time.toISOString();
          prior.alerted_rules = [];
          prior.last_stayed_event = null;
        } else if (entity.zone !== prior.zone) {
          events.push({ kind: "moved", entity_id: entity.id, zone: entity.zone, sentence: `${entity.name} moved to ${entity.zone}, ${parts.clock}.`, frame_id: frameId });
          prior.first_seen = time.toISOString();
          prior.alerted_rules = [];
          prior.last_stayed_event = null;
        } else if (gapSeconds > Number(state.rules.tracking_gap_seconds)) {
          prior.first_seen = time.toISOString();
          prior.alerted_rules = [];
          prior.last_stayed_event = null;
        }
      }
      if (newEntry) {
        events.push({ kind: reentered ? "reentered" : "appeared", entity_id: entity.id, zone: entity.zone, sentence: reentered ? `${entity.name} returned to ${entity.zone}, ${parts.clock}.` : `${entity.name} appeared at ${entity.zone}, ${parts.clock}.`, frame_id: frameId });
        prior = { entity_id: entity.id, label: entity.label, name: entity.name, zone: entity.zone, first_seen: time.toISOString(), last_seen: time.toISOString(), entries: 1, active: true, alerted_rules: [], last_stayed_event: null };
        context.entities.set(entity.id, prior);
      } else if (prior) {
        prior.active = true;
        prior.last_seen = time.toISOString();
        prior.zone = entity.zone;
        prior.name = entity.name;
      }
      if (!prior) continue;
      const dwellSeconds = Math.max(0, (time - new Date(prior.first_seen)) / 1000);
      const stayInterval = Number(state.rules.stayed_event_seconds);
      if (dwellSeconds >= stayInterval && (!prior.last_stayed_event || (time - new Date(prior.last_stayed_event)) / 1000 >= stayInterval)) {
        const minutes = Math.max(1, Math.floor(dwellSeconds / 60));
        events.push({ kind: "stayed", entity_id: entity.id, zone: entity.zone, sentence: `${entity.name} stayed at ${entity.zone} for about ${minutes} minute(s), ${parts.clock}.`, frame_id: frameId });
        prior.last_stayed_event = time.toISOString();
      }
      if (entity.label === "person" && entity.zone === "main gate" && night && dwellSeconds >= Number(state.rules.loiter_seconds) && !prior.alerted_rules.includes("night_gate_loitering")) {
        prior.alerted_rules.push("night_gate_loitering");
        alerts.push({ rule: "night_gate_loitering", severity: "high", entity_id: entity.id, zone: entity.zone, sentence: `Person loitering at main gate, ${parts.clock}.`, frame_id: frameId });
      }
      const restricted = (state.rules.restricted_zones || []).map(normalizeZone);
      if (["person", "truck", "car", "van", "vehicle"].includes(entity.label) && restricted.includes(entity.zone) && night && !prior.alerted_rules.includes("restricted_zone_at_night")) {
        prior.alerted_rules.push("restricted_zone_at_night");
        alerts.push({ rule: "restricted_zone_at_night", severity: "high", entity_id: entity.id, zone: entity.zone, sentence: `${entity.name} entered the restricted ${entity.zone} zone at night, ${parts.clock}.`, frame_id: frameId });
      }
      if (["truck", "car", "van", "vehicle"].includes(entity.label)) {
        const entryCount = context.vehicleEntriesByDay.get(day) || 0;
        const dailyVehicleEntries = entryCount + (newEntry ? 1 : 0);
        if (newEntry) context.vehicleEntriesByDay.set(day, dailyVehicleEntries);
        if (dailyVehicleEntries > Number(state.rules.vehicle_entry_limit) && !context.vehicleLimitAlertedDays.has(day)) {
          context.vehicleLimitAlertedDays.add(day);
          alerts.push({ rule: "vehicle_entry_limit", severity: "info", entity_id: entity.id, zone: entity.zone, sentence: `Daily vehicle entries exceeded ${state.rules.vehicle_entry_limit} at ${entity.zone}, ${parts.clock}.`, frame_id: frameId });
        }
      }
      if (["smoke", "fire"].includes(entity.label)) {
        const key = `smoke_fire:${day}:${entity.zone}`;
        if (!prior.alerted_rules.includes(key)) {
          prior.alerted_rules.push(key);
          alerts.push({ rule: "smoke_or_fire", severity: "critical", entity_id: entity.id, zone: entity.zone, sentence: `Possible ${entity.label} detected near ${entity.zone}, ${parts.clock}.`, frame_id: frameId });
        }
      }
    }
    for (const [entityId, prior] of context.entities.entries()) {
      if (seen.has(entityId) || !prior.active || !explicitClear.has(prior.zone)) continue;
      if ((time - new Date(prior.last_seen)) / 1000 >= Number(state.rules.reentry_absence_seconds)) {
        prior.active = false;
        events.push({ kind: "absence_confirmed", entity_id: entityId, zone: prior.zone, sentence: `The ${prior.zone} zone was explicitly reported clear at ${parts.clock}; ${prior.name} was last observed at ${localParts(prior.last_seen).clock}. The exact exit time is unknown.`, frame_id: frameId });
      }
    }
    const battery = Number(telemetry.battery);
    if (Number.isFinite(battery) && battery <= Number(state.rules.low_battery_percent)) {
      const key = `battery:${day}`;
      if (!context.batteryAlerted.has(key)) {
        context.batteryAlerted.add(key);
        alerts.push({ rule: "low_battery", severity: "high", entity_id: null, zone: normalizeZone(telemetry.zone), sentence: `Drone battery is low at ${battery.toFixed(0)}%, ${parts.clock}.`, frame_id: frameId });
      }
    } else if (Number.isFinite(battery) && battery >= Number(state.rules.low_battery_percent) + 5) {
      context.batteryAlerted.clear();
    }
    return { events, alerts };
  }
  function buildFixtureRun({ runId = makeId("fixture"), startedAt = new Date().toISOString(), scenarioRecords = state.scenario.records } = {}) {
    const context = { entities: new Map(), batteryAlerted: new Set(), vehicleEntriesByDay: new Map(), vehicleLimitAlertedDays: new Set() };
    const run = { run_id: runId, source_name: state.scenario.name, mode: "text_fixture", status: "complete", started_at: startedAt, source_ref: "data/scenarios/night_watch.json", rule_ref: "data/config/rules.json", frames: [], events: [], alerts: [], metadata: { source_kind: "authored project fixture", record_count: scenarioRecords.length, timezone: state.scenario.timezone, rule_settings: { ...state.rules } } };
    scenarioRecords.forEach((record, index) => {
      const frameId = `${runId}:frame:${index + 1}`;
      const result = observeFixtureRecord(record, frameId, context);
      const frame = { frame_id: frameId, run_id: runId, source_frame: index + 1, timestamp: record.time || record.timestamp, description: record.frame || record.description || "No source description", source_ref: `${run.source_ref}#records/${index}`, source_mode: "text_scenario", telemetry: { ...(record.telemetry || {}) }, telemetry_source: "authored scenario JSON", objects: (record.entities || []).map((entity) => ({ ...entity, zone: normalizeZone(entity.zone || record.telemetry?.zone) })), events: result.events, alerts: result.alerts, image: null };
      run.frames.push(frame);
      run.events.push(...result.events);
      run.alerts.push(...result.alerts);
    });
    return run;
  }

  function setActiveRun(runId, { log = true } = {}) {
    state.activeRunId = runId;
    state.frameOffset = 0;
    state.selectedFrameId = scopedFrames()[0]?.frame_id || null;
    if (log) audit("scope.changed", { run_id: runId || "__all__" });
    renderAll();
  }
  function renderRunPicker() {
    const picker = $("#run-select");
    const runs = allRuns();
    const allFrames = runs.reduce((sum, run) => sum + run.frames.length, 0);
    const selectedValue = state.activeRunId;
    picker.innerHTML = `<option value="__all__">All current runs · ${fmtCount(allFrames)} records</option>` + runs.map((run) => `<option value="${esc(run.run_id)}">${esc(run.source_name)} · ${run.mode === "text_fixture" ? "fixture" : "local images"} · ${run.frames.length} rows · ${run.run_id.slice(-6)}</option>`).join("");
    if (selectedValue && (selectedValue === "__all__" || runs.some((run) => run.run_id === selectedValue))) picker.value = selectedValue;
    else picker.value = runs[0]?.run_id || "__all__";
    state.activeRunId = picker.value;
  }
  function renderAll() {
    renderRunPicker();
    const run = selectedRun();
    const runs = scopedRuns();
    const frames = scopedFrames();
    const alerts = scopedAlerts();
    const events = scopedEvents();
    const objectCount = frames.reduce((sum, frame) => sum + frame.objects.length, 0);
    const locatedEvents = events.filter((event) => event.zone).length;
    $("#nav-alert-count").textContent = fmtCount(alerts.length);
    $("#side-source").textContent = state.activeRunId === "__all__" ? "All runs in this tab" : run?.source_name || "No saved run";
    $("#side-source-note").textContent = state.activeRunId === "__all__" ? `${runs.length} runs · ${frames.length} records` : run?.mode === "local_image_import" ? "Local file metadata only" : "Authored JSON fixture";
    $("#scope-feedback").textContent = state.activeRunId === "__all__" ? `Showing all ${runs.length} browser runs · ${frames.length} frame records · this scope is cumulative.` : run ? `Showing ${run.source_name} · ${run.run_id} · ${run.mode === "text_fixture" ? "authored project fixture" : "local image metadata"}.` : "No run selected.";
    $("#metric-frames").textContent = fmtCount(frames.length);
    $("#metric-objects").textContent = fmtCount(objectCount);
    $("#metric-events").textContent = fmtCount(locatedEvents);
    $("#metric-alerts").textContent = fmtCount(alerts.length);
    renderOverview(run, frames, events, alerts, objectCount);
    renderFrameIndex(frames);
    renderAlerts(alerts);
    renderMap(frames, events, alerts);
    renderReplay(frames);
    renderHistory();
    renderEvaluationScope();
    if (state.page === "frames" && state.selectedFrameId) renderEvidence(findFrame(state.selectedFrameId));
  }
  function renderEvaluationScope() {
    const scopeLabel = state.activeRunId === "__all__" ? `All current runs (${scopedRuns().length})` : selectedRun()?.source_name || "No selected run";
    if (!state.evaluationInput) {
      $("#evaluation-scope").textContent = "NO EVALUATION INPUT";
      $("#evaluation-scope-note").textContent = `Selected scope: ${scopeLabel}. This browser demo has no model predictions to score. The metrics remain blank until compatible prediction and annotation boxes are loaded.`;
      return;
    }
    const illustrative = state.evaluationLabel.toLowerCase().includes("illustrative");
    $("#evaluation-scope").textContent = illustrative ? "ILLUSTRATIVE ONLY" : "STANDALONE JSON INPUT";
    $("#evaluation-scope-note").textContent = illustrative
      ? `Selected scope: ${scopeLabel}. The small arithmetic example is computed from browser-demo/data/iou_example.json and is not tied to this run or any model.`
      : `Selected scope: ${scopeLabel}. The uploaded evaluation JSON is independent of the selected run; confirm that its predictions and annotations refer to the same source frames. The upload is processed in this tab and is not persisted.`;
  }
  function summaryText(run, frames, events, alerts, objectCount) {
    if (state.activeRunId === "__all__") return `${frames.length} frame records across ${scopedRuns().length} runs, with ${objectCount} entity rows, ${events.length} events and ${alerts.length} rule alerts. Counts combine runs and may include repeated observations.`;
    if (run?.mode === "local_image_import") return `${frames.length} selected image files were indexed by name and dimensions. No detector was run, so the run has no object records, events or alerts.`;
    return `${frames.length} authored scenario records yielded ${objectCount} explicit entity rows, ${events.length} zone-linked events and ${alerts.length} configured rule alerts. This validates fixture logic, not visual recognition.`;
  }
  function renderOverview(run, frames, events, alerts, objectCount) {
    const all = state.activeRunId === "__all__";
    $("#overview-run-title").textContent = all ? "All runs in this tab" : run?.source_name || "No run selected";
    $("#overview-run-status").textContent = all ? "CUMULATIVE" : run?.status?.toUpperCase() || "EMPTY";
    $("#overview-run-detail").textContent = all ? "Cumulative view across browser-saved fixture runs and any image files selected in the current tab." : run?.mode === "local_image_import" ? "Local image metadata replay · no model inference or semantic labels." : "Project-authored JSON scenario · deterministic browser reproduction of configured rule outputs.";
    $("#overview-run-provenance").innerHTML = `<div><small>SCOPE</small><b>${all ? "All browser runs" : esc(run?.mode === "local_image_import" ? "Local image files" : "Project JSON fixture")}</b></div><div><small>RUN ID</small><b>${all ? `${scopedRuns().length} run(s)` : esc(run?.run_id || "—")}</b></div><div><small>STARTED</small><b>${all ? "Multiple timestamps" : esc(formatTime(run?.started_at))}</b></div><div><small>DATA STORAGE</small><b>${run?.mode === "local_image_import" && !all ? "Current tab memory" : "This browser localStorage"}</b></div>`;
    $("#overview-run-summary").textContent = summaryText(run, frames, events, alerts, objectCount);
    const priorityAlert = alerts.slice().sort((a, b) => ({ critical: 0, high: 1, info: 2 }[a.severity] - { critical: 0, high: 1, info: 2 }[b.severity]))[0];
    const recommendation = priorityAlert ? `Review source frame ${findFrame(priorityAlert.frame_id)?.source_frame ?? "?"}: ${priorityAlert.sentence}` : "No stored rule alert in this scope. Review the frame index if you need to inspect the source records.";
    $("#overview-run-recommendation").textContent = recommendation;
    $("#zone-list").innerHTML = (state.scenario?.zones || []).map((zone) => `<span class="zone-pill">${esc(zone)}</span>`).join("") || `<span class="muted-copy">No configured zones.</span>`;
    const latest = frames[0] || null;
    $("#overview-latest-time").textContent = latest ? formatTime(latest.timestamp) : "NO FRAME";
    $("#overview-latest").innerHTML = latest ? `<div class="latest-summary-top"><span>FRAME ${latest.source_frame}</span><span>${esc(latest.source_mode === "text_scenario" ? "AUTHORED SCENARIO" : "LOCAL IMAGE")}</span></div><h3>${esc(latest.description)}</h3><p>${latest.objects.length ? `${latest.objects.length} structured fixture entity row(s)` : "No entity rows stored; this is not evidence that the image is empty."}</p><button class="text-link" data-frame-id="${esc(latest.frame_id)}" type="button">Inspect this record →</button>` : `<span>▤</span><b>No indexed frame records</b><small>Start the authored scenario or index local images.</small>`;
    $("#recent-frame-scope").textContent = `${frames.length} records in current scope`;
    $("#recent-frame-list").innerHTML = frames.length ? frames.slice(0, 6).map(frameRowHtml).join("") : `<div class="empty-state compact"><span>▤</span><b>No frame records</b><small>Run a source through Replay.</small></div>`;
    $("#alert-count-pill").textContent = fmtCount(alerts.length);
    $("#recent-alert-list").innerHTML = alerts.length ? alerts.slice(0, 3).map(alertHtml).join("") : `<div class="alert-empty">No rule output in this scope. Local image imports do not generate alerts in the browser demo.</div>`;
  }
  function frameRowHtml(frame) {
    const zone = frame.objects.find((obj) => obj.zone)?.zone || frame.telemetry?.zone || "NO ZONE";
    const run = runForFrame(frame);
    return `<button class="frame-row ${state.selectedFrameId === frame.frame_id ? "selected" : ""}" data-frame-id="${esc(frame.frame_id)}" type="button"><span class="frame-number">${String(frame.source_frame).padStart(2, "0")}</span><span><b>${esc(frame.description)}</b><small>${esc(formatTime(frame.timestamp))} · ${esc(run?.source_name || "run")} · ${frame.objects.length} entity row(s)</small></span><span class="frame-zone">${esc(zone)}</span></button>`;
  }
  function alertHtml(alert) {
    const frame = findFrame(alert.frame_id);
    return `<article class="alert-row alert-${esc(alert.severity)}"><div class="alert-meta"><span>${esc(alert.severity.toUpperCase())}</span><time>${esc(formatTime(frame?.timestamp))}</time></div><p>${esc(alert.sentence)}</p><small>${esc(alert.zone || "NO ZONE")} · ${esc(alert.rule)} · <button class="inline-link" data-frame-id="${esc(alert.frame_id)}" type="button">frame ${esc(frame?.source_frame ?? "?")}</button></small></article>`;
  }
  function renderFrameIndex(frames = scopedFrames()) {
    const total = frames.length;
    const pages = Math.max(1, Math.ceil(total / state.framePageSize));
    state.frameOffset = Math.min(state.frameOffset, (pages - 1) * state.framePageSize);
    const pageRows = frames.slice(state.frameOffset, state.frameOffset + state.framePageSize);
    $("#frame-list-heading").textContent = state.activeRunId === "__all__" ? "All runs in this tab" : selectedRun()?.source_name || "Current run";
    $("#frame-total").textContent = `${fmtCount(total)} rows`;
    $("#frame-page-label").textContent = `Page ${Math.floor(state.frameOffset / state.framePageSize) + 1} of ${pages}`;
    $("#frame-page-prev").disabled = state.frameOffset <= 0;
    $("#frame-page-next").disabled = state.frameOffset + state.framePageSize >= total;
    $("#all-frame-list").innerHTML = pageRows.length ? pageRows.map(frameRowHtml).join("") : `<div class="empty-state compact"><span>▤</span><b>No indexed frame rows</b><small>Use Replay to process the fixture or index local images.</small></div>`;
    $("#search-scope").textContent = state.activeRunId === "__all__" ? "ALL RUNS" : "SELECTED RUN";
    $("#search-scope-note").textContent = state.activeRunId === "__all__" ? "Search spans all browser-saved runs. Switch to a single run to narrow results." : `Search scope: ${selectedRun()?.source_name || "current run"}. Searches are performed against stored frame text, entities, alerts and events.`;
    if (!state.selectedFrameId || !findFrame(state.selectedFrameId)) state.selectedFrameId = frames[0]?.frame_id || null;
  }
  function renderEvidence(frame) {
    const target = $("#frame-evidence");
    if (!frame) {
      $("#evidence-heading").textContent = "Choose a frame";
      $("#evidence-source-kind").textContent = "NO SELECTION";
      target.className = "frame-evidence empty-state compact";
      target.innerHTML = `<span>◉</span><b>No frame selected</b><small>Select a row from the current scope.</small>`;
      return;
    }
    const run = runForFrame(frame);
    $("#evidence-heading").textContent = `Frame ${frame.source_frame} · ${frame.source_mode === "text_scenario" ? "authored scenario" : "local image import"}`;
    $("#evidence-source-kind").textContent = frame.source_mode === "text_scenario" ? "JSON FIXTURE" : "LOCAL FILE";
    target.className = "frame-evidence";
    const imageUrl = state.localAssets.get(frame.frame_id);
    const media = imageUrl ? `<div class="frame-canvas-wrap"><img src="${esc(imageUrl)}" alt="${esc(frame.source_ref)}"></div><div class="frame-canvas-caption"><span>USER-SELECTED SOURCE IMAGE</span><span>No overlays · no model inference</span></div>` : `<div class="frame-canvas-wrap fixture-map-frame"><canvas id="fixture-scene" width="1000" height="680" aria-label="Illustrative schematic generated from scenario zone fields"></canvas></div><div class="frame-canvas-caption"><span>GENERATED FROM EXPLICIT FIXTURE FIELDS</span><span>Illustration only · not source footage</span></div>`;
    const entities = frame.objects.length ? frame.objects.map((object) => `<span class="object-chip">${esc(object.name || object.label)} · ${esc(object.zone || "no zone")}</span>`).join("") : `<p>No structured entity rows. This does not mean an imported image contains no objects.</p>`;
    const telemetry = Object.keys(frame.telemetry || {}).length ? Object.entries(frame.telemetry).map(([key, value]) => `<div><small>${esc(key)}</small><b>${esc(value)}</b></div>`).join("") : `<div><small>TELEMETRY</small><b>Unavailable</b></div>`;
    const imageMeta = frame.image ? `<div><small>IMAGE SIZE</small><b>${esc(frame.image.width || "?")} × ${esc(frame.image.height || "?")} px</b></div><div><small>FILE SIZE · MIME</small><b>${esc(fmtCount(frame.image.bytes))} bytes · ${esc(frame.image.mime)}</b></div><div><small>SEQUENCE POSITION</small><b>${esc(frame.source_ordinal)} of ${esc(run?.metadata?.source_image_count)}</b></div>` : "";
    const alertRows = frame.alerts.length ? frame.alerts.map((alert) => `<p><span class="fixture-label">${esc(alert.severity)}</span> ${esc(alert.sentence)}</p>`).join("") : `<p>No alert rule fired for this record.</p>`;
    target.innerHTML = `${media}<div class="frame-evidence-header"><span>FRAME ${frame.source_frame} · ${esc(formatTime(frame.timestamp))}</span><span>${esc(run?.run_id || "")}</span></div><h3>${esc(frame.description)}</h3><div class="evidence-kv"><div><small>SOURCE REFERENCE</small><b>${esc(frame.source_ref)}</b></div><div><small>RUN</small><b>${esc(run?.source_name || "")}</b></div><div><small>SOURCE TYPE</small><b>${esc(frame.source_mode === "text_scenario" ? "Authored text fixture" : "Local image file")}</b></div><div><small>TIME SEMANTICS</small><b>${frame.source_mode === "text_scenario" ? "Authored scenario timestamp" : "File modified time; not capture time"}</b></div>${imageMeta}</div><section class="evidence-block"><h3>Structured entity rows · ${frame.objects.length}</h3>${entities}</section><section class="evidence-block"><h3>Telemetry fields · source: ${esc(frame.telemetry_source || "unavailable")}</h3><div class="evidence-kv">${telemetry}</div><p>Authored fixture telemetry is simulated input, not a flight-controller feed.</p></section><section class="evidence-block"><h3>Rule outputs · ${frame.alerts.length} alert(s)</h3>${alertRows}</section>`;
    if (!imageUrl) drawFixtureScene($("#fixture-scene"), frame);
  }
  function drawFixtureScene(canvas, frame) {
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const map = state.map;
    const [minX, minY, maxX, maxY] = map.view_box;
    ctx.fillStyle = "#edf0e5"; ctx.fillRect(minX, minY, maxX, maxY);
    ctx.fillStyle = "rgba(35,70,48,.12)";
    for (let x = minX + 8; x < maxX; x += 24) for (let y = minY + 8; y < maxY; y += 24) ctx.fillRect(x, y, 2, 2);
    for (const feature of map.features || []) {
      const points = feature.points || [];
      if (!points.length) continue;
      ctx.beginPath(); ctx.moveTo(points[0][0], points[0][1]);
      for (const point of points.slice(1)) ctx.lineTo(point[0], point[1]);
      if (feature.kind === "boundary") { ctx.closePath(); ctx.strokeStyle = "#1d5b3d"; ctx.lineWidth = 5; ctx.setLineDash([12, 8]); ctx.stroke(); ctx.setLineDash([]); }
      if (feature.kind === "road") { ctx.strokeStyle = "#d1cbb7"; ctx.lineWidth = 28; ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.stroke(); }
    }
    for (const structure of map.structures || []) {
      ctx.beginPath(); structure.polygon.forEach((point, index) => index ? ctx.lineTo(point[0], point[1]) : ctx.moveTo(point[0], point[1])); ctx.closePath();
      ctx.fillStyle = "#e4d5b7"; ctx.fill(); ctx.strokeStyle = "#29372d"; ctx.lineWidth = 3; ctx.stroke();
      ctx.fillStyle = "#526451"; ctx.font = "13px monospace"; ctx.fillText(structure.name, structure.polygon[0][0], structure.polygon[0][1] - 8);
    }
    for (const zone of map.zones || []) {
      if (zone.polygon) { ctx.beginPath(); zone.polygon.forEach((point, index) => index ? ctx.lineTo(point[0], point[1]) : ctx.moveTo(point[0], point[1])); ctx.closePath(); ctx.fillStyle = "rgba(242,202,36,.24)"; ctx.fill(); ctx.strokeStyle = "#9b7e13"; ctx.lineWidth = 2; ctx.stroke(); }
      if (zone.label_anchor) { ctx.fillStyle = "#294a36"; ctx.font = "bold 13px monospace"; ctx.fillText(zone.name.toUpperCase(), zone.label_anchor[0], zone.label_anchor[1]); }
    }
    const zoneOffsets = new Map();
    for (const object of frame.objects) {
      const zone = map.zones.find((item) => normalizeZone(item.id) === normalizeZone(object.zone));
      const anchor = zone?.activity_anchor || [500, 450];
      const offset = zoneOffsets.get(object.zone) || 0; zoneOffsets.set(object.zone, offset + 26);
      const x = anchor[0] + offset, y = anchor[1] + offset * .25;
      if (object.label === "person") { ctx.fillStyle = "#1d5b3d"; ctx.beginPath(); ctx.arc(x, y, 10, 0, Math.PI * 2); ctx.fill(); ctx.fillRect(x - 6, y + 8, 12, 25); }
      else if (["truck", "car", "vehicle"].includes(object.label)) { ctx.fillStyle = "#e36c39"; ctx.fillRect(x - 26, y - 13, 52, 26); ctx.strokeStyle = "#29372d"; ctx.strokeRect(x - 26, y - 13, 52, 26); }
      else if (["smoke", "fire"].includes(object.label)) { ctx.fillStyle = object.label === "fire" ? "#e36c39" : "#89938a"; for (let i = 0; i < 4; i++) { ctx.beginPath(); ctx.arc(x + i * 12, y - (i % 2) * 8, 11, 0, Math.PI * 2); ctx.fill(); } }
    }
    ctx.fillStyle = "#173f2d"; ctx.font = "bold 14px monospace"; ctx.fillText("SCHEMATIC FROM CONFIG · NO SCALE", 18, maxY - 16);
    ctx.fillStyle = "#29372d"; ctx.font = "13px monospace"; ctx.fillText(`RECORD ${frame.source_frame} · ${frame.objects.length} explicit entity row(s)`, 18, minY + 22);
  }
  function renderAlerts(alerts = scopedAlerts()) {
    $("#alert-page-total").textContent = fmtCount(alerts.length);
    $("#all-alerts").innerHTML = alerts.length ? alerts.map(alertHtml).join("") : `<div class="alert-empty">No configured rule fired in the current scope. This is a valid result. Imported images in this front-end demo do not generate alerts.</div>`;
  }
  function pointsPath(points) { return (points || []).map((point, index) => `${index ? "L" : "M"}${point[0]},${point[1]}`).join(" "); }
  function renderMap(frames = scopedFrames(), events = scopedEvents(), alerts = scopedAlerts()) {
    const map = state.map;
    if (!map) return;
    $("#site-map-title").textContent = map.title;
    $("#site-map-note").textContent = map.source_note;
    const counts = new Map((state.scenario.zones || []).map((zone) => [normalizeZone(zone), { rows: 0, events: 0, alerts: 0 }]));
    for (const frame of frames) for (const object of frame.objects) { const zone = normalizeZone(object.zone); if (zone && counts.has(zone)) counts.get(zone).rows++; }
    for (const event of events) { const zone = normalizeZone(event.zone); if (zone && counts.has(zone)) counts.get(zone).events++; }
    for (const alert of alerts) { const zone = normalizeZone(alert.zone); if (zone && counts.has(zone)) counts.get(zone).alerts++; }
    const [minX, minY, maxX, maxY] = map.view_box;
    const features = (map.features || []).map((feature) => {
      const points = feature.points || [];
      if (feature.kind === "boundary") return `<path class="schematic-boundary" d="${pointsPath(points)}"/>`;
      if (feature.kind === "road") return `<path class="schematic-road" d="${pointsPath(points)}"/>`;
      return "";
    }).join("");
    const zones = (map.zones || []).map((zone) => {
      const cls = `zone-${esc(zone.kind)}`;
      let shape = "";
      if (zone.rings) shape = `<path class="schematic-zone ${cls}" fill-rule="evenodd" d="${zone.rings.map((ring) => `${pointsPath(ring)} Z`).join(" ")}"/>`;
      if (zone.polygon) shape = `<polygon class="schematic-zone ${cls}" points="${zone.polygon.map((point) => point.join(",")).join(" ")}"/>`;
      const anchor = zone.label_anchor || [0, 0], activity = zone.activity_anchor || anchor;
      const count = counts.get(normalizeZone(zone.id)) || { rows: 0, events: 0, alerts: 0 };
      const active = count.rows + count.events + count.alerts > 0;
      return `${shape}<text class="schematic-zone-label" x="${anchor[0]}" y="${anchor[1]}">${esc(zone.name.toUpperCase())}</text>${active ? `<circle class="marker-activity" cx="${activity[0]}" cy="${activity[1]}" r="12"/><text class="schematic-marker-count" x="${activity[0]}" y="${activity[1] + 4}">${count.rows + count.events + count.alerts}</text>` : ""}`;
    }).join("");
    const structures = (map.structures || []).map((structure) => `<polygon class="schematic-structure" points="${structure.polygon.map((point) => point.join(",")).join(" ")}"/><text class="schematic-structure-label" x="${structure.polygon.reduce((s, p) => s + p[0], 0) / structure.polygon.length}" y="${structure.polygon.reduce((s, p) => s + p[1], 0) / structure.polygon.length}">${esc(structure.name)}</text>`).join("");
    $("#site-map-canvas").innerHTML = `<svg class="site-map-svg" viewBox="${minX} ${minY} ${maxX - minX} ${maxY - minY}" role="img" aria-label="Illustrative, non-geographic zone diagram"> <rect class="schematic-ground" x="0" y="0" width="1000" height="680"/>${features}${zones}${structures}<text class="schematic-north" x="900" y="110">N ↑</text></svg>`;
    const total = [...counts.values()].reduce((sum, value) => sum + value.rows + value.events + value.alerts, 0);
    $("#map-activity-count").textContent = `${fmtCount(total)} linked rows`;
    $("#map-activity-list").innerHTML = [...counts.entries()].map(([zone, count]) => `<div class="zone-count-row"><b>${esc(zone)}</b><small>${count.rows} entity rows · ${count.events} events · ${count.alerts} alerts</small></div>`).join("");
  }
  function renderReplay(frames = scopedFrames()) {
    $("#replay-timeline-heading").textContent = selectedRun() ? `${selectedRun().source_name} · ${frames.length} records` : `${frames.length} records in current scope`;
    $("#replay-timeline-note").textContent = state.activeRunId === "__all__" ? "All visible records, ordered by timestamp. Use the run selector to isolate one input." : selectedRun()?.mode === "local_image_import" ? "File name and filesystem modification time are shown; the latter is not the camera capture time." : "Each row references the exact source record in the authored scenario JSON. Times are source fixture timestamps.";
    $("#replay-timeline-list").innerHTML = frames.length ? frames.slice(0, 20).map((frame) => `<button class="replay-timeline-row" data-frame-id="${esc(frame.frame_id)}" type="button"><span class="timeline-sample">${String(frame.source_frame).padStart(2, "0")}</span><span class="timeline-frame"><b>${esc(frame.description)}</b><small>${esc(formatTime(frame.timestamp))} · ${esc(frame.source_ref)}</small></span><span class="timeline-telemetry">${frame.telemetry?.battery != null ? `Battery ${esc(frame.telemetry.battery)}% · ` : ""}${frame.objects.length} entity row(s) · ${frame.alerts.length} alert(s)</span></button>`).join("") : `<div class="empty-state compact"><span>◷</span><b>No records in this scope</b><small>Start the fixture or index local images.</small></div>`;
  }
  function renderHistory() {
    const runs = allRuns();
    $("#run-history-list").innerHTML = runs.length ? runs.map((run) => `<button class="run-row ${run.run_id === state.activeRunId ? "selected" : ""}" data-run-id="${esc(run.run_id)}" type="button"><span class="run-row-icon">${run.mode === "text_fixture" ? "▤" : "◉"}</span><span class="run-row-body"><b>${esc(run.source_name)}</b><small>${esc(run.mode)} · ${esc(run.status)} · ${esc(formatTime(run.started_at))}</small><small>${run.frames.length} frames · ${run.frames.reduce((s, frame) => s + frame.objects.length, 0)} entity rows · ${run.alerts.length} alerts</small></span><span class="run-row-id">${esc(run.run_id.slice(-8))}</span></button>`).join("") : `<div class="empty-state compact"><span>◷</span><b>No saved runs</b><small>Start the project fixture from Replay.</small></div>`;
    const auditRows = state.audits.slice(0, 40);
    $("#audit-count").textContent = `${auditRows.length} events`;
    $("#audit-list").innerHTML = auditRows.length ? auditRows.map((row) => `<article class="audit-row"><div><b><span class="audit-kind">${esc(row.type)}</span></b><time>${esc(formatTime(row.time, { second: "2-digit" }))}</time></div><pre>${esc(JSON.stringify(row.details, null, 2))}</pre></article>`).join("") : `<div class="empty-state compact"><span>◷</span><b>No browser actions yet</b><small>Queries and scope changes appear here.</small></div>`;
  }

  async function runFixture() {
    if (state.processing) return;
    const runId = makeId("fixture");
    const run = { run_id: runId, source_name: state.scenario.name, mode: "text_fixture", status: "running", started_at: new Date().toISOString(), source_ref: "data/night_watch.json", rule_ref: "data/rules.json", frames: [], events: [], alerts: [], metadata: { source_kind: "authored project fixture", record_count: state.scenario.records.length, timezone: state.scenario.timezone, rule_settings: { ...state.rules } } };
    const records = state.scenario.records.map((record, index) => ({ frame_id: `${runId}:frame:${index + 1}`, run_id: runId, source_frame: index + 1, timestamp: record.time || record.timestamp, description: record.frame || record.description || "No source description", source_ref: `${run.source_ref}#records/${index}`, source_mode: "text_scenario", telemetry: { ...(record.telemetry || {}) }, telemetry_source: "authored scenario JSON", objects: (record.entities || []).map((entity) => ({ ...entity, zone: normalizeZone(entity.zone || record.telemetry?.zone) })), events: [], alerts: [], image: null }));
    state.runs.unshift(run);
    state.activeRunId = run.run_id;
    state.selectedFrameId = null;
    state.processing = true;
    const button = $("#scenario-run-button");
    button.disabled = true;
    const status = $("#scenario-run-status");
    status.dataset.kind = "active";
    status.innerHTML = `Processing authored records in the browser…<div class="progress-track"><span id="fixture-progress"></span></div><small id="fixture-progress-label">0 / ${state.scenario.records.length} source records</small>`;
    audit("fixture.run.started", { run_id: run.run_id, source: run.source_ref, expected_records: state.scenario.records.length });
    renderAll();
    const context = { entities: new Map(), batteryAlerted: new Set(), vehicleEntriesByDay: new Map(), vehicleLimitAlertedDays: new Set() };
    for (let index = 0; index < state.scenario.records.length; index++) {
      await new Promise((resolve) => setTimeout(resolve, 115));
      const record = state.scenario.records[index];
      const frameId = `${run.run_id}:frame:${index + 1}`;
      const result = observeFixtureRecord(record, frameId, context);
      const frame = { ...records[index], events: result.events, alerts: result.alerts };
      run.frames.push(frame); run.events.push(...result.events); run.alerts.push(...result.alerts);
      saveState();
      const progress = $("#fixture-progress");
      if (progress) progress.style.width = `${((index + 1) / state.scenario.records.length) * 100}%`;
      const label = $("#fixture-progress-label");
      if (label) label.textContent = `${index + 1} / ${state.scenario.records.length} source records`;
      renderAll();
    }
    run.status = "complete";
    state.processing = false;
    button.disabled = false;
    status.dataset.kind = "ready";
    status.textContent = `Completed from ${run.source_ref} · ${run.frames.length} records · ${run.events.length} events · ${run.alerts.length} configured alerts.`;
    audit("fixture.run.completed", { run_id: run.run_id, frames: run.frames.length, entity_rows: run.frames.reduce((sum, frame) => sum + frame.objects.length, 0), events: run.events.length, alerts: run.alerts.length });
    saveState(); renderAll(); toast("Fixture replay completed. Results are scoped to the new run.");
  }

  function naturalSampleIndices(length, step) {
    if (!length) return [];
    const n = Math.max(1, Math.min(300, Number.parseInt(step, 10) || 1));
    const indices = [];
    for (let i = 0; i < length; i += n) indices.push(i);
    if (indices[indices.length - 1] !== length - 1) indices.push(length - 1);
    return indices;
  }
  function loadLocalSelection(fileList) {
    const retained = new Set(state.localAssets.values());
    for (const prior of state.localFiles) if (!retained.has(prior.url)) URL.revokeObjectURL(prior.url);
    const files = [...fileList].filter((file) => /^image\/(jpeg|png)$/.test(file.type) || /\.(jpe?g|png)$/i.test(file.name)).sort((a, b) => collator.compare(a.name, b.name));
    state.localFiles = files.map((file, index) => {
      const numberInName = file.name.match(/(\d+)(?=\.[^.]+$)/)?.[1];
      return { file, sourceIndex: index + 1, sourceFrame: numberInName ? Number.parseInt(numberInName, 10) : index + 1, url: URL.createObjectURL(file) };
    });
    updateLocalPlan();
    const preview = $("#local-image-preview");
    if (!files.length) { preview.hidden = true; $("#index-local-images").disabled = true; return; }
    const first = state.localFiles[0];
    preview.hidden = false;
    preview.innerHTML = `<img src="${esc(first.url)}" alt="Selected first image"><span><b>${esc(first.file.name)}</b><small>${files.length} local file(s) · sorted naturally · not uploaded</small></span>`;
    $("#index-local-images").disabled = false;
    audit("local_images.selected", { count: files.length });
    renderHistory();
  }
  function updateLocalPlan() {
    const step = Math.max(1, Math.min(300, Number.parseInt($("#local-frame-step").value, 10) || 1));
    $("#local-frame-step").value = String(step);
    const indices = naturalSampleIndices(state.localFiles.length, step);
    $("#local-sample-plan").textContent = state.localFiles.length ? `${state.localFiles.length} selected source image(s) → ${indices.length} samples (every ${step}; final source image included when needed).` : "Choose files to preview the planned sample count.";
  }
  function readImageSize(url) {
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => resolve({ width: img.naturalWidth, height: img.naturalHeight });
      img.onerror = () => resolve({ width: null, height: null });
      img.src = url;
    });
  }
  async function indexLocalImages() {
    if (!state.localFiles.length || state.processing) return;
    const step = Number($("#local-frame-step").value) || 1;
    const indices = naturalSampleIndices(state.localFiles.length, step);
    const runId = makeId("local");
    const run = { run_id: runId, source_name: `Local image set · ${state.localFiles.length} files`, mode: "local_image_import", status: "running", started_at: new Date().toISOString(), source_ref: "Files selected in this browser tab", frames: [], events: [], alerts: [], metadata: { frame_step: step, source_image_count: state.localFiles.length, sampled_count: indices.length, inference: false, persistence: "tab memory only" } };
    state.runs.unshift(run); state.activeRunId = runId; state.selectedFrameId = null; state.processing = true;
    const button = $("#index-local-images"); button.disabled = true;
    const status = $("#local-index-status"); status.dataset.kind = "active"; status.textContent = `Reading image metadata locally… 0 / ${indices.length}`;
    audit("local_images.index.started", { run_id: runId, source_files: state.localFiles.length, sampled_files: indices.length, frame_step: step, network_upload: false });
    renderAll();
    for (let i = 0; i < indices.length; i++) {
      const sourceIndex = indices[i];
      const entry = state.localFiles[sourceIndex];
      const dimensions = await readImageSize(entry.url);
      const frameId = `${runId}:frame:${sourceIndex + 1}`;
      state.localAssets.set(frameId, entry.url);
      const timestamp = new Date(entry.file.lastModified || Date.now()).toISOString();
      run.frames.push({ frame_id: frameId, run_id: runId, source_frame: entry.sourceFrame, source_ordinal: sourceIndex + 1, timestamp, description: `Imported image ${entry.file.name} (${dimensions.width || "?"}×${dimensions.height || "?"}); no model inference executed.`, source_ref: entry.file.name, source_mode: "local_image_import", telemetry: {}, telemetry_source: null, objects: [], events: [], alerts: [], image: { width: dimensions.width, height: dimensions.height, bytes: entry.file.size, mime: entry.file.type || "unknown" } });
      status.textContent = `Reading image metadata locally… ${i + 1} / ${indices.length}`;
      renderAll();
    }
    run.frames.sort((a, b) => a.source_frame - b.source_frame);
    run.status = "complete"; state.processing = false; button.disabled = false;
    status.dataset.kind = "ready"; status.textContent = `${run.frames.length} of ${state.localFiles.length} images indexed in this tab. No detection, telemetry, alerts or server upload occurred.`;
    audit("local_images.index.completed", { run_id: runId, frames: run.frames.length, detections: 0, alerts: 0 });
    renderAll(); toast("Local image metadata indexed in this tab only.");
  }

  function doSearch(query) {
    const q = String(query || "").trim().toLowerCase();
    const frames = scopedFrames();
    if (!q) { $("#search-results").innerHTML = `<span class="search-hint">Type a term, source frame number, zone or file name.</span>`; return; }
    const matched = frames.filter((frame) => {
      const run = runForFrame(frame);
      const searchText = [frame.description, frame.source_ref, frame.timestamp, frame.source_frame, run?.source_name, ...frame.objects.flatMap((obj) => [obj.name, obj.label, obj.zone]), ...frame.alerts.flatMap((alert) => [alert.rule, alert.sentence, alert.zone]), ...frame.events.flatMap((event) => [event.kind, event.sentence, event.zone])].join(" ").toLowerCase();
      return searchText.includes(q) || `frame ${frame.source_frame}`.includes(q);
    });
    state.searchResults = matched;
    audit("evidence.search", { query, scope: state.activeRunId || "__all__", result_count: matched.length });
    $("#search-results").innerHTML = matched.length ? matched.slice(0, 50).map((frame) => `<button class="search-result" data-frame-id="${esc(frame.frame_id)}" type="button"><span class="result-time">${esc(formatTime(frame.timestamp))}</span><b>Frame ${frame.source_frame} · ${esc(frame.description)}</b><small>${esc(frame.source_ref)} · ${frame.objects.length} entity row(s) · ${frame.alerts.length} alert(s)</small></button>`).join("") : `<div class="empty-state compact"><span>⌕</span><b>No indexed frame matched “${esc(query)}”</b><small>That means no matching stored text or structured field was found in the current scope.</small></div>`;
  }

  function answerAnalyst(question) {
    const q = String(question || "").trim().toLowerCase();
    if (!q) return;
    const frames = scopedFrames();
    const objects = scopedObjects();
    const alerts = scopedAlerts();
    let title = "Evidence lookup";
    let answer = "";
    let evidenceFrames = [];
    const label = ["person", "people", "pedestrian", "truck", "car", "vehicle", "smoke", "fire", "drone"].find((word) => new RegExp(`\\b${word}\\b`).test(q));
    if (/gps|location|coordinates|where is the drone/.test(q)) {
      title = "Location evidence";
      const zoneNames = [...new Set(objects.map((obj) => obj.zone).filter(Boolean))];
      answer = zoneNames.length ? `The selected records contain authored zone labels (${zoneNames.join(", ")}); they do not contain GPS coordinates or a georeferenced property location. I cannot report a real drone position from this data.` : `No GPS coordinates or zone-linked location rows are stored in this scope. I cannot infer a position from the image file or UI schematic.`;
    } else if (/alert|warning|trigger/.test(q)) {
      title = "Saved rule alerts";
      answer = alerts.length ? `I found ${alerts.length} alert record(s) in the current scope. These were computed from the authored fixture inputs and configured rules; they are not vision-model findings.` : `I found no alert records in the current scope. Local images are not analyzed by a detector in this frontend demo.`;
      evidenceFrames = alerts.map((alert) => findFrame(alert.frame_id)).filter(Boolean);
    } else if (label && /how many|count|number|indexed|records|detections/.test(q)) {
      const rows = objects.filter((obj) => obj.label === (label === "people" || label === "pedestrian" ? "person" : label));
      title = `${label} record count`;
      const sourceMode = frames.some((frame) => frame.source_mode === "local_image_import") && !frames.some((frame) => frame.source_mode === "text_scenario") ? "No visual detector is attached, so there are no model detection rows; this is not evidence that the images contain no such objects." : `These are ${rows.length === 1 ? "a repeated or single frame-level observation" : "frame-level entity records"}, not unique identities and not image detections.`;
      answer = `The current scope contains ${rows.length} stored ${label} record(s). ${sourceMode}`;
      evidenceFrames = rows.map((row) => findFrame(row.frame_id)).filter(Boolean);
    } else if (/summary|evidence available|what is in this run/.test(q)) {
      title = "Run evidence summary";
      answer = summaryText(selectedRun(), frames, scopedEvents(), alerts, objects.length);
      evidenceFrames = frames.slice(0, 4);
    } else if (/recommend|what should i review|next/.test(q)) {
      title = "Evidence review cue";
      const alert = alerts[0];
      const candidate = alert ? findFrame(alert.frame_id) : frames.find((frame) => frame.objects.length);
      if (candidate) { answer = `Review frame ${candidate.source_frame}: ${candidate.description}. This cue is based on a stored ${alert ? "fixture alert" : "fixture entity row"}; it is not a claim about unobserved activity.`; evidenceFrames = [candidate]; }
      else answer = "I do not have a stored alert or structured entity row to recommend for review in this scope. I will not invent one.";
    } else if (label) {
      const rows = objects.filter((obj) => obj.label === (label === "people" || label === "pedestrian" ? "person" : label));
      title = `${label} evidence`;
      answer = rows.length ? `I found ${rows.length} matching entity row(s) in the stored fixture. The rows are linked to source frames below. The authored scenario text is input data, not a visual model conclusion.` : `No matching ${label} entity rows are stored in the current scope. I cannot infer this from an imported image because no detector ran.`;
      evidenceFrames = rows.map((row) => findFrame(row.frame_id)).filter(Boolean);
    } else {
      title = "No evidence-backed route";
      answer = "I cannot answer that from the fields indexed in this browser demo. Try a count, alert, zone/location, or evidence-summary question. I won't invent a fact outside the stored records.";
    }
    const uniqueEvidence = [...new Map(evidenceFrames.map((frame) => [frame.frame_id, frame])).values()].slice(0, 8);
    state.conversation.push({ question, title, answer, evidence: uniqueEvidence.map((frame) => frame.frame_id) });
    audit("analyst.query", { question, route: title, evidence_count: uniqueEvidence.length, scope: state.activeRunId || "__all__" });
    $("#agent-response").innerHTML = `<article class="query-answer"><h3>${esc(title)}</h3><p>${esc(answer)}</p><small>Tool: ${esc(title.toLowerCase().replaceAll(" ", "_"))} · scope: ${esc(state.activeRunId === "__all__" ? "all runs" : selectedRun()?.source_name || "none")}</small>${uniqueEvidence.length ? `<div class="query-evidence">${uniqueEvidence.map((frame) => `<button data-frame-id="${esc(frame.frame_id)}" type="button">Open frame ${frame.source_frame} · ${esc(frame.description)}</button>`).join("")}</div>` : ""}</article>`;
    $("#agent-question").value = "";
  }

  function validateEvaluation(payload) {
    if (!payload || !Array.isArray(payload.images) || payload.images.length === 0) throw new Error("Expected a JSON object with a non-empty images array.");
    for (const [index, image] of payload.images.entries()) {
      for (const field of ["predictions", "annotations"]) if (!Array.isArray(image[field])) throw new Error(`images[${index}].${field} must be an array.`);
      for (const [field, rows] of [["predictions", image.predictions], ["annotations", image.annotations]]) for (const [rowIndex, row] of rows.entries()) {
        if (!row || typeof row.class_name !== "string" || !Array.isArray(row.bbox) || row.bbox.length !== 4 || row.bbox.some((v) => !Number.isFinite(Number(v))) || Number(row.bbox[2]) <= 0 || Number(row.bbox[3]) <= 0) throw new Error(`images[${index}].${field}[${rowIndex}] needs class_name and positive [x,y,width,height].`);
        if (field === "predictions" && row.score != null && (!Number.isFinite(Number(row.score)) || Number(row.score) < 0 || Number(row.score) > 1)) throw new Error(`images[${index}].predictions[${rowIndex}].score must be between 0 and 1.`);
      }
    }
    return payload.images;
  }
  function boxIoU(a, b) {
    const left = Math.max(Number(a[0]), Number(b[0]));
    const top = Math.max(Number(a[1]), Number(b[1]));
    const right = Math.min(Number(a[0]) + Number(a[2]), Number(b[0]) + Number(b[2]));
    const bottom = Math.min(Number(a[1]) + Number(a[3]), Number(b[1]) + Number(b[3]));
    const intersection = Math.max(0, right - left) * Math.max(0, bottom - top);
    const areaA = Number(a[2]) * Number(a[3]), areaB = Number(b[2]) * Number(b[3]);
    const union = areaA + areaB - intersection;
    return union > 0 ? intersection / union : 0;
  }
  function evaluateImages(images, iouThreshold, confidenceThreshold) {
    const byClass = new Map();
    let tp = 0, fp = 0, fn = 0;
    for (const image of images) {
      const predictions = image.predictions.filter((prediction) => prediction.score == null || Number(prediction.score) >= confidenceThreshold);
      const annotations = image.annotations;
      const classes = new Set([...predictions.map((p) => p.class_name), ...annotations.map((a) => a.class_name)]);
      for (const className of classes) {
        if (!byClass.has(className)) byClass.set(className, { class_name: className, tp: 0, fp: 0, fn: 0 });
        const bucket = byClass.get(className);
        const preds = predictions.filter((p) => p.class_name === className);
        const truths = annotations.filter((a) => a.class_name === className);
        const pairs = [];
        preds.forEach((prediction, pi) => truths.forEach((truth, ti) => {
          const iou = boxIoU(prediction.bbox, truth.bbox);
          if (iou >= iouThreshold) pairs.push({ pi, ti, iou });
        }));
        pairs.sort((a, b) => b.iou - a.iou);
        const usedPredictions = new Set(), usedTruths = new Set();
        for (const pair of pairs) if (!usedPredictions.has(pair.pi) && !usedTruths.has(pair.ti)) { usedPredictions.add(pair.pi); usedTruths.add(pair.ti); }
        const classTp = usedPredictions.size, classFp = preds.length - classTp, classFn = truths.length - usedTruths.size;
        bucket.tp += classTp; bucket.fp += classFp; bucket.fn += classFn;
        tp += classTp; fp += classFp; fn += classFn;
      }
    }
    const precision = tp + fp ? tp / (tp + fp) : 0;
    const recall = tp + fn ? tp / (tp + fn) : 0;
    const selectedPredictionCount = images.reduce((sum, image) => sum + image.predictions.filter((prediction) => prediction.score == null || Number(prediction.score) >= confidenceThreshold).length, 0);
    return { tp, fp, fn, precision, recall, f1: precision + recall ? 2 * precision * recall / (precision + recall) : 0, byClass: [...byClass.values()], imageCount: images.length, predictionCount: selectedPredictionCount, annotationCount: images.reduce((sum, image) => sum + image.annotations.length, 0), iouThreshold, confidenceThreshold };
  }
  function renderEvaluation(result, label, inputImages = state.evaluationInput) {
    state.evaluation = result; state.evaluationLabel = label; state.evaluationInput = inputImages;
    $("#eval-f1").textContent = fmtPercent(result.f1);
    $("#eval-precision").textContent = fmtPercent(result.precision);
    $("#eval-recall").textContent = fmtPercent(result.recall);
    $("#eval-tp-fp-fn").textContent = `${result.tp} / ${result.fp} / ${result.fn}`;
    $("#eval-counts").textContent = `${result.imageCount} image(s) · ${result.predictionCount} predictions · ${result.annotationCount} labels`;
    $("#eval-iou-label").textContent = `IoU ≥ ${result.iouThreshold.toFixed(2)} · score ≥ ${result.confidenceThreshold.toFixed(2)}`;
    $("#evaluation-status").innerHTML = `<b>${esc(label)}.</b> These metrics describe only the loaded input. They are not a general accuracy claim.`;
    $("#evaluation-table").innerHTML = `<table class="data-table"><thead><tr><th>Class</th><th>TP</th><th>FP</th><th>FN</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead><tbody>${result.byClass.map((row) => { const p = row.tp + row.fp ? row.tp / (row.tp + row.fp) : 0; const r = row.tp + row.fn ? row.tp / (row.tp + row.fn) : 0; return `<tr><td>${esc(row.class_name)}</td><td>${row.tp}</td><td>${row.fp}</td><td>${row.fn}</td><td>${fmtPercent(p)}</td><td>${fmtPercent(r)}</td><td>${fmtPercent(p + r ? 2 * p * r / (p + r) : 0)}</td></tr>`; }).join("")}</tbody></table><p class="muted-copy">Greedy one-to-one, class-aware matching; one prediction and one annotation can be matched at most once per image.</p>`;
    renderEvaluationScope();
  }
  function clearEvaluation(message) {
    state.evaluation = null; state.evaluationInput = null;
    $("#eval-f1").textContent = "—"; $("#eval-precision").textContent = "—"; $("#eval-recall").textContent = "—";
    $("#eval-tp-fp-fn").textContent = "—"; $("#eval-counts").textContent = "No valid evaluation loaded";
    $("#evaluation-table").innerHTML = `<div class="empty-state compact"><span>⌁</span><b>Evaluation input rejected</b><small>The previous score was cleared so it cannot be mistaken for this file.</small></div>`;
    $("#evaluation-status").innerHTML = `<b>File was not scored.</b> ${esc(message)}`;
    renderEvaluationScope();
  }
  async function importEvaluation(file) {
    try {
      const parsed = JSON.parse(await file.text());
      const images = validateEvaluation(parsed);
      const threshold = Math.max(0.1, Math.min(0.95, Number($("#iou-threshold").value) || 0.5));
      const scoreThreshold = Math.max(0, Math.min(0.99, Number($("#confidence-threshold").value) || 0));
      $("#iou-threshold").value = threshold.toFixed(2); $("#confidence-threshold").value = scoreThreshold.toFixed(2);
      renderEvaluation(evaluateImages(images, threshold, scoreThreshold), `Imported evaluation file ${file.name}`, images);
      audit("evaluation.imported", { file: file.name, image_count: images.length, iou_threshold: threshold, confidence_threshold: scoreThreshold });
    } catch (error) { clearEvaluation(error.message); toast(error.message); }
  }
  function loadMathExample({ log = true } = {}) {
    const images = state.evaluationExample.images;
    const threshold = Math.max(0.1, Math.min(0.95, Number($("#iou-threshold").value) || 0.5));
    const scoreThreshold = Math.max(0, Math.min(0.99, Number($("#confidence-threshold").value) || 0));
    renderEvaluation(evaluateImages(images, threshold, scoreThreshold), "Illustrative arithmetic example only", images);
    if (log) audit("evaluation.example.loaded", { iou_threshold: threshold, confidence_threshold: scoreThreshold, not_model_result: true });
  }

  function switchPage(page) {
    const safePage = PAGE_NAMES[page] ? page : "overview";
    state.page = safePage;
    $$(".app-page").forEach((section) => { const active = section.dataset.page === safePage; section.hidden = !active; section.classList.toggle("active", active); });
    $$(".nav-item[data-view]").forEach((button) => button.classList.toggle("active", button.dataset.view === safePage));
    $("#page-breadcrumb").textContent = PAGE_NAMES[safePage];
    if (location.hash !== `#${safePage}`) history.replaceState(null, "", `#${safePage}`);
    if (safePage === "frames") renderEvidence(findFrame(state.selectedFrameId));
    if (safePage === "runs") renderHistory();
  }
  function openFrame(frameId) {
    const frame = findFrame(frameId);
    if (!frame) return;
    state.selectedFrameId = frame.frame_id;
    if (state.activeRunId !== "__all__" && state.activeRunId !== frame.run_id) state.activeRunId = frame.run_id;
    renderAll();
    switchPage("frames");
    renderEvidence(frame);
  }
  function exportSelectedRun() {
    const run = state.activeRunId === "__all__" ? { source_name: "All current browser runs", runs: scopedRuns() } : selectedRun();
    if (!run) { toast("Select a run before exporting."); return; }
    const blob = new Blob([JSON.stringify({ export_kind: "browser_demo_evidence", exported_at: new Date().toISOString(), disclaimer: "Fixture and/or file metadata only. No model inference is performed by this browser demo.", data: run }, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a"); link.href = url; link.download = `${(run.source_name || "demo-run").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.json`; link.click(); URL.revokeObjectURL(url);
    audit("run.exported", { run_id: run.run_id || "__all__" });
  }

  function bindEvents() {
    document.addEventListener("click", (event) => {
      const nav = event.target.closest("[data-view]");
      if (nav) { switchPage(nav.dataset.view); return; }
      const frame = event.target.closest("[data-frame-id]");
      if (frame) { openFrame(frame.dataset.frameId); return; }
      const run = event.target.closest("[data-run-id]");
      if (run) { setActiveRun(run.dataset.runId); return; }
      const question = event.target.closest("[data-question]");
      if (question) { $("#agent-question").value = question.dataset.question; answerAnalyst(question.dataset.question); }
    });
    $("#run-select").addEventListener("change", (event) => setActiveRun(event.currentTarget.value));
    $("#quick-run").addEventListener("click", () => { switchPage("replay"); runFixture(); });
    $("#scenario-run-button").addEventListener("click", runFixture);
    $("#local-images").addEventListener("change", (event) => loadLocalSelection(event.currentTarget.files));
    $("#local-frame-step").addEventListener("input", updateLocalPlan);
    $("#index-local-images").addEventListener("click", indexLocalImages);
    $("#search-form").addEventListener("submit", (event) => { event.preventDefault(); doSearch($("#search-input").value); });
    $("#agent-form").addEventListener("submit", (event) => { event.preventDefault(); answerAnalyst($("#agent-question").value); });
    $("#frame-page-prev").addEventListener("click", () => { state.frameOffset = Math.max(0, state.frameOffset - state.framePageSize); renderFrameIndex(); });
    $("#frame-page-next").addEventListener("click", () => { if (state.frameOffset + state.framePageSize < scopedFrames().length) state.frameOffset += state.framePageSize; renderFrameIndex(); });
    $("#evaluation-file").addEventListener("change", (event) => { if (event.currentTarget.files[0]) importEvaluation(event.currentTarget.files[0]); });
    $("#load-eval-example").addEventListener("click", loadMathExample);
    const recomputeEvaluation = () => {
      if (!state.evaluationInput) return;
      const iouThreshold = Math.max(0.1, Math.min(0.95, Number($("#iou-threshold").value) || 0.5));
      const scoreThreshold = Math.max(0, Math.min(0.99, Number($("#confidence-threshold").value) || 0));
      $("#iou-threshold").value = iouThreshold.toFixed(2); $("#confidence-threshold").value = scoreThreshold.toFixed(2);
      renderEvaluation(evaluateImages(state.evaluationInput, iouThreshold, scoreThreshold), state.evaluationLabel, state.evaluationInput);
    };
    $("#iou-threshold").addEventListener("change", recomputeEvaluation);
    $("#confidence-threshold").addEventListener("change", recomputeEvaluation);
    $("#about-demo").addEventListener("click", () => $("#demo-dialog").showModal());
    $("#export-run").addEventListener("click", exportSelectedRun);
    for (const id of ["#reset-demo", "#clear-demo"]) $(id).addEventListener("click", () => { if (confirm("Remove saved browser demo runs and action history? The project database is not affected.")) { localStorage.removeItem(STORAGE_KEY); location.reload(); } });
    window.addEventListener("hashchange", () => switchPage(location.hash.slice(1)));
    window.addEventListener("beforeunload", () => { for (const url of new Set([...state.localAssets.values(), ...state.localFiles.map((entry) => entry.url)])) URL.revokeObjectURL(url); });
  }

  async function initialize() {
    loadState(); bindEvents();
    try {
      const [scenario, rules, map, evaluationExample] = await Promise.all([loadJson("./data/night_watch.json"), loadJson("./data/rules.json"), loadJson("./data/site_map.json"), loadJson("./data/iou_example.json")]);
      state.scenario = scenario; state.rules = rules; state.map = map; state.evaluationExample = evaluationExample;
      $("#quick-run").disabled = false;
      $("#scenario-run-button").disabled = false;
      $("#load-eval-example").disabled = false;
      if (!state.runs.length) {
        const firstRun = buildFixtureRun();
        state.runs.push(firstRun); state.activeRunId = firstRun.run_id;
        audit("fixture.seed.loaded", { run_id: firstRun.run_id, source: firstRun.source_ref, rule_source: firstRun.rule_ref, frames: firstRun.frames.length, alerts: firstRun.alerts.length });
      }
      $("#scenario-title").textContent = scenario.name;
      $("#scenario-description").textContent = `Loaded ${scenario.records.length} authored records · timezone ${scenario.timezone} · source is project JSON, not a camera feed.`;
      $("#scenario-zones").innerHTML = scenario.zones.map((zone) => `<span class="zone-pill">${esc(zone)}</span>`).join("");
      $("#rule-thresholds").innerHTML = Object.entries(rules).map(([key, value]) => `<div><small>${esc(key.replaceAll("_", " "))}</small><b>${esc(Array.isArray(value) ? value.join(", ") : value)}</b></div>`).join("");
      $("#fixture-record-count").textContent = `${scenario.records.length} records`;
      $("#fixture-input-list").innerHTML = scenario.records.map((record, index) => `<div class="fixture-input-row"><time>${esc(formatTime(record.time))}</time><span><b>${esc(record.frame)}</b><small>${esc((record.entities || []).map((entity) => entity.label).join(", ") || "No explicit entity rows")}</small></span><span class="fixture-tags">${record.telemetry?.battery != null ? `BAT ${esc(record.telemetry.battery)}%` : ""}${record.telemetry?.zone ? `<br>${esc(record.telemetry.zone)}` : ""}</span></div>`).join("");
      $("#site-map-status").textContent = "NO GEOLOCATION";
      setFeedback("Project JSON and thresholds loaded in the browser. This is a fixture-only demo; no model or server is connected.", "ready");
      if (!location.hash) history.replaceState(null, "", "#overview");
      renderAll();
      switchPage(location.hash.slice(1) || "overview");
      loadMathExample({ log: false });
    } catch (error) {
      setFeedback(error.message, "error");
      $("#scenario-run-button").disabled = true;
      toast(error.message);
    }
  }
  initialize();
})();
