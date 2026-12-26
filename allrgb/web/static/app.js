"use strict";

const $ = (id) => document.getElementById(id);

const PRESETS = {
  fast: {
    bits: 12, size: 64, solver: "exact", lam: 0.5, frames: 120, fps: 30,
    render: "voronoi", supersample: 1, color_space: "srgb", pix_fmt: "yuv420p",
  },
  hd: {
    bits: 14, size: 128, solver: "approx", lam: 0.5, frames: 180, fps: 30,
    render: "voronoi", supersample: 2, color_space: "srgb", pix_fmt: "yuv420p",
  },
  max: {
    bits: 14, size: 128, solver: "exact", lam: 0.5, frames: 180, fps: 30,
    render: "voronoi", supersample: 2, color_space: "srgb", pix_fmt: "yuv420p",
  },
};

const PRESET_LABELS = {fast: "Quick", hd: "HD", max: "Exact"};
const RENDER_LABELS = {voronoi: "Voronoi", square: "Square"};

const TERMINAL = new Set(["done", "error", "cancelled", "interrupted"]);
const particleMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

const state = {
  token: null,
  jobId: null,
  job: null,
  pollTimer: null,
  sourceBlob: null,
  sourceUrl: null,
  targetBlob: null,
  targetUrl: null,
  sourceBits: 12,
  preset: "fast",
  userPresetId: null,
  userPresetName: null,
  presets: [],
  defaultPresetId: null,
  settingsTouched: false,
  lastFrames: 120,
  presetDialogMode: null,
  presetDialogPreset: null,
  previewTimer: null,
  previewController: null,
  previewData: null,
  tradeoffTimer: null,
  tradeoffController: null,
  tradeoffData: null,
  tradeoffSignature: null,
  particleData: null,
  particlePositions: null,
  particleVelocities: null,
  particleGoals: null,
  particleColorStyles: null,
  particleRaf: 0,
  particlePlaying: false,
  particleFinished: false,
  particleLast: 0,
  particleElapsed: 0,
  particleReduced: particleMotion.matches,
  particleWasPlaying: false,
  compareMode: "target",
  compareTargetUrl: "",
  compareSourceUrl: "",
  compareSplit: 50,
  syncing: false,
};

const gravity = {
  canvas: null,
  ctx: null,
  particles: [],
  raf: 0,
  running: false,
  wasRunning: false,
  reduced: particleMotion.matches,
  progress: 0,
  stage: "queued",
  status: "running",
  finished: false,
  last: 0,
  image: null,
};

const crop = {
  bitmap: null,
  width: 0,
  height: 0,
  zoom: 1,
  cx: 0,
  cy: 0,
  which: "target",
  dragging: false,
  lastX: 0,
  lastY: 0,
};

// --------------------------------------------------------------------- init

async function init() {
  bindEvents();
  ensureProgressSegments();
  updateLambdaLabel();
  applyPreset("fast");
  const local = $("localMeta");
  if (local) local.textContent = `LOCAL / ${location.host}`;
  try {
    const info = await fetchJson("/api/info");
    state.token = info.token;
    setAutoSourcePreview();
    updateStartState();
    schedulePreview();
    scheduleTradeoff();
    await loadPresets();
  } catch (error) {
    $("runHint").textContent = "Cannot reach the local server. Make sure foundhidden-web is running.";
    $("runHint").classList.add("warn");
  }
  loadHistory();
}

async function fetchJson(url, options) {
  const response = await fetch(url, {cache: "no-store", ...options});
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    throw new Error((data && data.error) || `HTTP ${response.status}`);
  }
  return data;
}

// ------------------------------------------------------------------ events

function bindEvents() {
  $("sourceDrop").addEventListener("click", () => $("sourceInput").click());
  $("targetDrop").addEventListener("click", () => $("targetInput").click());
  $("sourceInput").addEventListener("change", () => pickFile($("sourceInput"), "source"));
  $("targetInput").addEventListener("change", () => pickFile($("targetInput"), "target"));
  $("sourceReset").addEventListener("click", resetSource);

  for (const [id, which] of [["sourceDrop", "source"], ["targetDrop", "target"]]) {
    const zone = $(id);
    zone.addEventListener("dragover", (event) => {
      event.preventDefault();
      zone.classList.add("dragover");
    });
    zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
    zone.addEventListener("drop", (event) => {
      event.preventDefault();
      zone.classList.remove("dragover");
      const file = event.dataTransfer && event.dataTransfer.files[0];
      if (file) openCrop(file, which);
    });
  }
  window.addEventListener("dragover", (event) => event.preventDefault());
  window.addEventListener("drop", (event) => event.preventDefault());

  document.querySelectorAll(".preset").forEach((button) => {
    button.addEventListener("click", () => {
      state.settingsTouched = true;
      applyPreset(button.dataset.preset);
    });
  });
  $("savePresetBtn").addEventListener("click", () => openPresetDialog("save"));
  $("exportPresetBtn").addEventListener("click", exportPresets);
  $("tradeoffChart").addEventListener("click", onTradeoffChartClick);
  $("tradeoffChart").addEventListener("keydown", onTradeoffChartKeydown);
  $("particlePlay").addEventListener("click", toggleParticle);
  $("particleReset").addEventListener("click", () => {
    resetParticle({autoplay: !state.particleReduced});
  });
  $("compareRange").addEventListener("input", () => {
    updateCompareSplit($("compareRange").value);
  });
  document.querySelectorAll(".compare-mode").forEach((button) => {
    button.addEventListener("click", () => setCompareMode(button.dataset.compare));
  });
  if (particleMotion.addEventListener) {
    particleMotion.addEventListener("change", onParticleMotionChange);
  } else if (particleMotion.addListener) {
    particleMotion.addListener(onParticleMotionChange);
  }
  document.addEventListener("visibilitychange", onParticleVisibility);
  $("importPresetBtn").addEventListener("click", () => $("presetImportInput").click());
  $("presetImportInput").addEventListener("change", () => {
    const input = $("presetImportInput");
    const file = input.files && input.files[0];
    input.value = "";
    if (file) importPresets(file);
  });
  $("presetList").addEventListener("click", onPresetListClick);
  $("presetDialogClose").addEventListener("click", closePresetDialog);
  $("presetDialogCancel").addEventListener("click", closePresetDialog);
  $("presetForm").addEventListener("submit", onPresetDialogSubmit);

  const onParamChanged = () => {
    if (state.syncing) return;
    state.settingsTouched = true;
    markCustom();
    refreshSettings();
  };
  const advanced = [
    "gridSelect", "solverSelect", "lambdaRange", "lambdaAuto", "framesInput",
    "fpsSelect", "renderSelect", "supersampleSelect", "colorSpaceSelect", "pixFmtSelect",
  ];
  for (const id of advanced) {
    $(id).addEventListener("input", onParamChanged);
    $(id).addEventListener("change", onParamChanged);
  }
  $("outputMode").addEventListener("change", () => {
    if ($("outputMode").value === "still") {
      const frames = Number($("framesInput").value);
      if (Number.isInteger(frames) && frames > 0) state.lastFrames = frames;
    } else if (Number($("framesInput").value) === 0) {
      $("framesInput").value = String(state.lastFrames);
    }
    updateOutputModeUI();
    onParamChanged();
  });
  $("gridSelect").addEventListener("change", () => {
    if (!state.sourceBlob) setAutoSourcePreview();
  });

  $("startBtn").addEventListener("click", startJob);
  $("cancelBtn").addEventListener("click", cancelJob);

  $("cropCancel").addEventListener("click", closeCrop);
  $("cropClose").addEventListener("click", closeCrop);
  $("cropConfirm").addEventListener("click", confirmCrop);
  $("zoomRange").addEventListener("input", () => {
    crop.zoom = Number($("zoomRange").value);
    clampCrop();
    drawCrop();
  });

  const stage = $("cropStage");
  stage.addEventListener("pointerdown", (event) => {
    if (!crop.bitmap) return;
    crop.dragging = true;
    crop.lastX = event.clientX;
    crop.lastY = event.clientY;
    stage.setPointerCapture(event.pointerId);
  });
  stage.addEventListener("pointermove", (event) => {
    if (!crop.dragging || !crop.bitmap) return;
    const rect = stage.getBoundingClientRect();
    const side = currentCropSide();
    const scale = side / rect.width;
    crop.cx -= (event.clientX - crop.lastX) * scale;
    crop.cy -= (event.clientY - crop.lastY) * scale;
    crop.lastX = event.clientX;
    crop.lastY = event.clientY;
    clampCrop();
    drawCrop();
  });
  stage.addEventListener("pointerup", () => { crop.dragging = false; });
  stage.addEventListener("pointercancel", () => { crop.dragging = false; });
  stage.addEventListener("wheel", (event) => {
    if (!crop.bitmap) return;
    event.preventDefault();
    const factor = event.deltaY < 0 ? 1.08 : 1 / 1.08;
    crop.zoom = Math.min(4, Math.max(1, crop.zoom * factor));
    $("zoomRange").value = String(crop.zoom);
    clampCrop();
    drawCrop();
  }, {passive: false});

  $("resultVideo").addEventListener("error", () => {
    $("videoNote").hidden = false;
  });

  $("cropDialog").addEventListener("close", () => {
    if (crop.bitmap && crop.bitmap.close) crop.bitmap.close();
    crop.bitmap = null;
    crop.dragging = false;
  });
}

// ------------------------------------------------------------------ images

function pickFile(input, which) {
  const file = input.files && input.files[0];
  input.value = "";
  if (!file) return;
  if (!file.type.startsWith("image/")) {
    notify("Choose a PNG, JPEG or WebP image.");
    return;
  }
  if (file.size > 32 * 1024 * 1024) {
    notify("This image exceeds 32 MB. Compress it and try again.");
    return;
  }
  openCrop(file, which);
}

async function openCrop(file, which) {
  try {
    let bitmap;
    try {
      bitmap = await createImageBitmap(file, {imageOrientation: "from-image"});
    } catch {
      bitmap = await loadImageElement(file);
    }
    const width = bitmap.width || bitmap.naturalWidth;
    const height = bitmap.height || bitmap.naturalHeight;
    if (!width || !height) throw new Error("empty image");
    if (width * height > 4096 * 4096) {
      if (bitmap.close) bitmap.close();
      notify("This image has more than 4096 × 4096 pixels. Resize it and try again.");
      return;
    }
    crop.bitmap = bitmap;
    crop.width = width;
    crop.height = height;
    crop.zoom = 1;
    crop.cx = width / 2;
    crop.cy = height / 2;
    crop.which = which;
    $("zoomRange").value = "1";
    clampCrop();
    drawCrop();
    $("cropDialog").showModal();
  } catch (error) {
    notify("Could not read this image. Try another file.");
  }
}

function loadImageElement(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => {
      URL.revokeObjectURL(url);
      resolve(image);
    };
    image.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("image decode failed"));
    };
    image.src = url;
  });
}

function currentCropSide() {
  return Math.min(crop.width, crop.height) / crop.zoom;
}

function clampCrop() {
  const side = currentCropSide();
  const half = side / 2;
  crop.cx = Math.min(Math.max(crop.cx, half), crop.width - half);
  crop.cy = Math.min(Math.max(crop.cy, half), crop.height - half);
}

function drawCrop() {
  const canvas = $("cropCanvas");
  const ctx = canvas.getContext("2d");
  const side = currentCropSide();
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(
    crop.bitmap,
    crop.cx - side / 2, crop.cy - side / 2, side, side,
    0, 0, canvas.width, canvas.height,
  );
}

function closeCrop() {
  $("cropDialog").close();
}

async function confirmCrop() {
  if (!crop.bitmap) return;
  const button = $("cropConfirm");
  button.disabled = true;
  try {
    const out = document.createElement("canvas");
    out.width = 1024;
    out.height = 1024;
    const ctx = out.getContext("2d");
    const side = currentCropSide();
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(
      crop.bitmap,
      crop.cx - side / 2, crop.cy - side / 2, side, side,
      0, 0, out.width, out.height,
    );
    const blob = await new Promise((resolve) => out.toBlob(resolve, "image/png"));
    if (!blob) throw new Error("canvas export failed");
    if (crop.which === "source") {
      setSource(blob, "Custom");
    } else {
      setTarget(blob, "Target image");
    }
    $("cropDialog").close();
  } catch (error) {
    notify("Could not export the crop. Try again.");
  } finally {
    button.disabled = false;
  }
}

function setAutoSourcePreview() {
  state.sourceBlob = null;
  if (state.sourceUrl) URL.revokeObjectURL(state.sourceUrl);
  state.sourceUrl = null;
  state.sourceBits = Number($("gridSelect").value.split(",")[0]);
  const image = $("sourcePreview");
  image.src = `/api/source-preview?bits=${state.sourceBits}`;
  image.hidden = false;
  $("sourceEmpty").hidden = true;
  $("sourceReset").hidden = true;
  $("sourceNote").textContent = "Each color appears once";
}

function setSource(blob, label) {
  if (state.sourceUrl) URL.revokeObjectURL(state.sourceUrl);
  state.sourceBlob = blob;
  state.sourceUrl = URL.createObjectURL(blob);
  const image = $("sourcePreview");
  image.src = state.sourceUrl;
  image.hidden = false;
  $("sourceEmpty").hidden = true;
  $("sourceReset").hidden = false;
  $("sourceNote").textContent = `${label} · Colors may repeat`;
  updateStartState();
  schedulePreview();
  scheduleTradeoff();
}

function resetSource() {
  setAutoSourcePreview();
  updateStartState();
  schedulePreview();
  scheduleTradeoff();
}

function setTarget(blob, label) {
  if (state.targetUrl) URL.revokeObjectURL(state.targetUrl);
  state.targetBlob = blob;
  state.targetUrl = URL.createObjectURL(blob);
  const image = $("targetPreview");
  image.src = state.targetUrl;
  image.hidden = false;
  $("targetEmpty").hidden = true;
  $("targetNote").textContent = `${label} · Square crop`;
  updateStartState();
  schedulePreview();
  scheduleTradeoff();
}

// ---------------------------------------------------------------- settings

function applyPreset(name) {
  const preset = PRESETS[name];
  if (!preset) return;
  applyConfig(preset, {builtinId: name});
}

function setSelectValue(selectId, value, label) {
  const select = $(selectId);
  const text = String(value);
  if (![...select.options].some((option) => option.value === text)) {
    const option = document.createElement("option");
    option.value = text;
    option.textContent = label;
    select.append(option);
  }
  select.value = text;
}

function updateOutputModeUI() {
  const still = $("outputMode").value === "still";
  for (const id of [
    "framesInput", "fpsSelect", "renderSelect", "supersampleSelect", "pixFmtSelect",
  ]) {
    $(id).disabled = still;
  }
}

function applyConfig(config, {builtinId = null, userPreset = null} = {}) {
  state.syncing = true;
  setSelectValue(
    "gridSelect",
    `${config.bits},${config.size}`,
    `${config.bits}-bit · ${config.size}×${config.size}`,
  );
  $("solverSelect").value = config.solver;
  const lam = config.lam === "auto" ? 0.5 : Number(config.lam);
  $("lambdaRange").value = String(Number.isFinite(lam) ? lam : 0.5);
  $("lambdaAuto").checked = config.lam === "auto";
  const still = Number(config.frames) === 0;
  if (!still) state.lastFrames = Number(config.frames) || 120;
  $("outputMode").value = still ? "still" : "video";
  $("framesInput").value = String(still ? state.lastFrames : config.frames);
  updateOutputModeUI();
  setSelectValue("fpsSelect", config.fps, `${config.fps} fps`);
  $("renderSelect").value = config.render;
  $("supersampleSelect").value = String(config.supersample);
  $("colorSpaceSelect").value = config.color_space;
  $("pixFmtSelect").value = config.pix_fmt;
  state.syncing = false;
  state.preset = builtinId;
  state.userPresetId = userPreset ? userPreset.id : null;
  state.userPresetName = userPreset ? userPreset.name : null;
  updatePresetButtons();
  updatePresetBadge();
  refreshSettings();
  if (!state.sourceBlob) setAutoSourcePreview();
}

function applyUserPreset(preset) {
  state.settingsTouched = true;
  applyConfig(preset.config, {userPreset: preset});
}

function markCustom() {
  state.preset = null;
  state.userPresetId = null;
  state.userPresetName = null;
  updatePresetButtons();
  updatePresetBadge();
}

function updatePresetButtons() {
  document.querySelectorAll(".preset").forEach((button) => {
    const active = button.dataset.preset === state.preset;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  document.querySelectorAll(".saved-item").forEach((item) => {
    item.classList.toggle("active", item.dataset.id === state.userPresetId);
  });
}

function updatePresetBadge() {
  const badge = $("presetCurrent");
  if (!badge) return;
  const label = state.preset
    ? `Preset · ${PRESET_LABELS[state.preset]}`
    : state.userPresetName ? `Preset · ${state.userPresetName}` : null;
  badge.textContent = label || "Custom settings";
  badge.classList.toggle("custom", !label);
}

function refreshSettings() {
  updateLambdaLabel();
  updateSpecStrip();
  updateConfigSummary();
  updateStartState();
  schedulePreview();
  scheduleTradeoff();
}

// ------------------------------------------------------------ preset library

async function loadPresets({applyDefault = true} = {}) {
  try {
    const data = await fetchJson("/api/presets");
    state.presets = Array.isArray(data.presets) ? data.presets : [];
    state.defaultPresetId = data.default || null;
    if (data.error) notify(`Preset library: ${data.error}`);
    renderPresetList();
    if (applyDefault && !state.settingsTouched && state.defaultPresetId) {
      const preset = state.presets.find((item) => item.id === state.defaultPresetId);
      if (preset) {
        if (preset.builtin) applyConfig(preset.config, {builtinId: preset.id});
        else applyConfig(preset.config, {userPreset: preset});
      }
    }
  } catch (error) {
    // The built-in presets remain usable if the library endpoint is unavailable.
  }
}

function presetSummary(config) {
  const solver = config.solver === "approx" ? "Sinkhorn" : "LAP";
  return `${config.bits}-bit · ${config.size}×${config.size} · ${solver}`;
}

function savedAction(action, label, preset) {
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.action = action;
  button.dataset.id = preset.id;
  button.textContent = label;
  button.setAttribute("aria-label", action === "default"
    ? `Set ${preset.name} as default`
    : `${label} ${preset.name}`);
  if (action === "default" && preset.default) button.classList.add("is-default");
  return button;
}

function makeSavedPreset(preset) {
  const item = document.createElement("div");
  item.className = "saved-item";
  item.dataset.id = preset.id;
  if (state.userPresetId === preset.id) item.classList.add("active");

  const apply = document.createElement("button");
  apply.type = "button";
  apply.className = "saved-apply";
  apply.dataset.action = "apply";
  apply.dataset.id = preset.id;
  const name = document.createElement("strong");
  name.textContent = preset.name;
  const meta = document.createElement("small");
  meta.textContent = presetSummary(preset.config);
  apply.append(name, meta);

  const actions = document.createElement("div");
  actions.className = "saved-actions";
  actions.append(
    savedAction("default", preset.default ? "Default" : "Set default", preset),
    savedAction("rename", "Rename", preset),
    savedAction("delete", "Delete", preset),
  );
  item.append(apply, actions);
  return item;
}

function renderPresetList() {
  const users = state.presets.filter((item) => !item.builtin);
  $("presetList").replaceChildren(...users.map(makeSavedPreset));
  $("presetEmpty").hidden = users.length > 0;
}

function onPresetListClick(event) {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const preset = state.presets.find((item) => item.id === button.dataset.id);
  if (!preset) return;
  if (button.dataset.action === "apply") applyUserPreset(preset);
  else if (button.dataset.action === "default") setDefaultPreset(preset);
  else if (button.dataset.action === "rename") openPresetDialog("rename", preset);
  else if (button.dataset.action === "delete") openPresetDialog("delete", preset);
}

async function exportPresets() {
  try {
    const response = await fetch("/api/presets/export", {
      headers: {"X-FoundHidden-Token": state.token},
    });
    if (!response.ok) {
      let message = `HTTP ${response.status}`;
      try {
        const data = await response.json();
        message = data.error || message;
      } catch {
        // Keep the HTTP status.
      }
      throw new Error(message);
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "foundhidden-presets.json";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    notify("Presets exported.");
  } catch (error) {
    notify(`Export failed: ${error.message}`);
  }
}

async function importPresets(file) {
  try {
    let payload;
    try {
      payload = JSON.parse(await file.text());
    } catch {
      throw new Error("This file is not valid JSON.");
    }
    const data = await fetchJson("/api/presets/import?mode=rename", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-FoundHidden-Token": state.token,
      },
      body: JSON.stringify(payload),
    });
    await loadPresets({applyDefault: false});
    const report = data.report || {};
    notify(
      `Imported: ${report.imported || 0}, renamed: ${report.renamed || 0}, ` +
      `skipped: ${report.skipped || 0}, overwritten: ${report.overwritten || 0}.`
    );
  } catch (error) {
    notify(`Import failed: ${error.message}`);
  }
}

async function setDefaultPreset(preset) {
  try {
    await fetchJson(`/api/presets/${preset.id}/default`, {
      method: "POST",
      headers: {"X-FoundHidden-Token": state.token},
    });
    await loadPresets({applyDefault: false});
    notify(`Default preset: ${preset.name}`);
  } catch (error) {
    notify(`Could not set the default preset: ${error.message}`);
  }
}

function openPresetDialog(mode, preset = null) {
  state.presetDialogMode = mode;
  state.presetDialogPreset = preset;
  const dialog = $("presetDialog");
  const nameRow = $("presetNameRow");
  const nameInput = $("presetNameInput");
  const confirm = $("presetDialogConfirm");
  $("presetDialogError").hidden = true;

  if (mode === "save") {
    $("presetDialogTitle").textContent = "Save preset";
    $("presetDialogText").textContent = "Give these settings a name to reuse them later.";
    nameRow.hidden = false;
    nameInput.value = "My preset";
    confirm.textContent = "Save";
  } else if (mode === "rename") {
    $("presetDialogTitle").textContent = "Rename preset";
    $("presetDialogText").textContent = `Enter a new name for “${preset.name}”.`;
    nameRow.hidden = false;
    nameInput.value = preset.name;
    confirm.textContent = "Rename";
  } else {
    $("presetDialogTitle").textContent = "Delete preset";
    $("presetDialogText").textContent = `Delete “${preset.name}”? This cannot be undone.`;
    nameRow.hidden = true;
    confirm.textContent = "Delete";
  }

  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
  if (mode !== "delete") {
    nameInput.focus();
    nameInput.select();
  }
}

function closePresetDialog() {
  const dialog = $("presetDialog");
  if (typeof dialog.close === "function") dialog.close();
  else dialog.removeAttribute("open");
  state.presetDialogMode = null;
  state.presetDialogPreset = null;
}

function showPresetDialogError(message) {
  const error = $("presetDialogError");
  error.hidden = false;
  error.textContent = message;
}

async function onPresetDialogSubmit(event) {
  event.preventDefault();
  const mode = state.presetDialogMode;
  const preset = state.presetDialogPreset;
  const name = $("presetNameInput").value.trim();
  const confirm = $("presetDialogConfirm");
  $("presetDialogError").hidden = true;

  if (mode !== "delete" && !name) {
    showPresetDialogError("Enter a preset name.");
    return;
  }
  if (mode === "save") {
    const configError = validateConfig(readConfig());
    if (configError) {
      showPresetDialogError(configError);
      return;
    }
  }

  confirm.disabled = true;
  try {
    if (mode === "save") {
      const data = await fetchJson("/api/presets", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-FoundHidden-Token": state.token,
        },
        body: JSON.stringify({name, config: readConfig()}),
      });
      state.settingsTouched = true;
      state.preset = null;
      state.userPresetId = data.preset.id;
      state.userPresetName = data.preset.name;
      updatePresetButtons();
      updatePresetBadge();
      notify(`Saved preset: ${data.preset.name}`);
    } else if (mode === "rename") {
      const data = await fetchJson(`/api/presets/${preset.id}`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          "X-FoundHidden-Token": state.token,
        },
        body: JSON.stringify({name}),
      });
      if (state.userPresetId === preset.id) {
        state.userPresetName = data.preset.name;
        updatePresetBadge();
      }
      notify(`Renamed to: ${data.preset.name}`);
    } else {
      await fetchJson(`/api/presets/${preset.id}`, {
        method: "DELETE",
        headers: {"X-FoundHidden-Token": state.token},
      });
      if (state.userPresetId === preset.id) {
        state.userPresetId = null;
        state.userPresetName = null;
        updatePresetBadge();
      }
      notify(`Deleted preset: ${preset.name}`);
    }
    closePresetDialog();
    await loadPresets({applyDefault: false});
  } catch (error) {
    showPresetDialogError(error.message);
  } finally {
    confirm.disabled = false;
  }
}

function updateLambdaLabel() {
  const auto = $("lambdaAuto").checked;
  $("lambdaRange").disabled = auto;
  $("lambdaValue").textContent = auto ? "auto" : Number($("lambdaRange").value).toFixed(2);
}

function readConfig() {
  const [bits, size] = $("gridSelect").value.split(",").map(Number);
  return {
    bits,
    size,
    solver: $("solverSelect").value,
    lam: $("lambdaAuto").checked ? "auto" : Number($("lambdaRange").value),
    frames: $("outputMode").value === "still" ? 0 : Number($("framesInput").value),
    fps: Number($("fpsSelect").value),
    render: $("renderSelect").value,
    supersample: Number($("supersampleSelect").value),
    color_space: $("colorSpaceSelect").value,
    pix_fmt: $("pixFmtSelect").value,
  };
}

function validateConfig(config) {
  if (config.bits !== 12 && config.bits !== 14) {
    return "Choose a bit depth of 12 or 14.";
  }
  const limit = config.bits === 12 ? 4096 : 16384;
  const maxSide = Math.floor(Math.sqrt(limit));
  if (!Number.isInteger(config.size) || config.size < 2 || config.size > maxSide) {
    return `Grid size must be a whole number from 2 to ${maxSide}.`;
  }
  if (config.solver !== "exact" && config.solver !== "approx") {
    return "Choose Exact (LAP) or Approx (Sinkhorn).";
  }
  if (config.lam !== "auto" && (
    !Number.isFinite(config.lam) || config.lam < 0 || config.lam > 20
  )) {
    return "Set λ between 0 and 20 or enable auto-calibration.";
  }
  const still = $("outputMode").value === "still";
  if (
    !Number.isInteger(config.frames)
    || config.frames < 0
    || config.frames > 600
    || (config.frames === 0 && !still)
  ) {
    return "Enter a whole number from 1 to 600 frames. Only stills can use 0.";
  }
  if (!Number.isInteger(config.fps) || config.fps < 1 || config.fps > 60) {
    return "Enter a frame rate from 1 to 60 fps.";
  }
  if (config.render !== "square" && config.render !== "voronoi") {
    return "Choose Voronoi or square cells.";
  }
  if (![1, 2, 3].includes(config.supersample)) {
    return "Choose 1×, 2× or 3× supersampling.";
  }
  if (config.color_space !== "srgb" && config.color_space !== "oklab") {
    return "Choose sRGB or Oklab.";
  }
  if (config.pix_fmt !== "yuv420p" && config.pix_fmt !== "yuv444p") {
    return "Choose yuv420p or yuv444p.";
  }
  return "";
}

function updateSpecStrip() {
  const config = readConfig();
  const side = Number.isFinite(config.size) ? config.size : "—";
  const colors = Number.isFinite(config.size)
    ? (config.size * config.size).toLocaleString("en-US")
    : "—";
  const lambda = config.lam === "auto"
    ? "λ auto"
    : Number.isFinite(config.lam) ? `λ ${Number(config.lam).toFixed(2)}` : "λ —";
  const frames = Number.isFinite(config.frames) ? config.frames : "—";
  const values = [
    `${config.bits}-bit`,
    `${side} × ${side}`,
    `${colors} colors`,
    config.solver === "approx" ? "Sinkhorn" : "LAP",
    lambda,
    config.frames === 0 ? "Still only" : RENDER_LABELS[config.render],
    config.frames !== 0 && config.supersample > 1 ? `${config.supersample}× SS` : null,
    config.frames === 0 ? null : `${frames} fr`,
  ].filter(Boolean);
  $("taglineColors").textContent = colors;
  $("specValues").replaceChildren(...values.map((value) => {
    const span = document.createElement("span");
    span.textContent = value;
    return span;
  }));
}

function updateConfigSummary() {
  const config = readConfig();
  const side = Number.isFinite(config.size) ? config.size : "—";
  const lambda = config.lam === "auto"
    ? "auto"
    : Number.isFinite(config.lam) ? Number(config.lam).toFixed(2) : "—";
  const frames = Number.isFinite(config.frames) ? config.frames : "—";
  const fps = Number.isFinite(config.fps) ? config.fps : "—";
  const still = config.frames === 0;
  const rows = [
    ["Grid", `${config.bits}-bit · ${side} × ${side}`],
    ["Solver", config.solver === "approx" ? "Sinkhorn" : "LAP"],
    ["λ", lambda],
    ["Output", still ? "Still only" : `${frames} @ ${fps} fps`],
    ["Rendering", still ? "—" : `${RENDER_LABELS[config.render]}${config.supersample > 1 ? ` · ${config.supersample}× SS` : ""}`],
    ["Color space", config.color_space === "oklab" ? "Oklab" : "sRGB"],
    ["Pixel format", still ? "—" : config.pix_fmt],
  ];
  $("configSummary").replaceChildren(...rows.map(([label, value]) => {
    const row = document.createElement("div");
    row.className = "config-row";
    const name = document.createElement("span");
    name.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = value;
    row.append(name, strong);
    return row;
  }));

  const warnings = [];
  if (config.bits === 14 && config.solver === "exact") {
    warnings.push("A 14-bit exact solve takes about 25 min and peaks at 4.6 GB of RAM. The run will fail if memory runs out.");
  }
  if (!still && config.pix_fmt === "yuv444p") {
    warnings.push("Some browsers cannot play yuv444p. Download the MP4 and play it locally.");
  }
  const warning = $("configWarning");
  warning.hidden = warnings.length === 0;
  warning.textContent = warnings.join(" ");
}

function setPreviewStatus(text, kind = "") {
  const status = $("previewStatus");
  status.textContent = text;
  status.classList.toggle("busy", kind === "busy");
  status.classList.toggle("error", kind === "error");
}

function clearPreview() {
  if (state.previewTimer) {
    clearTimeout(state.previewTimer);
    state.previewTimer = null;
  }
  if (state.previewController) {
    state.previewController.abort();
    state.previewController = null;
  }
  state.previewData = null;
  const image = $("previewImage");
  image.hidden = true;
  image.removeAttribute("src");
  $("previewEmpty").hidden = false;
  $("previewMetrics").replaceChildren();
  setPreviewStatus("Awaiting target");
  clearParticle();
}

function schedulePreview(delay = 250) {
  if (state.previewTimer) {
    clearTimeout(state.previewTimer);
    state.previewTimer = null;
  }
  if (state.previewController) {
    state.previewController.abort();
    state.previewController = null;
  }
  if (!state.targetBlob || !state.token) {
    clearPreview();
    return;
  }
  const error = validateConfig(readConfig());
  if (error) {
    state.previewData = null;
    $("previewImage").hidden = true;
    $("previewEmpty").hidden = false;
    $("previewMetrics").replaceChildren();
    setPreviewStatus("Invalid settings", "error");
    return;
  }
  setPreviewStatus("Updating…");
  state.previewTimer = setTimeout(runPreview, delay);
}

async function runPreview() {
  state.previewTimer = null;
  if (!state.targetBlob || !state.token) return;
  const controller = new AbortController();
  state.previewController = controller;
  const form = new FormData();
  form.append("target", state.targetBlob, "target.png");
  if (state.sourceBlob) form.append("source", state.sourceBlob, "source.png");
  form.append("config", JSON.stringify(readConfig()));
  setPreviewStatus("Computing…", "busy");
  try {
    const data = await fetchJson("/api/preview", {
      method: "POST",
      headers: {"X-FoundHidden-Token": state.token},
      body: form,
      signal: controller.signal,
    });
    if (state.previewController !== controller) return;
    state.previewData = data;
    renderPreview(data);
  } catch (error) {
    if (controller.signal.aborted || state.previewController !== controller) return;
    setPreviewStatus("Preview unavailable", "error");
    const item = document.createElement("p");
    item.className = "hint warn";
    item.textContent = error.message;
    $("previewMetrics").replaceChildren(item);
    clearParticle();
  } finally {
    if (state.previewController === controller) state.previewController = null;
  }
}

function renderPreview(data) {
  const image = $("previewImage");
  image.src = data.image;
  image.hidden = false;
  $("previewEmpty").hidden = true;
  const lambda = data.lambda_mode === "auto"
    ? `auto → ${Number(data.lambda).toFixed(2)}`
    : Number(data.lambda).toFixed(2);
  const rows = [
    ["Color MSE", Number(data.mse).toFixed(1)],
    ["RMSE", Number(data.rmse).toFixed(1)],
    ["MSD", Number(data.movement).toFixed(4)],
    ["λ", lambda],
    ["Solver", data.solver === "approx" ? "Sinkhorn" : "LAP"],
    ["Color space", data.color_space === "oklab" ? "Oklab" : "sRGB"],
  ];
  $("previewMetrics").replaceChildren(...rows.map(([label, value]) => {
    const row = document.createElement("div");
    row.className = "preview-metric";
    const name = document.createElement("span");
    name.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = value;
    row.append(name, strong);
    return row;
  }));
  const timing = Number(data.elapsed_ms).toFixed(0);
  setPreviewStatus(data.cached ? "Cached" : `Done · ${timing} ms`);
  setParticleData(data);
}

function setTradeoffStatus(text, kind = "") {
  const status = $("tradeoffStatus");
  status.textContent = text;
  status.classList.toggle("busy", kind === "busy");
  status.classList.toggle("error", kind === "error");
}

function tradeoffSignature() {
  const config = readConfig();
  return [
    state.targetUrl || "",
    state.sourceUrl || "",
    config.bits,
    config.solver,
    config.lam,
    config.color_space,
  ].join("|");
}

function clearTradeoff() {
  if (state.tradeoffTimer) {
    clearTimeout(state.tradeoffTimer);
    state.tradeoffTimer = null;
  }
  if (state.tradeoffController) {
    state.tradeoffController.abort();
    state.tradeoffController = null;
  }
  state.tradeoffData = null;
  state.tradeoffSignature = null;
  $("tradeoffChart").replaceChildren();
  $("tradeoffChips").replaceChildren();
  setTradeoffStatus("Awaiting target");
}

function scheduleTradeoff(delay = 450) {
  if (state.tradeoffTimer) {
    clearTimeout(state.tradeoffTimer);
    state.tradeoffTimer = null;
  }
  if (state.tradeoffController) {
    state.tradeoffController.abort();
    state.tradeoffController = null;
  }
  if (!state.targetBlob || !state.token) {
    clearTradeoff();
    return;
  }
  const error = validateConfig(readConfig());
  if (error) {
    clearTradeoff();
    setTradeoffStatus("Invalid settings", "error");
    return;
  }
  const signature = tradeoffSignature();
  if (signature === state.tradeoffSignature && state.tradeoffData) {
    return;
  }
  state.tradeoffSignature = signature;
  setTradeoffStatus("Updating…");
  state.tradeoffTimer = setTimeout(() => runTradeoff(signature), delay);
}

async function runTradeoff(signature) {
  state.tradeoffTimer = null;
  if (signature !== state.tradeoffSignature || !state.targetBlob || !state.token) {
    return;
  }
  const controller = new AbortController();
  state.tradeoffController = controller;
  const form = new FormData();
  form.append("target", state.targetBlob, "target.png");
  if (state.sourceBlob) form.append("source", state.sourceBlob, "source.png");
  form.append("config", JSON.stringify(readConfig()));
  setTradeoffStatus("Computing…", "busy");
  try {
    const data = await fetchJson("/api/preview/tradeoff", {
      method: "POST",
      headers: {"X-FoundHidden-Token": state.token},
      body: form,
      signal: controller.signal,
    });
    if (state.tradeoffController !== controller || signature !== state.tradeoffSignature) {
      return;
    }
    state.tradeoffData = data;
    renderTradeoff(data);
  } catch (error) {
    if (controller.signal.aborted || state.tradeoffController !== controller) return;
    setTradeoffStatus("Chart unavailable", "error");
  } finally {
    if (state.tradeoffController === controller) state.tradeoffController = null;
  }
}

function tradeoffNumber(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return number >= 100 ? number.toFixed(0) : number.toFixed(2);
}

function tradeoffLambda(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return number.toFixed(2).replace(/\.?0+$/, "");
}

function setLambdaFromCurve(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return;
  const range = $("lambdaRange");
  const low = Number(range.min);
  const high = Number(range.max);
  $("lambdaAuto").checked = false;
  range.value = String(Math.min(high, Math.max(low, number)));
  state.settingsTouched = true;
  markCustom();
  refreshSettings();
}

function onTradeoffChartClick(event) {
  const group = event.target.closest("g[data-lambda]");
  if (!group) return;
  setLambdaFromCurve(group.dataset.lambda);
}

function onTradeoffChartKeydown(event) {
  if (event.key !== "Enter" && event.key !== " ") return;
  const group = event.target.closest("g[data-lambda]");
  if (!group) return;
  event.preventDefault();
  setLambdaFromCurve(group.dataset.lambda);
}

function renderTradeoff(data) {
  const chart = $("tradeoffChart");
  const namespace = "http://www.w3.org/2000/svg";
  chart.replaceChildren();
  const valid = data.points.filter(
    (point) => !point.failed
      && Number.isFinite(Number(point.movement))
      && Number.isFinite(Number(point.rmse))
  );
  if (!valid.length) {
    setTradeoffStatus("No valid points", "error");
    $("tradeoffChips").replaceChildren();
    return;
  }

  const movements = valid.map((point) => Number(point.movement));
  const errors = valid.map((point) => Number(point.rmse));
  let minX = Math.min(...movements);
  let maxX = Math.max(...movements);
  let minY = Math.min(...errors);
  let maxY = Math.max(...errors);
  const padX = Math.max((maxX - minX) * 0.08, 0.01);
  const padY = Math.max((maxY - minY) * 0.08, 1);
  minX -= padX;
  maxX += padX;
  minY -= padY;
  maxY += padY;

  const left = 38;
  const right = 306;
  const top = 14;
  const bottom = 134;
  const sx = (value) => left + ((value - minX) / (maxX - minX)) * (right - left);
  const sy = (value) => bottom - ((value - minY) / (maxY - minY)) * (bottom - top);

  const add = (tag, attributes, text) => {
    const node = document.createElementNS(namespace, tag);
    for (const [key, value] of Object.entries(attributes)) {
      node.setAttribute(key, String(value));
    }
    if (text !== undefined) node.textContent = text;
    chart.append(node);
    return node;
  };

  add("line", {x1: left, y1: bottom, x2: right, y2: bottom, class: "tradeoff-axis"});
  add("line", {x1: left, y1: top, x2: left, y2: bottom, class: "tradeoff-axis"});
  add("text", {x: right, y: 150, "text-anchor": "end", class: "tradeoff-label"}, "Mean squared displacement →");
  add("text", {x: 4, y: top + 4, class: "tradeoff-label"}, "RMSE");

  const sorted = [...valid].sort(
    (a, b) => Number(a.movement) - Number(b.movement)
  );
  add("polyline", {
    points: sorted.map((point) => `${sx(Number(point.movement))},${sy(Number(point.rmse))}`).join(" "),
    class: "tradeoff-line",
  });

  for (const point of valid) {
    const isCurrent = Math.abs(Number(point.lambda) - Number(data.current_lambda)) < 1e-6;
    const group = document.createElementNS(namespace, "g");
    group.setAttribute("class", "tradeoff-point-group");
    group.setAttribute("tabindex", "0");
    group.setAttribute("role", "button");
    group.dataset.lambda = String(point.lambda);
    const label = `λ ${tradeoffLambda(point.lambda)}, RMSE ${tradeoffNumber(point.rmse)}, MSD ${tradeoffNumber(point.movement)}`;
    group.setAttribute("aria-label", label);
    const size = isCurrent ? 8 : 6;
    const rect = document.createElementNS(namespace, "rect");
    rect.setAttribute("x", String(sx(Number(point.movement)) - size / 2));
    rect.setAttribute("y", String(sy(Number(point.rmse)) - size / 2));
    rect.setAttribute("width", String(size));
    rect.setAttribute("height", String(size));
    rect.setAttribute("class", `tradeoff-point${isCurrent ? " current" : ""}`);
    const title = document.createElementNS(namespace, "title");
    title.textContent = label;
    group.append(rect, title);
    chart.append(group);
  }

  const chips = $("tradeoffChips");
  chips.replaceChildren(...data.points.map((point) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tradeoff-chip";
    button.dataset.lambda = String(point.lambda);
    const isCurrent = Math.abs(Number(point.lambda) - Number(data.current_lambda)) < 1e-6;
    if (isCurrent) button.classList.add("active");
    const label = document.createElement("span");
    if (point.failed) {
      button.classList.add("failed");
      button.disabled = true;
      label.textContent = `λ ${tradeoffLambda(point.lambda)} ×`;
    } else {
      if (point.thumbnail) {
        const thumb = document.createElement("img");
        thumb.className = "tradeoff-thumb";
        thumb.alt = "";
        thumb.loading = "lazy";
        thumb.src = point.thumbnail;
        button.append(thumb);
      }
      label.textContent = `λ ${tradeoffLambda(point.lambda)} · RMSE ${tradeoffNumber(point.rmse)}`;
      button.addEventListener("click", () => setLambdaFromCurve(point.lambda));
    }
    button.append(label);
    return button;
  }));

  const timing = Number(data.elapsed_ms).toFixed(0);
  setTradeoffStatus(data.cached ? "Cached" : `${data.points.length} points · ${timing} ms`);
}

function particleContext() {
  const canvas = $("particleCanvas");
  const context = canvas.getContext("2d");
  if (context) context.imageSmoothingEnabled = false;
  return context;
}

function setParticleState(text) {
  $("particleState").textContent = text;
}

function setParticleButtons() {
  const play = $("particlePlay");
  const reset = $("particleReset");
  const hasData = Boolean(state.particleData);
  play.disabled = !hasData || state.particleReduced;
  reset.disabled = !hasData;
  if (!hasData) play.textContent = "Play";
  else if (state.particleReduced) play.textContent = "Static";
  else if (state.particlePlaying) play.textContent = "Pause";
  else if (state.particleFinished) play.textContent = "Replay";
  else play.textContent = "Play";
}

function clearParticle() {
  stopParticle();
  state.particleData = null;
  state.particlePositions = null;
  state.particleVelocities = null;
  state.particleGoals = null;
  state.particleColorStyles = null;
  state.particleFinished = false;
  const context = particleContext();
  if (context) {
    context.fillStyle = "#020304";
    context.fillRect(0, 0, 256, 256);
  }
  setParticleState("Awaiting preview");
  setParticleButtons();
}

function setParticleData(data) {
  if (
    !data
    || !Array.isArray(data.source_positions)
    || !Array.isArray(data.goal_positions)
    || !Array.isArray(data.colors)
    || data.source_positions.length !== data.colors.length
    || data.goal_positions.length !== data.colors.length
  ) {
    clearParticle();
    return;
  }
  const count = data.colors.length;
  state.particleData = data;
  state.particlePositions = new Float32Array(count * 2);
  state.particleVelocities = new Float32Array(count * 2);
  state.particleGoals = new Float32Array(count * 2);
  state.particleColorStyles = data.colors.map(
    ([red, green, blue]) => `rgb(${red}, ${green}, ${blue})`
  );
  for (let index = 0; index < count; index += 1) {
    state.particlePositions[index * 2] = Number(data.source_positions[index][0]);
    state.particlePositions[index * 2 + 1] = Number(data.source_positions[index][1]);
    state.particleGoals[index * 2] = Number(data.goal_positions[index][0]);
    state.particleGoals[index * 2 + 1] = Number(data.goal_positions[index][1]);
  }
  state.particleReduced = particleMotion.matches;
  resetParticle({autoplay: !state.particleReduced});
}

function resetParticle({autoplay = true} = {}) {
  stopParticle();
  if (!state.particleData) {
    setParticleButtons();
    return;
  }
  state.particlePositions.set(state.particleData.source_positions.flat());
  state.particleVelocities.fill(0);
  state.particleFinished = false;
  state.particleElapsed = 0;
  drawParticle();
  setParticleState(state.particleReduced ? "Reduced motion · Showing initial positions" : "Reset");
  setParticleButtons();
  if (autoplay && !state.particleReduced) startParticle();
}

function startParticle() {
  if (!state.particleData || state.particleReduced) {
    setParticleButtons();
    return;
  }
  if (state.particleFinished) resetParticle({autoplay: false});
  if (state.particlePlaying) return;
  state.particlePlaying = true;
  state.particleFinished = false;
  state.particleLast = 0;
  state.particleElapsed = 0;
  state.particleRaf = requestAnimationFrame(particleFrame);
  setParticleState("Playing");
  setParticleButtons();
}

function stopParticle() {
  if (state.particleRaf) cancelAnimationFrame(state.particleRaf);
  state.particleRaf = 0;
  state.particlePlaying = false;
  setParticleButtons();
}

function toggleParticle() {
  if (state.particlePlaying) {
    stopParticle();
    setParticleState("Paused");
  } else {
    startParticle();
  }
}

function particleEnergy() {
  if (!state.particlePositions || !state.particleGoals) return 0;
  let total = 0;
  for (let index = 0; index < state.particlePositions.length; index += 2) {
    const dx = state.particleGoals[index] - state.particlePositions[index];
    const dy = state.particleGoals[index + 1] - state.particlePositions[index + 1];
    total += dx * dx + dy * dy;
  }
  return total / Math.max(1, state.particlePositions.length / 2);
}

function stepParticle(dt) {
  if (!state.particlePositions || !state.particleGoals) return;
  const count = state.particlePositions.length / 2;
  const positions = state.particlePositions;
  const velocities = state.particleVelocities;
  const goals = state.particleGoals;
  const k = 40;
  const damping = 10;
  const radius = 0.05;
  const radius2 = radius * radius;
  const repel = 0.4;
  const substeps = 2;
  const h = dt / substeps;

  for (let step = 0; step < substeps; step += 1) {
    for (let index = 0; index < count; index += 1) {
      const offset = index * 2;
      const ax = (goals[offset] - positions[offset]) * k
        - velocities[offset] * damping;
      const ay = (goals[offset + 1] - positions[offset + 1]) * k
        - velocities[offset + 1] * damping;
      velocities[offset] += ax * h;
      velocities[offset + 1] += ay * h;
      positions[offset] += velocities[offset] * h;
      positions[offset + 1] += velocities[offset + 1] * h;
    }

    for (let left = 0; left < count; left += 1) {
      const lo = left * 2;
      for (let right = left + 1; right < count; right += 1) {
        const ro = right * 2;
        const dx = positions[ro] - positions[lo];
        const dy = positions[ro + 1] - positions[lo + 1];
        const distance2 = dx * dx + dy * dy;
        if (distance2 >= radius2 || distance2 < 1e-10) continue;
        const distance = Math.sqrt(distance2);
        const strength = ((radius - distance) / radius) * repel * h;
        const fx = (dx / distance) * strength;
        const fy = (dy / distance) * strength;
        velocities[lo] -= fx;
        velocities[lo + 1] -= fy;
        velocities[ro] += fx;
        velocities[ro + 1] += fy;
      }
    }

    for (let index = 0; index < positions.length; index += 1) {
      positions[index] = Math.max(0, Math.min(1, positions[index]));
    }
  }
}

function drawParticle() {
  const context = particleContext();
  if (!context) return;
  context.fillStyle = "#020304";
  context.fillRect(0, 0, 256, 256);
  if (!state.particlePositions || !state.particleGoals) return;
  const pad = 8;
  const area = 240;
  const count = state.particlePositions.length / 2;
  context.fillStyle = "rgba(109, 120, 111, 0.18)";
  for (let index = 0; index < count; index += 1) {
    const x = pad + state.particleGoals[index * 2] * area;
    const y = pad + state.particleGoals[index * 2 + 1] * area;
    context.fillRect(Math.round(x), Math.round(y), 1, 1);
  }
  for (let index = 0; index < count; index += 1) {
    const x = pad + state.particlePositions[index * 2] * area;
    const y = pad + state.particlePositions[index * 2 + 1] * area;
    context.fillStyle = state.particleColorStyles[index];
    context.fillRect(Math.round(x) - 2, Math.round(y) - 2, 5, 5);
  }
}

function particleFrame(now) {
  if (!state.particlePlaying) return;
  if (!state.particleLast) state.particleLast = now;
  const elapsed = (now - state.particleLast) / 1000;
  if (elapsed < 1 / 30) {
    state.particleRaf = requestAnimationFrame(particleFrame);
    return;
  }
  const dt = Math.min(0.05, elapsed);
  state.particleLast = now;
  state.particleElapsed += dt;
  stepParticle(dt);
  drawParticle();
  if (state.particleElapsed > 5.5 || particleEnergy() < 4e-6) {
    state.particlePlaying = false;
    state.particleFinished = true;
    state.particleRaf = 0;
    setParticleState("Settled");
    setParticleButtons();
    return;
  }
  state.particleRaf = requestAnimationFrame(particleFrame);
}

function onParticleMotionChange(event) {
  state.particleReduced = event.matches;
  gravity.reduced = event.matches;
  if (state.particleReduced) {
    stopParticle();
    drawParticle();
    setParticleState("Reduced motion · Showing initial positions");
    gravityStop();
    drawGravity();
  } else {
    setParticleState("Ready to play");
    if (!gravity.finished) gravityRun();
  }
  setParticleButtons();
}

function onParticleVisibility() {
  if (document.hidden) {
    state.particleWasPlaying = state.particlePlaying;
    if (state.particlePlaying) {
      stopParticle();
      setParticleState("Paused while tab is hidden");
    }
    if (gravity.running) {
      gravity.wasRunning = true;
      gravityStop();
    }
  } else {
    if (state.particleWasPlaying) {
      state.particleWasPlaying = false;
      startParticle();
    }
    if (gravity.wasRunning) {
      gravity.wasRunning = false;
      gravityRun();
    }
  }
}

const GRAVITY_COLORS = [
  "#ff5a36", "#ff9a4c", "#ffd27a", "#74e4ff", "#86e0a1", "#f2eee3",
];
const GRAVITY_STAGE_PROGRESS = {
  queued: 0,
  loading: 0.05,
  lambda: 0.1,
  assignment: 0.16,
  assigned: 0.3,
  static: 0.4,
  simulate: 0.5,
  rendering: 0.72,
  encoding: 0.94,
  done: 1,
};

function ensureGravity() {
  if (gravity.ctx) return true;
  const canvas = $("gravityCanvas");
  if (!canvas) return false;
  const context = canvas.getContext("2d");
  if (!context) return false;
  context.imageSmoothingEnabled = false;
  gravity.canvas = canvas;
  gravity.ctx = context;
  return true;
}

function gravityParticles() {
  const count = 96;
  const colors = state.previewData && Array.isArray(state.previewData.colors)
    ? state.previewData.colors
    : null;
  gravity.particles = Array.from({length: count}, (_, index) => {
    const color = colors
      ? colors[Math.floor((index * colors.length) / count)]
      : null;
    return {
      angle: Math.random() * Math.PI * 2,
      speed: 0.35 + Math.random() * 1.1,
      radius: 0.55 + Math.random() * 0.45,
      color: color
        ? `rgb(${color[0]}, ${color[1]}, ${color[2]})`
        : GRAVITY_COLORS[index % GRAVITY_COLORS.length],
    };
  });
}

function gravityRun() {
  if (gravity.running || gravity.finished || gravity.reduced) {
    drawGravity();
    return;
  }
  gravity.running = true;
  gravity.last = 0;
  gravity.raf = requestAnimationFrame(gravityFrame);
}

function gravityStop() {
  if (gravity.raf) cancelAnimationFrame(gravity.raf);
  gravity.raf = 0;
  gravity.running = false;
}

function gravityStart() {
  if (!ensureGravity()) return;
  gravityStop();
  gravity.finished = false;
  gravity.status = "running";
  gravity.stage = "queued";
  gravity.progress = 0;
  gravity.image = null;
  gravity.reduced = particleMotion.matches;
  gravityParticles();
  gravityRun();
}

function gravitySet(progress = {}, stage = "queued", status = "running") {
  if (!ensureGravity()) return;
  gravity.stage = stage;
  gravity.status = status;
  if (progress.mode === "determinate") {
    gravity.progress = Math.max(0, Math.min(1, Number(progress.value) || 0));
  } else {
    gravity.progress = Math.max(
      gravity.progress,
      GRAVITY_STAGE_PROGRESS[stage] || gravity.progress
    );
  }
  if (gravity.reduced || !gravity.running) drawGravity();
}

function gravityFinish(status, imageUrl = null) {
  if (!ensureGravity()) return;
  gravityStop();
  gravity.finished = true;
  gravity.status = status;
  if (status === "done") gravity.progress = 1;
  if (status === "done" && imageUrl) {
    const image = new Image();
    image.onload = () => {
      gravity.image = image;
      drawGravity();
    };
    image.src = imageUrl;
  }
  drawGravity();
}

function gravityFrame(now) {
  if (!gravity.running) return;
  if (!gravity.last) gravity.last = now;
  const elapsed = (now - gravity.last) / 1000;
  if (elapsed < 1 / 24) {
    gravity.raf = requestAnimationFrame(gravityFrame);
    return;
  }
  const dt = Math.min(0.08, elapsed);
  gravity.last = now;
  const target = 0.82 - 0.68 * gravity.progress;
  for (const particle of gravity.particles) {
    particle.angle += particle.speed * dt * (0.8 + gravity.progress * 1.6);
    particle.radius += (target - particle.radius) * Math.min(1, dt * 2.2);
    if (particle.radius < 0.1 && gravity.progress < 0.97) {
      particle.radius = 0.9 + Math.random() * 0.12;
      particle.angle = Math.random() * Math.PI * 2;
    }
  }
  drawGravity();
  gravity.raf = requestAnimationFrame(gravityFrame);
}

function drawGravity() {
  if (!ensureGravity()) return;
  const context = gravity.ctx;
  const width = 320;
  const height = 120;
  const cx = 160;
  const cy = 60;
  const maxR = 46;
  context.fillStyle = "#05070a";
  context.fillRect(0, 0, width, height);

  const ring = gravity.status === "error"
    ? "#ff7b6b"
    : gravity.status === "cancelled" || gravity.status === "interrupted"
      ? "#6d786f"
      : "#ff9a4c";
  for (let index = 0; index < 120; index += 1) {
    const angle = (index / 120) * Math.PI * 2;
    const x = Math.round(cx + Math.cos(angle) * 34);
    const y = Math.round(cy + Math.sin(angle) * 11);
    context.fillStyle = index % 7 === 0 ? "#ffd27a" : ring;
    context.fillRect(x, y, 1, 1);
  }

  const holeRadius = 12;
  for (let y = -holeRadius; y <= holeRadius; y += 1) {
    const span = Math.sqrt(Math.max(0, holeRadius * holeRadius - y * y));
    context.fillStyle = "#010306";
    context.fillRect(Math.round(cx - span), Math.round(cy + y),
      Math.round(span * 2) + 1, 1);
  }
  for (let index = 0; index < 80; index += 1) {
    const angle = (index / 80) * Math.PI * 2;
    context.fillStyle = index % 5 === 0 ? "#fff0c4" : "#ffb15c";
    context.fillRect(Math.round(cx + Math.cos(angle) * 14),
      Math.round(cy + Math.sin(angle) * 14), 1, 1);
  }

  if (gravity.finished && gravity.image && gravity.status === "done") {
    context.drawImage(gravity.image, cx - 40, cy - 40, 80, 80);
    return;
  }

  for (const particle of gravity.particles) {
    const x = cx + Math.cos(particle.angle) * particle.radius * maxR;
    const y = cy + Math.sin(particle.angle) * particle.radius * maxR * 0.52;
    context.fillStyle = particle.color;
    context.fillRect(Math.round(x), Math.round(y), 2, 2);
  }
}

function updateStartState() {
  const busy = state.jobId !== null;
  const error = validateConfig(readConfig());
  $("startBtn").disabled = busy || !state.token || !state.targetBlob || Boolean(error);
  $("runHint").classList.toggle("warn", Boolean(error) || !state.token);
  if (busy) {
    $("runHint").textContent = "Wait for this run to finish or cancel it before starting another.";
  } else if (!state.token) {
    $("runHint").textContent = "Cannot reach the local server.";
  } else if (!state.targetBlob) {
    $("runHint").textContent = "Choose a target image to start.";
  } else if (error) {
    $("runHint").textContent = `Invalid settings: ${error}`;
  } else {
    $("runHint").textContent = "Ready to run.";
  }
}

// -------------------------------------------------------------------- jobs

async function startJob() {
  if (!state.targetBlob || !state.token || state.jobId !== null) return;
  const config = readConfig();
  const configError = validateConfig(config);
  if (configError) {
    notify(`Invalid settings: ${configError}`);
    updateStartState();
    return;
  }
  const form = new FormData();
  form.append("target", state.targetBlob, "target.png");
  if (state.sourceBlob) form.append("source", state.sourceBlob, "source.png");
  form.append("config", JSON.stringify(config));

  $("startBtn").disabled = true;
  $("runHint").textContent = "Submitting job…";
  try {
    const data = await fetchJson("/api/jobs", {
      method: "POST",
      headers: {"X-FoundHidden-Token": state.token},
      body: form,
    });
    state.jobId = data.id;
    state.job = null;
    $("runHint").classList.remove("warn");
    $("runHint").textContent = "Wait for this run to finish or cancel it before starting another.";
    $("progressPanel").hidden = false;
    $("resultPanel").hidden = true;
    $("errorLog").hidden = true;
    $("cancelBtn").hidden = false;
    $("cancelBtn").disabled = false;
    $("progressBar").removeAttribute("value");
    $("stageLabel").textContent = "Job submitted";
    $("progressDetail").textContent = "";
    resetStages();
    renderProgressSegments({mode: "indeterminate", value: 0}, "queued");
    gravityStart();
    pollJob(data.id);
  } catch (error) {
    $("runHint").textContent = `Could not start the run: ${error.message}`;
    $("runHint").classList.add("warn");
    $("startBtn").disabled = false;
  }
}

function pollJob(id) {
  clearTimeout(state.pollTimer);
  fetchJson(`/api/jobs/${id}`)
    .then((data) => {
      state.job = data;
      renderJob(data);
      if (TERMINAL.has(data.status)) {
        finishJob(data);
      } else {
        state.pollTimer = setTimeout(() => pollJob(id), 800);
      }
    })
    .catch(() => {
      state.pollTimer = setTimeout(() => pollJob(id), 1500);
    });
}

function renderJob(data) {
  $("progressPanel").hidden = false;
  $("stageLabel").textContent = data.stage_label || data.status;
  $("elapsedLabel").textContent = formatDuration(data.elapsed_s);
  $("statusLine").textContent = data.stage_label || data.status;

  const progress = data.progress || {};
  if (progress.mode === "determinate") {
    $("progressBar").value = Number(progress.value) || 0;
  } else {
    $("progressBar").removeAttribute("value");
  }
  renderProgressSegments(progress, data.status);
  gravitySet(progress, data.stage, data.status);

  const detail = [];
  if (data.stage === "rendering") {
    detail.push(`Frames: ${data.frames_done} / ${data.frames_total}`);
  }
  if (data.stage === "assignment") {
    detail.push(`Estimate: ~${data.estimate_minutes} min`);
  }
  detail.push(`Elapsed: ${formatDuration(data.elapsed_s)}`);
  $("progressDetail").textContent = detail.join(" · ");

  renderStages(data.stage);
  $("cancelBtn").hidden = !["queued", "running", "cancelling"].includes(data.status);
  $("cancelBtn").disabled = data.status === "cancelling";

  if (data.error) {
    $("errorLog").hidden = false;
    $("errorLog").textContent = data.error;
  }
}

function ensureProgressSegments() {
  const track = $("progressTrack");
  if (!track || track.children.length) return;
  track.replaceChildren(...Array.from({length: 32}, () => {
    const block = document.createElement("span");
    block.className = "progress-block";
    return block;
  }));
}

function renderProgressSegments(progress = {}, status = "running") {
  ensureProgressSegments();
  const track = $("progressTrack");
  const determinate = progress.mode === "determinate";
  const value = determinate ? Math.max(0, Math.min(1, Number(progress.value) || 0)) : 0;
  const active = determinate ? Math.round(value * 32) : 8;
  track.classList.toggle("indeterminate", !determinate);
  track.classList.toggle("error", status === "error");
  track.classList.toggle("cancelled", status === "cancelled" || status === "interrupted");
  [...track.children].forEach((block, index) => {
    block.classList.toggle("on", index < active);
    block.classList.toggle("current", determinate && active > 0 && active < 32 && index === active - 1);
  });
  track.setAttribute("aria-valuenow", String(active));
  track.setAttribute("aria-valuetext", determinate
    ? `${status}, ${Math.round(value * 100)}%`
    : `${status}, in progress`);
}

function renderStages(stage) {
  const index = stageIndex(stage);
  document.querySelectorAll("#stageList li").forEach((item, position) => {
    const done = index === 4 || position < index;
    const active = index < 4 && position === index;
    item.classList.toggle("done", done);
    item.classList.toggle("active", active);
  });
}

function resetStages() {
  document.querySelectorAll("#stageList li").forEach((item) => {
    item.classList.remove("done", "active");
  });
}

function stageIndex(stage) {
  if (["queued", "loading", "lambda", "assignment"].includes(stage)) return 0;
  if (["assigned", "static", "simulate"].includes(stage)) return 1;
  if (stage === "rendering") return 2;
  if (stage === "encoding") return 3;
  if (stage === "done") return 4;
  return -1;
}

function finishJob(data) {
  state.jobId = null;
  $("cancelBtn").hidden = true;
  $("startBtn").disabled = false;
  clearTimeout(state.pollTimer);
  updateStartState();
  const finalProgress = data.status === "done"
    ? {mode: "determinate", value: 1}
    : (state.job && state.job.progress) || {mode: "determinate", value: 0};
  renderProgressSegments(finalProgress, data.status);
  gravityFinish(data.status, data.status === "done" ? data.result && data.result.final : null);
  if (data.status === "done") {
    $("progressBar").value = 1;
    $("progressDetail").textContent = "Run complete.";
    $("stageLabel").textContent = "Done";
    renderStages("done");
    showResult(data);
  } else if (data.status === "cancelled") {
    $("progressDetail").textContent = "Run canceled.";
    $("stageLabel").textContent = "Canceled";
  } else {
    $("progressDetail").textContent = "Run failed. See the log below.";
    $("stageLabel").textContent = "Failed";
    if (data.error) {
      $("errorLog").hidden = false;
      $("errorLog").textContent = data.error;
    }
  }
  loadHistory();
}

async function cancelJob() {
  if (!state.jobId) return;
  $("cancelBtn").disabled = true;
  try {
    await fetchJson(`/api/jobs/${state.jobId}/cancel`, {
      method: "POST",
      headers: {"X-FoundHidden-Token": state.token},
    });
    $("runHint").textContent = "Canceling…";
  } catch (error) {
    notify(`Could not cancel the run: ${error.message}`);
  }
}

// ------------------------------------------------------------------ result

function updateCompareSplit(rawValue) {
  const value = Math.max(0, Math.min(100, Number(rawValue) || 0));
  state.compareSplit = value;
  $("compareAfter").style.clipPath = `inset(0 0 0 ${value}%)`;
  $("compareDivider").style.left = `${value}%`;
  $("compareRange").value = String(value);
  const label = state.compareMode === "source" ? "Source" : "Target";
  $("compareRange").setAttribute(
    "aria-valuetext",
    `${value}% ${label}, ${100 - value}% Final`
  );
}

function setCompareMode(mode) {
  if (mode === "target" && !state.compareTargetUrl) mode = "source";
  if (mode === "source" && !state.compareSourceUrl) mode = "target";
  if (mode === "target" && !state.compareTargetUrl) return;
  if (mode === "source" && !state.compareSourceUrl) return;
  state.compareMode = mode;
  const source = mode === "source";
  $("compareBefore").src = source ? state.compareSourceUrl : state.compareTargetUrl;
  $("compareBefore").alt = source ? "Source image" : "Target image";
  $("compareBeforeLabel").textContent = source ? "Source" : "Target";
  document.querySelectorAll(".compare-mode").forEach((button) => {
    const active = button.dataset.compare === mode;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  updateCompareSplit(state.compareSplit);
}

function initCompare(result, config) {
  state.compareTargetUrl = result.target || "";
  state.compareSourceUrl = result.source
    || (config.bits ? `/api/source-preview?bits=${config.bits}` : "");
  state.compareSplit = 50;
  $("compareAfterImg").src = result.final || "";
  $("compareAfterImg").alt = "Final image";
  $("compareTargetBtn").disabled = !state.compareTargetUrl;
  $("compareSourceBtn").disabled = !state.compareSourceUrl;
  $("compareBlock").hidden = false;
  setCompareMode(state.compareTargetUrl ? "target" : "source");
}

function showResult(data) {
  const result = data.result || {};
  if (!result.video && !result.final) {
    notify("The run finished, but the output files are missing.");
    return;
  }
  $("resultPanel").hidden = false;
  const config = data.config || {};
  const still = Number(config.frames) === 0;
  $("resultSummary").textContent =
    `${config.bits}-bit · ${config.size}×${config.size} · ` +
    `${config.solver === "approx" ? "Approx" : "Exact"} · ` +
    (still ? "Still only" : `${config.frames} ${config.frames === 1 ? "frame" : "frames"}`);

  $("resultVideoWrap").hidden = !result.video;
  const video = $("resultVideo");
  if (result.video) {
    video.src = `${result.video}?v=${Date.now()}`;
    video.load();
  } else {
    video.removeAttribute("src");
    video.load();
  }
  $("videoNote").hidden = !result.video || config.pix_fmt !== "yuv444p";
  $("finalImg").src = result.final || "";
  $("comparisonImg").src = result.comparison || "";
  initCompare(result, config);

  const metrics = data.metrics || {};
  const cards = [
    ["MSE", formatNumber(metrics.mse, 1)],
    ["RMSE", formatNumber(metrics.rmse, 1)],
    ["Time", metrics.elapsed_s != null ? `${formatNumber(metrics.elapsed_s, 1)} s` : "—"],
    ["λ", metrics.lambda ?? "—"],
    ["Frames", metrics.frames ?? "—"],
    ["Peak RAM", metrics.peak_rss_mb != null ? `${Math.round(metrics.peak_rss_mb)} MB` : "—"],
  ];
  $("metricsGrid").replaceChildren(...cards.map(([label, value]) => {
    const box = document.createElement("div");
    box.className = "metric";
    const name = document.createElement("span");
    name.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = String(value);
    box.append(name, strong);
    return box;
  }));

  const downloads = [
    ["video", "MP4", "video.mp4"],
    ["preview", "GIF", "preview.gif"],
    ["final", "Final PNG", "final.png"],
    ["comparison", "Comparison PNG", "comparison.png"],
    ["metrics", "Metrics JSON", "metrics.json"],
  ].filter(([key]) => result[key]);
  $("downloadRow").replaceChildren(...downloads.map(([key, label]) => {
    const link = document.createElement("a");
    link.href = `${result[key]}?download=1`;
    link.textContent = label;
    link.setAttribute("download", "");
    return link;
  }));

  $("resultPanel").scrollIntoView({
    behavior: particleMotion.matches ? "auto" : "smooth",
    block: "start",
  });
}

// ----------------------------------------------------------------- history

async function loadHistory() {
  try {
    const data = await fetchJson("/api/runs");
    const runs = data.runs || [];
    $("historyEmpty").textContent = "No completed runs yet.";
    $("historyEmpty").hidden = runs.length > 0;
    $("historyGrid").replaceChildren(...runs.map((run, index) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "history-card";
      card.dataset.index = String(index + 1).padStart(2, "0");
      const image = document.createElement("img");
      image.src = run.final || "";
      image.alt = `Final image for run ${index + 1}`;
      image.loading = "lazy";
      const title = document.createElement("span");
      const config = run.config || {};
      const solver = config.solver === "approx" ? "Sinkhorn" : "LAP";
      const lambda = config.lam === "auto"
        ? "λ auto"
        : config.lam != null ? `λ ${Number(config.lam).toFixed(2)}` : "";
      title.textContent = [
        `${config.bits || "?"}-bit`,
        `${config.size || "?"}²`,
        solver,
        lambda,
      ].filter(Boolean).join(" · ");
      const time = document.createElement("small");
      time.textContent = timeAgo(run.created_at);
      card.append(image, title, time);
      card.setAttribute("aria-label", `${title.textContent}, ${time.textContent}`);
      card.addEventListener("click", () => openRun(run.id));
      return card;
    }));
  } catch {
    $("historyEmpty").hidden = false;
    $("historyEmpty").textContent = "Could not load recent runs.";
  }
}

async function openRun(id) {
  try {
    const data = await fetchJson(`/api/jobs/${id}`);
    if (data.status !== "done") {
      notify("This run is no longer available.");
      return;
    }
    showResult(data);
  } catch {
    notify("Could not load this run.");
  }
}

// ------------------------------------------------------------------ helpers

function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const minutes = Math.floor(total / 60);
  return `${minutes}:${String(total % 60).padStart(2, "0")}`;
}

function formatNumber(value, digits) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  return Number(value).toFixed(digits);
}

function timeAgo(timestamp) {
  if (!timestamp) return "";
  const seconds = Math.max(0, Date.now() / 1000 - Number(timestamp));
  if (seconds < 60) return "Just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} hr ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

function notify(message) {
  document.querySelectorAll(".toast").forEach((toast) => toast.remove());
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 4200);
}

init();
