const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const EXTRACT_TIMEOUT_MS = 45_000;
const API_TIMEOUT_MS = 10_000;

const els = {
  healthPill: document.getElementById("health-pill"),
  healthText: document.getElementById("health-text"),
  healthDot: document.querySelector("#health-pill .status-dot"),

  form: document.getElementById("extract-form"),
  fileInput: document.getElementById("screenshot-file"),
  dropzone: document.getElementById("dropzone"),
  previewBox: document.getElementById("preview-box"),
  previewImg: document.getElementById("preview-img"),
  scanOverlay: document.getElementById("scan-overlay"),
  btnReplace: document.getElementById("btn-replace"),
  fileBadge: document.getElementById("file-badge"),
  fileName: document.getElementById("file-name"),
  fileSize: document.getElementById("file-size"),

  progressWrap: document.getElementById("extract-progress-wrap"),
  errorBanner: document.getElementById("upload-error"),
  errorTitle: document.getElementById("error-title"),
  errorDetail: document.getElementById("error-detail"),

  btnExtract: document.getElementById("btn-extract"),
  btnExtractLabel: document.getElementById("btn-extract-label"),
  btnExtractArrow: document.getElementById("btn-extract-arrow"),
  btnCancelExtract: document.getElementById("btn-cancel-extract"),

  statusChip: document.getElementById("status-chip"),
  outputIdle: document.getElementById("output-idle"),
  idleHeading: document.getElementById("idle-heading"),
  idleSub: document.getElementById("idle-sub"),
  outputLoading: document.getElementById("output-loading"),
  outputResult: document.getElementById("output-result"),

  resDate: document.getElementById("res-date"),
  resId: document.getElementById("res-id"),
  btnNewUpload: document.getElementById("btn-new-upload"),
  btnDeleteCurrent: document.getElementById("btn-delete-current"),
  kpiVolume: document.getElementById("kpi-volume"),
  kpiSets: document.getElementById("kpi-sets"),
  kpiMax: document.getElementById("kpi-max"),
  unreadableBox: document.getElementById("unreadable-box"),
  unreadableList: document.getElementById("unreadable-list"),
  exercisesContainer: document.getElementById("exercises-container"),
  jsonDisclosure: document.getElementById("json-disclosure"),
  jsonCode: document.getElementById("json-code"),

  recentCount: document.getElementById("recent-count"),
  recentEmpty: document.getElementById("recent-empty"),
  recentList: document.getElementById("recent-list"),

  liveStatus: document.getElementById("live-status"),
  deleteDialog: document.getElementById("delete-dialog"),

  dynamicsStrip: document.getElementById("dynamics-strip"),
  coachPanel: document.getElementById("coach-panel"),
  coachStatus: document.getElementById("coach-status"),
  btnClearChat: document.getElementById("btn-clear-chat"),
  dynamicsExercises: document.getElementById("dynamics-exercises"),
  coachSuggestions: document.getElementById("coach-suggestions"),
  coachThreadWrap: document.getElementById("coach-thread-wrap"),
  coachEmpty: document.getElementById("coach-empty"),
  coachMessages: document.getElementById("coach-messages"),
  coachError: document.getElementById("coach-error"),
  coachErrorTitle: document.getElementById("coach-error-title"),
  coachErrorDetail: document.getElementById("coach-error-detail"),
  coachForm: document.getElementById("coach-form"),
  coachInput: document.getElementById("coach-input"),
  btnSendChat: document.getElementById("btn-send-chat"),
  btnSendLabel: document.getElementById("btn-send-label"),
};

let selectedFile = null;
let previewObjectUrl = null;
let currentRecord = null;
let recentWorkouts = [];
let pendingDeleteId = null;
let extractAbortController = null;
let chatMessages = [];
let chatBusy = false;
let chatAbortController = null;

function announce(message) {
  els.liveStatus.textContent = "";
  window.setTimeout(() => {
    els.liveStatus.textContent = message;
  }, 50);
}

function formatKg(val) {
  return Number.isInteger(val) ? val.toLocaleString() : Number(val).toFixed(1);
}

function formatBytes(bytes) {
  if (bytes >= 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function shortId(id) {
  return id.length > 10 ? `#${id.slice(0, 8)}` : `#${id}`;
}

function groupByExercise(sets) {
  if (typeof Object.groupBy === "function") {
    return Object.entries(Object.groupBy(sets, (s) => s.exercise));
  }
  const map = new Map();
  for (const s of sets) {
    const bucket = map.get(s.exercise);
    if (bucket) {
      bucket.push(s);
    } else {
      map.set(s.exercise, [s]);
    }
  }
  return [...map.entries()];
}

function setStatusChip(text, variantClass) {
  els.statusChip.textContent = text;
  els.statusChip.className = `status-chip ${variantClass}`;
}

function clearError() {
  els.errorBanner.hidden = true;
  els.fileInput.removeAttribute("aria-invalid");
}

function showError(title, detail) {
  els.errorTitle.textContent = title;
  els.errorDetail.textContent = detail;
  els.errorBanner.hidden = false;
  els.fileInput.setAttribute("aria-invalid", "true");
}

function revokePreviewUrl() {
  if (previewObjectUrl) {
    URL.revokeObjectURL(previewObjectUrl);
    previewObjectUrl = null;
  }
}

function setUiState(mode) {
  const hasPreview = Boolean(selectedFile);
  els.dropzone.hidden = hasPreview;
  els.previewBox.hidden = !hasPreview;
  els.scanOverlay.hidden = mode !== "extracting";
  els.progressWrap.hidden = mode !== "extracting";
  els.btnReplace.hidden = mode === "extracting";
  els.btnCancelExtract.hidden = mode !== "extracting";

  els.outputIdle.hidden = mode === "extracting" || mode === "result";
  els.outputLoading.hidden = mode !== "extracting";
  els.outputResult.hidden = mode !== "result";

  if (mode === "empty") {
    els.fileBadge.hidden = true;
    els.idleHeading.textContent = "No sets extracted yet";
    els.idleSub.textContent =
      "Upload a workout screenshot and select Extract Workout. Detected exercises, weights, reps, and session totals will appear here.";
    setStatusChip("Awaiting Image", "chip-idle");
    els.btnExtract.disabled = true;
    els.btnExtractLabel.textContent = "Select a Screenshot to Extract";
    els.btnExtractArrow.hidden = true;
  } else if (mode === "preview") {
    els.fileBadge.hidden = false;
    const isPng =
      selectedFile &&
      (selectedFile.type === "image/png" || /\.png$/i.test(selectedFile.name));
    els.fileBadge.textContent = isPng ? "PNG READY" : "JPEG READY";
    els.idleHeading.textContent = "Screenshot ready to scan";
    els.idleSub.textContent =
      "Select Extract Workout to run extraction and save this session.";
    setStatusChip("Ready to Extract", "chip-ready");
    els.btnExtract.disabled = false;
    els.btnExtractLabel.textContent = "Extract Workout";
    els.btnExtractArrow.hidden = false;
  } else if (mode === "extracting") {
    els.fileBadge.hidden = false;
    els.fileBadge.textContent = "SCANNING";
    setStatusChip("Processing…", "chip-loading");
    els.btnExtract.disabled = true;
    els.btnExtractLabel.textContent = "Extracting sets…";
    els.btnExtractArrow.hidden = true;
  } else if (mode === "result") {
    els.fileBadge.hidden = !selectedFile;
    if (selectedFile) {
      els.fileBadge.textContent = "EXTRACTED";
    }
    setStatusChip("Saved", "chip-ok");
    els.btnExtract.disabled = !selectedFile;
    els.btnExtractLabel.textContent = selectedFile
      ? "Re-run Extraction"
      : "Select a Screenshot to Extract";
    els.btnExtractArrow.hidden = !selectedFile;
  } else if (mode === "error") {
    els.fileBadge.hidden = true;
    els.idleHeading.textContent = "Upload could not be processed";
    els.idleSub.textContent =
      "Fix the file format or size issue and upload a valid PNG or JPEG screenshot.";
    setStatusChip("Error", "chip-error");
    els.btnExtract.disabled = !selectedFile;
    els.btnExtractLabel.textContent = selectedFile
      ? "Retry Extraction"
      : "Select a valid PNG or JPEG";
    els.btnExtractArrow.hidden = !selectedFile;
  }
}

function buildExerciseCard(exerciseName, sets) {
  const article = document.createElement("article");
  article.className = "exercise-card";

  const header = document.createElement("div");
  header.className = "exercise-card-header";

  const titleWrap = document.createElement("div");
  titleWrap.className = "exercise-title-wrap";

  const accentBar = document.createElement("span");
  accentBar.className = "exercise-bar";
  accentBar.setAttribute("aria-hidden", "true");

  const heading = document.createElement("h3");
  heading.textContent = exerciseName;

  titleWrap.append(accentBar, heading);

  const exerciseVolume = sets.reduce((sum, s) => sum + s.weight_kg * s.reps, 0);
  const allBodyweight = sets.every((s) => s.weight_kg === 0);
  const summary = document.createElement("span");
  summary.className = "exercise-summary";
  const setWord = sets.length === 1 ? "set" : "sets";
  summary.textContent = allBodyweight
    ? `${sets.length} ${setWord} · BW`
    : `${sets.length} ${setWord} · ${formatKg(exerciseVolume)} kg`;

  header.append(titleWrap, summary);

  const list = document.createElement("ul");
  list.className = "set-list";
  list.setAttribute("role", "list");

  const rowNodes = sets.map((s, idx) => {
    const li = document.createElement("li");
    li.className = "set-row";

    const setPill = document.createElement("span");
    setPill.className = "set-pill";
    setPill.textContent = `S${s.set_number ?? idx + 1}`;

    const load = document.createElement("span");
    load.className = "set-load";

    const isBodyweight = s.weight_kg === 0;
    const weightEl = document.createElement("span");
    weightEl.className = "set-weight";
    weightEl.textContent = isBodyweight ? "BW" : formatKg(s.weight_kg);

    const timesEl = document.createElement("span");
    timesEl.className = "set-times";
    timesEl.textContent = "×";

    const repsEl = document.createElement("span");
    repsEl.className = "set-reps";
    repsEl.textContent = String(s.reps);

    if (isBodyweight) {
      load.append(weightEl, timesEl, repsEl);
    } else {
      const unitEl = document.createElement("span");
      unitEl.className = "set-unit";
      unitEl.textContent = "kg";
      load.append(weightEl, unitEl, timesEl, repsEl);
    }

    const volEl = document.createElement("span");
    volEl.className = "set-volume";
    volEl.textContent = isBodyweight ? "BW" : `${formatKg(s.weight_kg * s.reps)} kg`;

    li.append(setPill, load, volEl);
    return li;
  });

  list.replaceChildren(...rowNodes);
  article.append(header, list);
  return article;
}

function renderWorkoutRecord(record, { autoSummarize = false } = {}) {
  currentRecord = record;

  const dateText = record.workout_date || "Undated";
  els.resDate.textContent = dateText;
  if (record.workout_date) {
    els.resDate.setAttribute("datetime", record.workout_date);
  } else {
    els.resDate.removeAttribute("datetime");
  }
  els.resId.textContent = shortId(record.id);

  const totalVolume = record.sets.reduce((sum, s) => sum + s.weight_kg * s.reps, 0);
  const maxWeight = record.sets.reduce((max, s) => Math.max(max, s.weight_kg), 0);

  els.kpiVolume.textContent = `${formatKg(totalVolume)} kg`;
  els.kpiSets.textContent = String(record.sets.length);
  els.kpiMax.textContent =
    maxWeight === 0 && record.sets.length > 0 ? "BW" : `${formatKg(maxWeight)} kg`;

  if (Array.isArray(record.unreadable_regions) && record.unreadable_regions.length > 0) {
    const warningNodes = record.unreadable_regions.map((region) => {
      const li = document.createElement("li");
      li.textContent = region;
      return li;
    });
    els.unreadableList.replaceChildren(...warningNodes);
    els.unreadableBox.hidden = false;
  } else {
    els.unreadableList.replaceChildren();
    els.unreadableBox.hidden = true;
  }

  const grouped = groupByExercise(record.sets);
  const cards = grouped.map(([name, sets]) => buildExerciseCard(name, sets));
  els.exercisesContainer.replaceChildren(...cards);

  els.jsonCode.textContent = JSON.stringify(record, null, 2);
  els.jsonDisclosure.open = false;

  setUiState("result");
  renderRecentList();
  loadWorkoutCoach(record.id, { autoSummarize });
}

const TREND_LABELS = {
  progressing: "Progressing",
  maintaining: "Steady",
  plateau: "Plateau",
  deload_or_drop: "Dip",
  first_session: "Baseline",
};

function clearCoachError() {
  els.coachError.hidden = true;
}

function showCoachError(title, detail) {
  els.coachErrorTitle.textContent = title;
  els.coachErrorDetail.textContent = detail;
  els.coachError.hidden = false;
}

function setCoachBusy(busy) {
  chatBusy = busy;
  els.btnSendChat.disabled = busy;
  els.coachInput.disabled = busy;
  els.btnSendLabel.textContent = busy ? "Thinking…" : "Ask Coach";
  els.coachStatus.textContent = busy ? "Analyzing…" : "Ready";
  els.coachStatus.className = `status-chip ${busy ? "chip-loading" : "chip-ok"}`;
  for (const chip of els.coachSuggestions.querySelectorAll("button")) {
    chip.disabled = busy;
  }
}

function hideCoachPanel() {
  chatAbortController?.abort();
  chatAbortController = null;
  chatMessages = [];
  els.dynamicsStrip.hidden = true;
  els.dynamicsStrip.replaceChildren();
  els.dynamicsExercises.hidden = true;
  els.dynamicsExercises.replaceChildren();
  els.coachSuggestions.replaceChildren();
  els.coachMessages.replaceChildren();
  els.coachMessages.hidden = true;
  els.coachEmpty.hidden = false;
  els.btnClearChat.hidden = true;
  els.coachPanel.hidden = true;
  clearCoachError();
}

function buildDynamicPill(text, variantClass) {
  const span = document.createElement("span");
  span.className = variantClass ? `dyn-pill ${variantClass}` : "dyn-pill";
  span.textContent = text;
  return span;
}

function renderAnalytics(analytics) {
  const stripPills = [];
  if (analytics.pr_count > 0) {
    const label = analytics.pr_count === 1 ? "1 PR Hit" : `${analytics.pr_count} PRs Hit`;
    stripPills.push(buildDynamicPill(label, "dyn-pill-pr"));
  }
  if (analytics.volume_vs_trailing_avg_pct !== null && analytics.volume_vs_trailing_avg_pct !== undefined) {
    const sign = analytics.volume_vs_trailing_avg_pct >= 0 ? "+" : "";
    const cls = analytics.volume_vs_trailing_avg_pct >= 0 ? "dyn-pill-up" : "dyn-pill-warn";
    stripPills.push(buildDynamicPill(`Volume ${sign}${analytics.volume_vs_trailing_avg_pct}% vs avg`, cls));
  }
  if (analytics.days_since_previous_session !== null && analytics.days_since_previous_session !== undefined) {
    const d = analytics.days_since_previous_session;
    stripPills.push(buildDynamicPill(d === 0 ? "Same-day session" : `${d}d since last session`, ""));
  }

  if (stripPills.length > 0) {
    els.dynamicsStrip.replaceChildren(...stripPills);
    els.dynamicsStrip.hidden = false;
  } else {
    els.dynamicsStrip.replaceChildren();
    els.dynamicsStrip.hidden = true;
  }

  const exCards = (analytics.exercises || []).map((ex) => {
    const card = document.createElement("div");
    card.className = "dyn-ex-card";

    const top = document.createElement("div");
    top.className = "dyn-ex-top";

    const name = document.createElement("span");
    name.className = "dyn-ex-name";
    name.textContent = ex.exercise;

    const trend = document.createElement("span");
    trend.className = `dyn-ex-trend trend-${ex.trend}`;
    const hasPr = ex.is_weight_pr || ex.is_e1rm_pr || ex.is_volume_pr;
    trend.textContent = hasPr ? "PR" : TREND_LABELS[ex.trend] || ex.trend;

    top.append(name, trend);

    const metaParts = [];
    if (ex.top_weight_delta_kg !== null && ex.top_weight_delta_kg !== undefined) {
      const sign = ex.top_weight_delta_kg >= 0 ? "+" : "";
      metaParts.push(`${sign}${formatKg(ex.top_weight_delta_kg)} kg top`);
    } else if (ex.top_weight_kg > 0) {
      metaParts.push(`${formatKg(ex.top_weight_kg)} kg top`);
    }
    if (ex.estimated_1rm_kg !== null && ex.estimated_1rm_kg !== undefined) {
      metaParts.push(`e1RM ${formatKg(ex.estimated_1rm_kg)} kg`);
    }
    if (ex.volume_delta_pct !== null && ex.volume_delta_pct !== undefined) {
      const sign = ex.volume_delta_pct >= 0 ? "+" : "";
      metaParts.push(`${sign}${ex.volume_delta_pct}% vol`);
    }

    const meta = document.createElement("span");
    meta.className = "dyn-ex-meta";
    meta.textContent = metaParts.join(" · ");

    card.append(top, meta);
    return card;
  });

  if (exCards.length > 0) {
    els.dynamicsExercises.replaceChildren(...exCards);
    els.dynamicsExercises.hidden = false;
  } else {
    els.dynamicsExercises.replaceChildren();
    els.dynamicsExercises.hidden = true;
  }
}

function renderSuggestedPrompts(prompts) {
  const buttons = (prompts || []).map((prompt) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "coach-chip";
    btn.textContent = prompt;
    btn.disabled = chatBusy;
    btn.addEventListener("click", () => {
      submitCoachQuestion(prompt);
    });
    return btn;
  });
  els.coachSuggestions.replaceChildren(...buttons);
}

function buildMessageNode(msg, isPending = false) {
  const li = document.createElement("li");
  li.className = `coach-msg coach-msg-${msg.role}${isPending ? " coach-msg-pending" : ""}`;

  const roleEl = document.createElement("span");
  roleEl.className = "coach-msg-role";
  roleEl.textContent = msg.role === "user" ? "You" : "100KG Coach";

  const bodyEl = document.createElement("p");
  bodyEl.className = "coach-msg-body";
  bodyEl.textContent = msg.content;

  li.append(roleEl, bodyEl);
  return li;
}

function renderChatMessages({ pendingUserText = null, pendingAssistantText = null } = {}) {
  const nodes = chatMessages.map((m) => buildMessageNode(m));
  if (pendingUserText) {
    nodes.push(buildMessageNode({ role: "user", content: pendingUserText }));
  }
  if (pendingAssistantText) {
    nodes.push(buildMessageNode({ role: "assistant", content: pendingAssistantText }, true));
  }

  if (nodes.length === 0) {
    els.coachEmpty.hidden = false;
    els.coachMessages.hidden = true;
    els.coachMessages.replaceChildren();
    els.btnClearChat.hidden = true;
    return;
  }

  els.coachEmpty.hidden = true;
  els.coachMessages.hidden = false;
  els.coachMessages.replaceChildren(...nodes);
  els.btnClearChat.hidden = chatMessages.length === 0;
  els.coachThreadWrap.scrollTop = els.coachThreadWrap.scrollHeight;
}

async function loadWorkoutCoach(workoutId, { autoSummarize = false } = {}) {
  chatAbortController?.abort();
  chatAbortController = new AbortController();
  const signal = AbortSignal.any([
    chatAbortController.signal,
    AbortSignal.timeout(API_TIMEOUT_MS),
  ]);

  clearCoachError();
  els.coachPanel.hidden = false;
  els.coachStatus.textContent = "Loading…";
  els.coachStatus.className = "status-chip chip-loading";

  try {
    const response = await fetch(`/workouts/${encodeURIComponent(workoutId)}/chat`, { signal });
    if (!response.ok) {
      showCoachError(`Coach Unavailable (${response.status})`, await readErrorDetail(response));
      els.coachStatus.textContent = "Error";
      els.coachStatus.className = "status-chip chip-error";
      return;
    }
    const data = await response.json();
    if (!currentRecord || currentRecord.id !== workoutId) return;

    renderAnalytics(data.analytics);
    renderSuggestedPrompts(data.suggested_prompts);
    chatMessages = Array.isArray(data.messages) ? data.messages : [];
    renderChatMessages();
    els.coachStatus.textContent = "Ready";
    els.coachStatus.className = "status-chip chip-ok";

    if (autoSummarize && chatMessages.length === 0) {
      await requestAutoSummary(workoutId);
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") return;
    showCoachError("Coach Error", "Could not load workout dynamics.");
    els.coachStatus.textContent = "Error";
    els.coachStatus.className = "status-chip chip-error";
  }
}

function getCookieValue(name) {
  const prefix = `${name}=`;
  const match = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(prefix));
  return match ? decodeURIComponent(match.slice(prefix.length)) : "";
}

function getChatCsrfHeaders(extraHeaders = {}) {
  const token = getCookieValue("csrftoken");
  return token ? { ...extraHeaders, "X-CSRFToken": token } : { ...extraHeaders };
}

async function requestAutoSummary(workoutId) {
  if (!currentRecord || currentRecord.id !== workoutId || chatBusy) return;

  clearCoachError();
  setCoachBusy(true);
  renderChatMessages({ pendingAssistantText: "Analyzing your workout and progression…" });

  chatAbortController?.abort();
  chatAbortController = new AbortController();
  const signal = AbortSignal.any([
    chatAbortController.signal,
    AbortSignal.timeout(EXTRACT_TIMEOUT_MS),
  ]);

  try {
    const response = await fetch(`/workouts/${encodeURIComponent(workoutId)}/chat/summary`, {
      method: "POST",
      headers: getChatCsrfHeaders(),
      credentials: "same-origin",
      signal,
    });
    if (!response.ok) {
      showCoachError(`Coach Summary Failed (${response.status})`, await readErrorDetail(response));
      renderChatMessages();
      return;
    }
    const summaryMessage = await response.json();
    if (!currentRecord || currentRecord.id !== workoutId) return;

    if (!chatMessages.some((m) => m.id === summaryMessage.id)) {
      chatMessages = [...chatMessages, summaryMessage];
    }
    renderChatMessages();
    announce("Workout coach summary ready.");
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") return;
    showCoachError("Network Error", "Could not generate initial workout summary.");
    renderChatMessages();
  } finally {
    setCoachBusy(false);
  }
}

async function submitCoachQuestion(rawText) {
  if (!currentRecord || chatBusy) return;
  const text = rawText.trim();
  if (!text) return;

  clearCoachError();
  setCoachBusy(true);
  renderChatMessages({
    pendingUserText: text,
    pendingAssistantText: "Analyzing workout dynamics…",
  });

  const workoutId = currentRecord.id;
  chatAbortController?.abort();
  chatAbortController = new AbortController();
  const signal = AbortSignal.any([
    chatAbortController.signal,
    AbortSignal.timeout(EXTRACT_TIMEOUT_MS),
  ]);

  try {
    const response = await fetch(`/workouts/${encodeURIComponent(workoutId)}/chat`, {
      method: "POST",
      headers: getChatCsrfHeaders({ "Content-Type": "application/json" }),
      credentials: "same-origin",
      body: JSON.stringify({ message: text }),
      signal,
    });

    if (!response.ok) {
      showCoachError(`Coach Failed (${response.status})`, await readErrorDetail(response));
      renderChatMessages();
      return;
    }

    const data = await response.json();
    if (!currentRecord || currentRecord.id !== workoutId) return;

    chatMessages = [...chatMessages, data.user_message, data.assistant_message];
    els.coachInput.value = "";
    renderChatMessages();
    announce("Coach reply ready.");
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") return;
    showCoachError("Network Error", "Could not reach the AI coach.");
    renderChatMessages();
  } finally {
    setCoachBusy(false);
  }
}

async function clearWorkoutChat() {
  if (!currentRecord || chatBusy) return;
  const workoutId = currentRecord.id;
  clearCoachError();

  try {
    const response = await fetch(`/workouts/${encodeURIComponent(workoutId)}/chat`, {
      method: "DELETE",
      headers: getChatCsrfHeaders(),
      credentials: "same-origin",
      signal: AbortSignal.timeout(API_TIMEOUT_MS),
    });
    if (!response.ok) {
      showCoachError(`Clear Failed (${response.status})`, await readErrorDetail(response));
      return;
    }
    chatMessages = [];
    renderChatMessages();
    announce("Chat cleared.");
  } catch {
    showCoachError("Network Error", "Could not clear chat messages.");
  }
}

function renderRecentList() {
  const total = recentWorkouts.length;
  els.recentCount.textContent = `${total} saved`;

  if (total === 0) {
    els.recentEmpty.hidden = false;
    els.recentList.hidden = true;
    els.recentList.replaceChildren();
    return;
  }

  els.recentEmpty.hidden = true;
  els.recentList.hidden = false;

  const items = recentWorkouts.map((record) => {
    const li = document.createElement("li");
    li.className = "recent-item";
    if (currentRecord && currentRecord.id === record.id) {
      li.classList.add("is-active");
    }

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "recent-select-btn";
    btn.addEventListener("click", () => {
      loadSavedWorkout(record.id);
    });

    const dateRow = document.createElement("span");
    dateRow.className = "recent-date-row";

    const dateSpan = document.createElement("span");
    dateSpan.className = "mono-num";
    dateSpan.textContent = record.workout_date || "Undated";

    const idSpan = document.createElement("span");
    idSpan.className = "mono-num record-id";
    idSpan.textContent = shortId(record.id);

    dateRow.append(dateSpan, idSpan);

    const uniqueExercises = [...new Set(record.sets.map((s) => s.exercise))];
    const exercisesSpan = document.createElement("span");
    exercisesSpan.className = "recent-exercises";
    exercisesSpan.textContent =
      uniqueExercises.length > 0 ? uniqueExercises.join(" · ") : "No exercises";

    const totalVolume = record.sets.reduce((sum, s) => sum + s.weight_kg * s.reps, 0);
    const statsSpan = document.createElement("span");
    statsSpan.className = "recent-stats";
    statsSpan.textContent = `${record.sets.length} sets · ${formatKg(totalVolume)} kg`;

    btn.append(dateRow, exercisesSpan, statsSpan);
    li.append(btn);
    return li;
  });

  els.recentList.replaceChildren(...items);
}

function validateSelectedFile(file) {
  if (!file) return null;
  const isSupportedMime =
    file.type === "image/png" ||
    file.type === "image/jpeg" ||
    file.type === "image/jpg";
  const isSupportedExt = /\.(png|jpe?g)$/i.test(file.name);

  if (!isSupportedMime && !isSupportedExt) {
    return {
      title: "Invalid Upload (400)",
      detail: `Unsupported file "${file.name}" (${file.type || "unknown type"}). Upload a PNG or JPEG image.`,
    };
  }
  if (file.size === 0) {
    return {
      title: "Empty File (400)",
      detail: "The selected image file is empty. Choose a valid PNG or JPEG screenshot.",
    };
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return {
      title: "File Too Large (413)",
      detail: `Selected file (${formatBytes(file.size)}) exceeds the 10 MB upload limit.`,
    };
  }
  return null;
}

function handleFileSelection(file) {
  if (!file) return;
  const validationError = validateSelectedFile(file);
  if (validationError) {
    selectedFile = null;
    revokePreviewUrl();
    showError(validationError.title, validationError.detail);
    setUiState("error");
    return;
  }

  clearError();
  selectedFile = file;
  revokePreviewUrl();
  previewObjectUrl = URL.createObjectURL(file);

  els.previewImg.src = previewObjectUrl;
  els.previewImg.alt = `Workout screenshot preview: ${file.name}`;
  els.fileName.textContent = file.name;
  els.fileSize.textContent = formatBytes(file.size);

  setUiState("preview");
  announce(`Selected ${file.name}. Ready to extract.`);
}

function resetUpload() {
  selectedFile = null;
  currentRecord = null;
  els.fileInput.value = "";
  revokePreviewUrl();
  els.previewImg.removeAttribute("src");
  clearError();
  setUiState("empty");
  hideCoachPanel();
  renderRecentList();
}

async function readErrorDetail(response) {
  try {
    const body = await response.json();
    if (typeof body?.detail === "string") {
      return body.detail;
    }
  } catch {
    // Fall back to HTTP status text.
  }
  return response.statusText || "Request failed.";
}

async function submitExtraction(event) {
  event.preventDefault();
  if (!selectedFile) {
    showError("No File Selected", "Choose a PNG or JPEG screenshot before extracting.");
    els.fileInput.focus();
    return;
  }

  clearError();
  setUiState("extracting");

  extractAbortController = new AbortController();
  const signal = AbortSignal.any([
    extractAbortController.signal,
    AbortSignal.timeout(EXTRACT_TIMEOUT_MS),
  ]);

  const formData = new FormData();
  formData.append("file", selectedFile, selectedFile.name);

  try {
    const response = await fetch("/workouts/extract", {
      method: "POST",
      body: formData,
      signal,
    });

    if (!response.ok) {
      const detail = await readErrorDetail(response);
      showError(`Extraction Failed (${response.status})`, detail);
      setUiState("preview");
      setStatusChip(`Error ${response.status}`, "chip-error");
      return;
    }

    const record = await response.json();
    renderWorkoutRecord(record, { autoSummarize: true });
    await fetchRecentWorkouts();
    announce(`Workout extracted and saved with ${record.sets.length} sets.`);
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      setUiState("preview");
      announce("Extraction cancelled.");
      return;
    }
    if (err instanceof DOMException && err.name === "TimeoutError") {
      showError("Request Timed Out", "Extraction took too long. Please try again.");
      setUiState("preview");
      setStatusChip("Timed Out", "chip-error");
      return;
    }
    showError("Network Error", "Could not reach the server. Check that the API is running.");
    setUiState("preview");
    setStatusChip("Offline", "chip-error");
  } finally {
    extractAbortController = null;
  }
}

async function fetchHealth() {
  try {
    const response = await fetch("/health", {
      signal: AbortSignal.timeout(API_TIMEOUT_MS),
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const data = await response.json();
    const provider = data.extraction_provider || (data.mock_bedrock ? "mock" : "bedrock");
    const providerLabels = {
      ocr: "Local OCR",
      bedrock: "AWS Bedrock",
      mock: "Mock mode",
    };
    const modeLabel = providerLabels[provider] || provider;
    els.healthText.textContent = `${modeLabel} · ${data.database_backend}`;
    els.healthDot.dataset.state = "ok";
  } catch {
    els.healthText.textContent = "API unavailable";
    els.healthDot.dataset.state = "error";
  }
}

async function fetchRecentWorkouts() {
  const params = new URLSearchParams({ limit: "12", offset: "0" });
  try {
    const response = await fetch(`/workouts?${params.toString()}`, {
      signal: AbortSignal.timeout(API_TIMEOUT_MS),
    });
    if (!response.ok) return;
    const data = await response.json();
    recentWorkouts = Array.isArray(data.items) ? data.items : [];
    renderRecentList();
  } catch {
    // Non-blocking background load.
  }
}

async function loadSavedWorkout(workoutId) {
  try {
    const response = await fetch(`/workouts/${encodeURIComponent(workoutId)}`, {
      signal: AbortSignal.timeout(API_TIMEOUT_MS),
    });
    if (!response.ok) {
      showError(`Load Failed (${response.status})`, await readErrorDetail(response));
      return;
    }
    clearError();
    const record = await response.json();
    renderWorkoutRecord(record);
    announce(`Loaded workout from ${record.workout_date || "undated session"}.`);
  } catch {
    showError("Network Error", "Could not load the selected workout.");
  }
}

async function deleteWorkout(workoutId) {
  try {
    const response = await fetch(`/workouts/${encodeURIComponent(workoutId)}`, {
      method: "DELETE",
      signal: AbortSignal.timeout(API_TIMEOUT_MS),
    });
    if (!response.ok) {
      showError(`Delete Failed (${response.status})`, await readErrorDetail(response));
      return;
    }
    recentWorkouts = recentWorkouts.filter((w) => w.id !== workoutId);
    if (currentRecord && currentRecord.id === workoutId) {
      currentRecord = null;
      setUiState(selectedFile ? "preview" : "empty");
      hideCoachPanel();
    }
    renderRecentList();
    announce("Workout deleted.");
  } catch {
    showError("Network Error", "Could not delete the workout.");
  }
}

/* Fallback for <dialog closedby="any"> in browsers lacking closedBy (e.g., Safari) */
function installDialogLightDismissFallback() {
  if ("closedBy" in HTMLDialogElement.prototype) return;

  const isOutside = (e, dialog) => {
    const rect = dialog.getBoundingClientRect();
    return (
      e.clientX < rect.left ||
      e.clientX > rect.right ||
      e.clientY < rect.top ||
      e.clientY > rect.bottom
    );
  };

  let pressedOutside = false;
  els.deleteDialog.addEventListener("pointerdown", (e) => {
    pressedOutside = isOutside(e, els.deleteDialog);
  });
  els.deleteDialog.addEventListener("pointerup", (e) => {
    if (pressedOutside && isOutside(e, els.deleteDialog)) {
      els.deleteDialog.close();
    }
  });
}

/* Event wiring */
els.form.addEventListener("submit", submitExtraction);

els.coachForm.addEventListener("submit", (e) => {
  e.preventDefault();
  submitCoachQuestion(els.coachInput.value);
});

els.btnClearChat.addEventListener("click", clearWorkoutChat);

els.fileInput.addEventListener("change", () => {
  const file = els.fileInput.files?.[0];
  if (file) handleFileSelection(file);
  els.fileInput.value = "";
});

els.btnReplace.addEventListener("click", () => els.fileInput.click());
els.btnNewUpload.addEventListener("click", resetUpload);

els.btnCancelExtract.addEventListener("click", () => {
  extractAbortController?.abort();
});

els.dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  els.dropzone.classList.add("is-dragging");
});

els.dropzone.addEventListener("dragleave", () => {
  els.dropzone.classList.remove("is-dragging");
});

els.dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  els.dropzone.classList.remove("is-dragging");
  const file = e.dataTransfer?.files?.[0];
  if (file) handleFileSelection(file);
});

els.btnDeleteCurrent.addEventListener("click", () => {
  if (!currentRecord) return;
  pendingDeleteId = currentRecord.id;
  els.deleteDialog.showModal();
});

els.deleteDialog.addEventListener("close", () => {
  const choice = els.deleteDialog.returnValue;
  els.deleteDialog.returnValue = "";
  const idToDelete = pendingDeleteId;
  pendingDeleteId = null;

  if (choice === "delete" && idToDelete) {
    deleteWorkout(idToDelete);
  }
});

window.addEventListener("beforeunload", revokePreviewUrl);

installDialogLightDismissFallback();
setUiState("empty");
fetchHealth();
fetchRecentWorkouts();
