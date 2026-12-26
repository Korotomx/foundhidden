/* Low-resolution pixel starfield and Gargantua.
   The canvas is the background layer; the workbench above it is solid. */
(() => {
  "use strict";

  const canvas = document.getElementById("spaceScene");
  if (!canvas) return;
  const ctx = canvas.getContext("2d", { alpha: false });
  if (!ctx) return;
  ctx.imageSmoothingEnabled = false;

  const toggle = document.getElementById("sceneToggle");
  const reset = document.getElementById("sceneReset");
  const status = document.getElementById("sceneState");
  const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

  const DISK = [
    "#2a0905", "#4a0d06", "#7a1807", "#b52a0c",
    "#e84916", "#ff7a2f", "#ffc46b", "#fff0c4",
  ];

  const state = {
    w: 0,
    h: 0,
    scale: 4,
    stars: [],
    arcs: [],
    viewX: 0,
    viewY: 0,
    pointerX: 0,
    pointerY: 0,
    targetPointerX: 0,
    targetPointerY: 0,
    paused: false,
    userPaused: false,
    reduced: motionQuery.matches,
    dragging: false,
    moved: false,
    startX: 0,
    startY: 0,
    startViewX: 0,
    startViewY: 0,
    raf: 0,
    running: false,
    lastDraw: 0,
    time: 0,
    visible: !document.hidden,
  };

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function starColor(hue, alpha) {
    if (hue === 1) return `rgba(116, 228, 255, ${alpha})`;
    if (hue === 2) return `rgba(255, 164, 96, ${alpha})`;
    return `rgba(242, 238, 227, ${alpha})`;
  }

  function buildScene() {
    const random = mulberry32(0x5eed + state.w * 31 + state.h);
    const count = Math.max(80, Math.round((state.w * state.h) / 220));
    state.stars = [];
    for (let i = 0; i < count; i += 1) {
      state.stars.push({
        x: random(),
        y: random(),
        depth: 0.25 + random() * 0.75,
        brightness: 0.24 + random() * 0.76,
        hue: Math.floor(random() * 3),
        phase: random() * Math.PI * 2,
        size: random() > 0.93 ? 2 : 1,
      });
    }
    state.arcs = [];
    for (let i = 0; i < 10; i += 1) {
      state.arcs.push({
        angle: random() * Math.PI * 2,
        radius: 1.18 + random() * 1.55,
        length: 0.12 + random() * 0.34,
        hue: i % 3,
        brightness: 0.35 + random() * 0.5,
      });
    }
  }

  function resize() {
    const scale = window.innerWidth <= 720 ? 3 : 4;
    const w = Math.max(96, Math.ceil(window.innerWidth / scale));
    const h = Math.max(96, Math.ceil(window.innerHeight / scale));
    if (w === state.w && h === state.h && scale === state.scale) return;
    state.w = w;
    state.h = h;
    state.scale = scale;
    canvas.width = w;
    canvas.height = h;
    buildScene();
    drawOnce();
  }

  function centerOfScene() {
    const parallaxX = state.pointerX * 6 + state.viewX * 14;
    const parallaxY = state.pointerY * 4 + state.viewY * 10;
    return {
      cx: state.w * 0.82 + parallaxX,
      cy: state.h * 0.18 + parallaxY,
      radius: Math.max(10, Math.min(state.w, state.h) * 0.13),
    };
  }

  function drawStars(cx, cy, radius, tick) {
    for (const star of state.stars) {
      let sx = star.x * state.w + state.pointerX * 3 * star.depth + state.viewX * 9 * star.depth;
      let sy = star.y * state.h + state.pointerY * 2 * star.depth + state.viewY * 6 * star.depth;
      const dx = sx - cx;
      const dy = sy - cy;
      const distance = Math.sqrt(dx * dx + dy * dy);
      if (distance > radius * 0.82 && distance < radius * 3.4) {
        const pull = 1 - distance / (radius * 3.4);
        const angle = Math.atan2(dy, dx) + pull * pull * 1.15;
        const bent = distance - radius * 0.12 * pull;
        sx = cx + Math.cos(angle) * bent;
        sy = cy + Math.sin(angle) * bent;
      }
      const twinkle = 0.68 + 0.32 * Math.sin(star.phase + tick * 0.82);
      const alpha = clamp(star.brightness * twinkle, 0.08, 1);
      ctx.fillStyle = starColor(star.hue, alpha);
      ctx.fillRect(Math.round(sx), Math.round(sy), star.size, star.size);
    }
  }

  function drawLensedArcs(cx, cy, radius) {
    for (const arc of state.arcs) {
      const steps = Math.max(4, Math.round(radius * arc.length));
      const rx = radius * arc.radius * 1.28;
      const ry = radius * arc.radius * 0.9;
      for (let i = 0; i <= steps; i += 1) {
        const angle = arc.angle + (i / steps - 0.5) * arc.length * Math.PI * 2;
        const x = Math.round(cx + Math.cos(angle) * rx);
        const y = Math.round(cy + Math.sin(angle) * ry);
        const alpha = arc.brightness * (0.35 + 0.65 * Math.sin((i / steps) * Math.PI));
        ctx.fillStyle = starColor(arc.hue, alpha);
        ctx.fillRect(x, y, 1, 1);
      }
    }
  }

  function drawDisk(cx, cy, radius, time) {
    const tilt = -0.22;
    const cos = Math.cos(tilt);
    const sin = Math.sin(tilt);
    const a = radius * 2.55;
    const b = radius * 0.72;
    const minX = Math.max(0, Math.floor(cx - a - 2));
    const maxX = Math.min(state.w - 1, Math.ceil(cx + a + 2));
    const minY = Math.max(0, Math.floor(cy - b - 2));
    const maxY = Math.min(state.h - 1, Math.ceil(cy + b + 2));

    for (let y = minY; y <= maxY; y += 1) {
      const dy = y - cy;
      for (let x = minX; x <= maxX; x += 1) {
        const dx = x - cx;
        const rx = dx * cos + dy * sin;
        const ry = -dx * sin + dy * cos;
        const q = Math.sqrt((rx * rx) / (a * a) + (ry * ry) / (b * b));
        if (q < 0.5 || q > 1) continue;
        if (Math.sqrt(dx * dx + dy * dy) < radius * 0.78) continue;
        const angle = Math.atan2(ry, rx) + Math.PI;
        const gap = Math.sin(angle * 11 + time * 1.7 + q * 13);
        if (gap > 0.74) continue;
        const band = Math.floor(q * 7 + time * 0.55 + angle * 1.2);
        ctx.fillStyle = DISK[Math.abs(band) % DISK.length];
        ctx.fillRect(x, y, 1, 1);
      }
    }
  }

  function fillBlackDisk(cx, cy, radius) {
    const rr = radius * 0.74;
    const minY = Math.max(0, Math.floor(cy - rr));
    const maxY = Math.min(state.h - 1, Math.ceil(cy + rr));
    ctx.fillStyle = "#010306";
    for (let y = minY; y <= maxY; y += 1) {
      const dy = y - cy;
      const span = Math.sqrt(Math.max(0, rr * rr - dy * dy));
      const x0 = Math.round(cx - span);
      const x1 = Math.round(cx + span);
      ctx.fillRect(x0, y, x1 - x0 + 1, 1);
    }
  }

  function drawPhotonRing(cx, cy, radius, time) {
    const ringRadius = radius * 0.77;
    const steps = Math.max(48, Math.round(ringRadius * 10));
    for (let i = 0; i < steps; i += 1) {
      const angle = (i / steps) * Math.PI * 2;
      const warm = (Math.sin(angle * 3 + time * 0.8) + 1) / 2;
      ctx.fillStyle = warm > 0.58 ? "#fff0c4" : "#ff9a4c";
      const x = Math.round(cx + Math.cos(angle) * ringRadius);
      const y = Math.round(cy + Math.sin(angle) * ringRadius);
      ctx.fillRect(x, y, 1, 1);
      if (i % 4 === 0) ctx.fillRect(x, y + 1, 1, 1);
    }
  }

  function draw() {
    state.pointerX += (state.targetPointerX - state.pointerX) * 0.08;
    state.pointerY += (state.targetPointerY - state.pointerY) * 0.08;
    const { cx, cy, radius } = centerOfScene();
    const tick = Math.floor(state.time * 12);

    ctx.fillStyle = "#05070a";
    ctx.fillRect(0, 0, state.w, state.h);
    drawStars(cx, cy, radius, tick);
    drawLensedArcs(cx, cy, radius);
    drawDisk(cx, cy, radius, state.time);
    fillBlackDisk(cx, cy, radius);
    drawPhotonRing(cx, cy, radius, state.time);
  }

  function drawOnce() {
    draw();
  }

  function frame(now) {
    if (!state.running) return;
    state.time = now / 1000;
    if (now - state.lastDraw >= 1000 / 24) {
      state.lastDraw = now;
      draw();
    }
    state.raf = window.requestAnimationFrame(frame);
  }

  function start() {
    if (state.running || state.paused || state.reduced || !state.visible) return;
    state.running = true;
    state.lastDraw = 0;
    state.raf = window.requestAnimationFrame(frame);
  }

  function stop() {
    state.running = false;
    if (state.raf) window.cancelAnimationFrame(state.raf);
    state.raf = 0;
  }

  function sync() {
    if (state.paused || state.reduced || !state.visible) {
      stop();
      drawOnce();
    } else {
      start();
    }
    updateStatus();
  }

  function updateStatus() {
    if (!status) return;
    if (state.reduced) {
      status.textContent = "Starfield paused for reduced motion";
    } else if (state.paused) {
      status.textContent = "Starfield paused · Click the sky or press Resume to continue";
    } else {
      status.textContent = "Gargantua · Drag the starfield to change your view";
    }
    if (toggle) {
      toggle.textContent = state.paused ? "Resume starfield" : "Pause starfield";
      toggle.setAttribute("aria-pressed", String(state.paused));
      toggle.disabled = state.reduced;
    }
  }

  function setPaused(value, fromUser = true) {
    if (state.reduced) {
      state.paused = true;
      state.userPaused = false;
      sync();
      return;
    }
    state.paused = value;
    if (fromUser) state.userPaused = value;
    sync();
  }

  function resetView() {
    state.viewX = 0;
    state.viewY = 0;
    state.pointerX = 0;
    state.pointerY = 0;
    state.targetPointerX = 0;
    state.targetPointerY = 0;
    drawOnce();
  }

  function onPointerDown(event) {
    if (event.button !== 0) return;
    state.dragging = true;
    state.moved = false;
    state.startX = event.clientX;
    state.startY = event.clientY;
    state.startViewX = state.viewX;
    state.startViewY = state.viewY;
    canvas.classList.add("dragging");
    if (canvas.setPointerCapture) canvas.setPointerCapture(event.pointerId);
  }

  function onPointerMove(event) {
    if (!state.dragging) return;
    const dx = event.clientX - state.startX;
    const dy = event.clientY - state.startY;
    if (Math.abs(dx) + Math.abs(dy) > 4) state.moved = true;
    state.viewX = clamp(state.startViewX + (dx / window.innerWidth) * 2.2, -1.2, 1.2);
    state.viewY = clamp(state.startViewY + (dy / window.innerHeight) * 2.2, -1.2, 1.2);
    drawOnce();
  }

  function endDrag(event) {
    if (!state.dragging) return;
    state.dragging = false;
    canvas.classList.remove("dragging");
    if (canvas.hasPointerCapture && canvas.hasPointerCapture(event.pointerId)) {
      canvas.releasePointerCapture(event.pointerId);
    }
    if (!state.moved) setPaused(!state.paused);
  }

  function onPointerTrack(event) {
    state.targetPointerX = (event.clientX / window.innerWidth - 0.5) * 2;
    state.targetPointerY = (event.clientY / window.innerHeight - 0.5) * 2;
  }

  function onVisibility() {
    state.visible = !document.hidden;
    sync();
  }

  function onMotionChange(event) {
    state.reduced = event.matches;
    if (state.reduced) {
      state.paused = true;
      state.userPaused = false;
    } else if (!state.userPaused) {
      state.paused = false;
    }
    sync();
  }

  if (toggle) {
    toggle.addEventListener("click", () => setPaused(!state.paused));
  }
  if (reset) {
    reset.addEventListener("click", resetView);
  }
  canvas.addEventListener("pointerdown", onPointerDown);
  canvas.addEventListener("pointermove", onPointerMove);
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);
  canvas.addEventListener("lostpointercapture", () => {
    state.dragging = false;
    canvas.classList.remove("dragging");
  });
  window.addEventListener("pointermove", onPointerTrack, { passive: true });
  window.addEventListener("resize", resize, { passive: true });
  document.addEventListener("visibilitychange", onVisibility);
  if (motionQuery.addEventListener) {
    motionQuery.addEventListener("change", onMotionChange);
  } else if (motionQuery.addListener) {
    motionQuery.addListener(onMotionChange);
  }

  if (state.reduced) state.paused = true;
  resize();
  sync();

  window.__foundHiddenScene = {
    toggle: () => setPaused(!state.paused),
    pause: () => setPaused(true),
    resume: () => setPaused(false),
    reset: resetView,
    get state() {
      return {
        paused: state.paused,
        reduced: state.reduced,
        running: state.running,
        viewX: state.viewX,
        viewY: state.viewY,
      };
    },
  };
})();
