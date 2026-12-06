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

const PRESET_LABELS = {fast: "速览", hd: "成片", max: "精算"};

const TERMINAL = new Set(["done", "error", "cancelled", "interrupted"]);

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
  syncing: false,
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
  updateLambdaLabel();
  applyPreset("fast");
  const local = $("localMeta");
  if (local) local.textContent = `LOCAL / ${location.host}`;
  try {
    const info = await fetchJson("/api/info");
    state.token = info.token;
    setAutoSourcePreview();
    updateStartState();
  } catch (error) {
    $("runHint").textContent = "本地服务未连接，请确认 foundhidden-web 正在运行。";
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
    button.addEventListener("click", () => applyPreset(button.dataset.preset));
  });

  const onParamChanged = () => {
    if (state.syncing) return;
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
    notify("请选择图片文件（PNG / JPEG / WebP）。");
    return;
  }
  if (file.size > 32 * 1024 * 1024) {
    notify("图片超过 32 MB，请先压缩。");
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
      notify("图片尺寸超过 4096×4096，请先缩小。");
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
    notify("无法读取这张图片，请换一张。");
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
      setSource(blob, "自定义源图");
    } else {
      setTarget(blob, "目标图");
    }
    $("cropDialog").close();
  } catch (error) {
    notify("导出图片失败，请重试。");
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
  $("sourceNote").textContent = "默认全色图：每个颜色只出现一次";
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
  $("sourceNote").textContent = `${label} · 使用图片自身颜色（允许重复）`;
  updateStartState();
}

function resetSource() {
  setAutoSourcePreview();
  updateStartState();
}

function setTarget(blob, label) {
  if (state.targetUrl) URL.revokeObjectURL(state.targetUrl);
  state.targetBlob = blob;
  state.targetUrl = URL.createObjectURL(blob);
  const image = $("targetPreview");
  image.src = state.targetUrl;
  image.hidden = false;
  $("targetEmpty").hidden = true;
  $("targetNote").textContent = `${label} · 已裁为正方形`;
  updateStartState();
}

// ---------------------------------------------------------------- settings

function applyPreset(name) {
  const preset = PRESETS[name];
  if (!preset) return;
  state.syncing = true;
  $("gridSelect").value = `${preset.bits},${preset.size}`;
  $("solverSelect").value = preset.solver;
  $("lambdaRange").value = String(preset.lam);
  $("lambdaAuto").checked = false;
  $("framesInput").value = String(preset.frames);
  $("fpsSelect").value = String(preset.fps);
  $("renderSelect").value = preset.render;
  $("supersampleSelect").value = String(preset.supersample);
  $("colorSpaceSelect").value = preset.color_space;
  $("pixFmtSelect").value = preset.pix_fmt;
  state.syncing = false;
  state.preset = name;
  document.querySelectorAll(".preset").forEach((button) => {
    const active = button.dataset.preset === name;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  updatePresetBadge();
  refreshSettings();
  if (!state.sourceBlob) setAutoSourcePreview();
}

function markCustom() {
  state.preset = null;
  document.querySelectorAll(".preset").forEach((button) => {
    button.classList.remove("active");
    button.setAttribute("aria-pressed", "false");
  });
  updatePresetBadge();
}

function updatePresetBadge() {
  const badge = $("presetCurrent");
  if (!badge) return;
  const label = state.preset ? PRESET_LABELS[state.preset] : null;
  badge.textContent = label ? `预设：${label}` : "自定义参数";
  badge.classList.toggle("custom", !label);
}

function refreshSettings() {
  updateLambdaLabel();
  updateSpecStrip();
  updateConfigSummary();
  updateStartState();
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
    frames: Number($("framesInput").value),
    fps: Number($("fpsSelect").value),
    render: $("renderSelect").value,
    supersample: Number($("supersampleSelect").value),
    color_space: $("colorSpaceSelect").value,
    pix_fmt: $("pixFmtSelect").value,
  };
}

function validateConfig(config) {
  if (config.bits !== 12 && config.bits !== 14) {
    return "位数必须是 12 或 14。";
  }
  const limit = config.bits === 12 ? 4096 : 16384;
  const maxSide = Math.floor(Math.sqrt(limit));
  if (!Number.isInteger(config.size) || config.size < 2 || config.size > maxSide) {
    return `网格必须是 2 到 ${maxSide} 之间的整数。`;
  }
  if (config.solver !== "exact" && config.solver !== "approx") {
    return "求解器必须是 Exact/LAP 或 Approx/Sinkhorn。";
  }
  if (config.lam !== "auto" && (
    !Number.isFinite(config.lam) || config.lam < 0 || config.lam > 20
  )) {
    return "λ 必须在 0 到 20 之间，或勾选自动标定。";
  }
  if (!Number.isInteger(config.frames) || config.frames < 1 || config.frames > 600) {
    return "帧数必须是 1 到 600 之间的整数。";
  }
  if (!Number.isInteger(config.fps) || config.fps < 1 || config.fps > 60) {
    return "帧率必须在 1 到 60 之间。";
  }
  if (config.render !== "square" && config.render !== "voronoi") {
    return "渲染方式必须是 Voronoi 或方块。";
  }
  if (![1, 2, 3].includes(config.supersample)) {
    return "超采样必须是 1×、2× 或 3×。";
  }
  if (config.color_space !== "srgb" && config.color_space !== "oklab") {
    return "色彩空间必须是 sRGB 或 Oklab。";
  }
  if (config.pix_fmt !== "yuv420p" && config.pix_fmt !== "yuv444p") {
    return "像素格式必须是 yuv420p 或 yuv444p。";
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
    config.render,
    config.supersample > 1 ? `${config.supersample}× SS` : null,
    `${frames} fr`,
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
  const rows = [
    ["网格", `${config.bits}-bit · ${side} × ${side}`],
    ["求解器", config.solver === "approx" ? "Sinkhorn" : "LAP"],
    ["λ", lambda],
    ["帧", `${frames} @ ${fps} fps`],
    ["渲染", `${config.render}${config.supersample > 1 ? ` · ${config.supersample}× SS` : ""}`],
    ["色彩", config.color_space === "oklab" ? "Oklab" : "sRGB"],
    ["像素", config.pix_fmt],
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
    warnings.push("14-bit 精确解约 25 分钟、峰值约 4.6 GB；内存不足会失败。");
  }
  if (config.pix_fmt === "yuv444p") {
    warnings.push("yuv444p 部分浏览器无法预览，建议下载后用本地播放器观看。");
  }
  const warning = $("configWarning");
  warning.hidden = warnings.length === 0;
  warning.textContent = warnings.join(" ");
}

function updateStartState() {
  const busy = state.jobId !== null;
  const error = validateConfig(readConfig());
  $("startBtn").disabled = busy || !state.token || !state.targetBlob || Boolean(error);
  $("runHint").classList.toggle("warn", Boolean(error) || !state.token);
  if (busy) {
    $("runHint").textContent = "任务运行中，完成或取消后才能开始下一个。";
  } else if (!state.token) {
    $("runHint").textContent = "本地服务未连接。";
  } else if (!state.targetBlob) {
    $("runHint").textContent = "请先选择目标图。";
  } else if (error) {
    $("runHint").textContent = `参数错误：${error}`;
  } else {
    $("runHint").textContent = "就绪，可以开始。";
  }
}

// -------------------------------------------------------------------- jobs

async function startJob() {
  if (!state.targetBlob || !state.token || state.jobId !== null) return;
  const config = readConfig();
  const configError = validateConfig(config);
  if (configError) {
    notify(`参数错误：${configError}`);
    updateStartState();
    return;
  }
  const form = new FormData();
  form.append("target", state.targetBlob, "target.png");
  if (state.sourceBlob) form.append("source", state.sourceBlob, "source.png");
  form.append("config", JSON.stringify(config));

  $("startBtn").disabled = true;
  $("runHint").textContent = "正在提交任务…";
  try {
    const data = await fetchJson("/api/jobs", {
      method: "POST",
      headers: {"X-Jesen-Token": state.token},
      body: form,
    });
    state.jobId = data.id;
    state.job = null;
    $("runHint").classList.remove("warn");
    $("runHint").textContent = "任务运行中，完成或取消后才能开始下一个。";
    $("progressPanel").hidden = false;
    $("resultPanel").hidden = true;
    $("errorLog").hidden = true;
    $("cancelBtn").hidden = false;
    $("cancelBtn").disabled = false;
    $("progressBar").removeAttribute("value");
    $("stageLabel").textContent = "任务已提交";
    $("progressDetail").textContent = "";
    resetStages();
    pollJob(data.id);
  } catch (error) {
    $("runHint").textContent = `无法开始：${error.message}`;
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
  $("statusLine").textContent = `${data.stage_label || data.status}，已用 ${formatDuration(data.elapsed_s)}`;

  const progress = data.progress || {};
  if (progress.mode === "determinate") {
    $("progressBar").value = Number(progress.value) || 0;
  } else {
    $("progressBar").removeAttribute("value");
  }

  const detail = [];
  if (data.stage === "rendering") {
    detail.push(`${data.frames_done} / ${data.frames_total} 帧`);
  }
  if (data.stage === "assignment") {
    detail.push(`预计约 ${data.estimate_minutes} 分钟`);
  }
  detail.push(`已用 ${formatDuration(data.elapsed_s)}`);
  $("progressDetail").textContent = detail.join(" · ");

  renderStages(data.stage);
  $("cancelBtn").hidden = !["queued", "running", "cancelling"].includes(data.status);
  $("cancelBtn").disabled = data.status === "cancelling";

  if (data.error) {
    $("errorLog").hidden = false;
    $("errorLog").textContent = data.error;
  }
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
  if (data.status === "done") {
    $("progressBar").value = 1;
    $("progressDetail").textContent = "完成。";
    $("stageLabel").textContent = "完成";
    renderStages("done");
    showResult(data);
  } else if (data.status === "cancelled") {
    $("progressDetail").textContent = "任务已取消。";
    $("stageLabel").textContent = "已取消";
  } else {
    $("progressDetail").textContent = "任务失败，日志如下。";
    $("stageLabel").textContent = "失败";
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
      headers: {"X-Jesen-Token": state.token},
    });
    $("runHint").textContent = "正在取消…";
  } catch (error) {
    notify(`取消失败：${error.message}`);
  }
}

// ------------------------------------------------------------------ result

function showResult(data) {
  const result = data.result || {};
  if (!result.video) {
    notify("任务完成，但找不到视频产物。");
    return;
  }
  $("resultPanel").hidden = false;
  const config = data.config || {};
  $("resultSummary").textContent =
    `${config.bits}-bit · ${config.size}×${config.size} · ` +
    `${config.solver === "approx" ? "Approx" : "Exact"} · ${config.frames} 帧`;

  const video = $("resultVideo");
  video.src = `${result.video}?v=${Date.now()}`;
  video.load();
  $("videoNote").hidden = config.pix_fmt !== "yuv444p";
  $("finalImg").src = result.final || "";
  $("comparisonImg").src = result.comparison || "";

  const metrics = data.metrics || {};
  const cards = [
    ["MSE", formatNumber(metrics.mse, 1)],
    ["RMSE", formatNumber(metrics.rmse, 1)],
    ["用时", metrics.elapsed_s != null ? `${formatNumber(metrics.elapsed_s, 1)} s` : "—"],
    ["λ", metrics.lambda ?? "—"],
    ["帧数", metrics.frames ?? "—"],
    ["峰值内存", metrics.peak_rss_mb != null ? `${Math.round(metrics.peak_rss_mb)} MB` : "—"],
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
    ["final", "最终图 PNG", "final.png"],
    ["comparison", "对比图 PNG", "comparison.png"],
    ["metrics", "指标 JSON", "metrics.json"],
  ].filter(([key]) => result[key]);
  $("downloadRow").replaceChildren(...downloads.map(([key, label]) => {
    const link = document.createElement("a");
    link.href = `${result[key]}?download=1`;
    link.textContent = label;
    link.setAttribute("download", "");
    return link;
  }));

  $("resultPanel").scrollIntoView({behavior: "smooth", block: "start"});
}

// ----------------------------------------------------------------- history

async function loadHistory() {
  try {
    const data = await fetchJson("/api/runs");
    const runs = data.runs || [];
    $("historyEmpty").hidden = runs.length > 0;
    $("historyGrid").replaceChildren(...runs.map((run) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "history-card";
      const image = document.createElement("img");
      image.src = run.final || "";
      image.alt = "最近一次转换的最终图";
      image.loading = "lazy";
      const title = document.createElement("span");
      const config = run.config || {};
      title.textContent = `${config.bits || "?"}-bit · ${config.size || "?"}² · ${config.solver || ""}`;
      const time = document.createElement("small");
      time.textContent = timeAgo(run.created_at);
      card.append(image, title, time);
      card.addEventListener("click", () => openRun(run.id));
      return card;
    }));
  } catch {
    $("historyEmpty").hidden = false;
    $("historyEmpty").textContent = "读取历史失败。";
  }
}

async function openRun(id) {
  try {
    const data = await fetchJson(`/api/jobs/${id}`);
    if (data.status !== "done") {
      notify("这条记录已失效。");
      return;
    }
    showResult(data);
  } catch {
    notify("无法读取这条记录。");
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
  if (seconds < 60) return "刚刚";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟前`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} 小时前`;
  return `${Math.floor(seconds / 86400)} 天前`;
}

function notify(message) {
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 4200);
}

init();
