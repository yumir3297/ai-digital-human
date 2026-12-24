<template>
  <div
    ref="containerRef"
    class="portal-canvas-shell"
    :class="{ 'is-dragging': isDragging, 'is-hovering-landmark': Boolean(hoveredLandmarkId) }"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="onPointerUp"
    @pointercancel="onPointerUp"
    @pointerleave="onPointerLeave"
    @wheel.passive="onWheel"
  >
    <canvas ref="canvasRef" class="portal-webgl-canvas" aria-label="AI 数字人智能导览平台三维交互画卷" />
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as THREE from "three";
import { createLingshanWorld } from "./scene/createLingshanWorld.js";
import { createPortalCameraController } from "../../composables/portal3d/usePortalCamera.js";
import {
  createPortalPerformanceMonitor,
  detectInitialQualityTier,
} from "../../composables/portal3d/usePortalPerformance.js";

const props = defineProps({
  entries: { type: Array, required: true },
  focusedId: { type: String, default: "" },
  shortIntro: { type: Boolean, default: false },
  reducedMotion: { type: Boolean, default: false },
});

const emit = defineEmits([
  "ready",
  "error",
  "mode-change",
  "hover-landmark",
  "select-landmark",
  "update:markers",
]);

const containerRef = ref(null);
const canvasRef = ref(null);
const isDragging = ref(false);
const hoveredLandmarkId = ref("");

let renderer = null;
let world = null;
let cameraCtrl = null;
let perfMonitor = null;
let rafId = 0;
let resizeObserver = null;
let lastFrameTime = 0;
let elapsed = 0;
let disposed = false;
let pageHidden = false;
let lastReportedMode = "";

const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();
const projVec = new THREE.Vector3();

// Drag & click disambiguation
let pointerDown = false;
let activePointerId = null;
let downX = 0;
let downY = 0;
let lastX = 0;
let lastY = 0;
let movedDist = 0;
let lastRaycastMs = 0;

function updateProjectionMarkers(width, height) {
  if (!world || !cameraCtrl || !width || !height) return;
  const compact = width < 768;
  const padX = compact ? 84 : 104;
  const minY = compact ? 104 : 92;
  const maxY = compact ? height - 208 : height - 134;
  const markers = [];
  for (const entry of props.entries) {
    const lm = world.getLandmark(entry.id);
    if (!lm) continue;
    projVec.copy(lm.anchorPosition).project(cameraCtrl.camera);
    const inFront = projVec.z >= -1 && projVec.z <= 1;
    const rawX = (projVec.x * 0.5 + 0.5) * width;
    const rawY = (-projVec.y * 0.5 + 0.5) * height;
    const marginX = compact ? -14 : 48;
    const visible = inFront && rawX > -marginX && rawX < width + marginX && rawY > -48 && rawY < height + 48;
    const x = Math.max(padX, Math.min(width - padX, rawX));
    const y = Math.max(minY, Math.min(maxY, rawY));
    markers.push({
      id: entry.id,
      x: Math.round(x * 10) / 10,
      y: Math.round(y * 10) / 10,
      depth: projVec.z,
      visible,
    });
  }
  emit("update:markers", markers);
}

function updateNdcFromEvent(event) {
  const rect = containerRef.value?.getBoundingClientRect();
  if (!rect || !rect.width || !rect.height) return null;
  pointerNdc.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
  return rect;
}

function pickLandmark(event) {
  if (!world || !cameraCtrl) return "";
  if (!updateNdcFromEvent(event)) return "";
  raycaster.setFromCamera(pointerNdc, cameraCtrl.camera);
  const hits = raycaster.intersectObjects(world.hitTargets, false);
  if (!hits.length) return "";
  const id = hits[0].object?.userData?.landmarkId || "";
  // Only allow picking landmarks enabled by current config
  return props.entries.some((e) => e.id === id) ? id : "";
}

function onPointerDown(event) {
  if (event.button !== 0 && event.pointerType === "mouse") return;
  pointerDown = true;
  activePointerId = event.pointerId;
  downX = event.clientX;
  downY = event.clientY;
  lastX = event.clientX;
  lastY = event.clientY;
  movedDist = 0;
  try {
    event.currentTarget.setPointerCapture(event.pointerId);
  } catch {
    // Ignore pointer capture issues on synthetic events.
  }
}

function onPointerMove(event) {
  const rect = updateNdcFromEvent(event);
  if (rect && cameraCtrl) {
    cameraCtrl.setPointerNdc(pointerNdc.x, pointerNdc.y);
  }

  if (pointerDown && event.pointerId === activePointerId) {
    const dx = event.clientX - lastX;
    const dy = event.clientY - lastY;
    lastX = event.clientX;
    lastY = event.clientY;
    movedDist += Math.hypot(dx, dy);
    if (movedDist > 5) {
      isDragging.value = true;
      cameraCtrl?.applyOrbitDelta(dx, dy);
    }
    return;
  }

  // Throttled hover raycast on desktop pointers
  if (event.pointerType !== "touch") {
    const now = performance.now();
    if (now - lastRaycastMs > 45) {
      lastRaycastMs = now;
      const hitId = pickLandmark(event);
      if (hitId !== hoveredLandmarkId.value) {
        hoveredLandmarkId.value = hitId;
        emit("hover-landmark", hitId);
      }
    }
  }
}

function onPointerUp(event) {
  if (!pointerDown || event.pointerId !== activePointerId) return;
  const wasClick = movedDist < 8 && Math.hypot(event.clientX - downX, event.clientY - downY) < 10;
  pointerDown = false;
  activePointerId = null;
  isDragging.value = false;
  try {
    event.currentTarget.releasePointerCapture(event.pointerId);
  } catch {
    // Ignore if already released.
  }

  if (wasClick) {
    const hitId = pickLandmark(event);
    if (hitId) {
      emit("select-landmark", hitId);
    }
  }
}

function onPointerLeave() {
  if (hoveredLandmarkId.value) {
    hoveredLandmarkId.value = "";
    emit("hover-landmark", "");
  }
}

function onWheel(event) {
  cameraCtrl?.applyZoomDelta(event.deltaY);
}

watch(
  () => props.focusedId,
  (id) => {
    world?.setFocusedLandmark(id);
    if (!cameraCtrl) return;
    const lm = id ? world?.getLandmark(id) : null;
    cameraCtrl.setFocusLandmark(lm ? lm.focusTarget : null);
  },
);

function handleVisibilityChange() {
  pageHidden = document.hidden;
  if (!pageHidden && !disposed) {
    lastFrameTime = performance.now();
    if (!rafId) rafId = requestAnimationFrame(renderLoop);
  }
}

function handleContextLost(event) {
  event.preventDefault();
  cancelAnimationFrame(rafId);
  rafId = 0;
  emit("error", "WebGL 上下文已中断，已切换至二维快捷导览。");
}

function renderLoop(now) {
  if (disposed || pageHidden || !renderer || !world || !cameraCtrl) {
    rafId = 0;
    return;
  }
  const delta = Math.min((now - lastFrameTime) / 1000, 0.05);
  lastFrameTime = now;
  elapsed += delta;

  const camState = cameraCtrl.update(elapsed, delta);
  if (camState.mode !== lastReportedMode) {
    lastReportedMode = camState.mode;
    emit("mode-change", camState.mode);
  }

  world.update(elapsed, delta, cameraCtrl.camera, props.reducedMotion);
  renderer.render(world.scene, cameraCtrl.camera);
  perfMonitor?.recordFrame(delta, renderer);

  const el = containerRef.value;
  if (el) {
    updateProjectionMarkers(el.clientWidth, el.clientHeight);
  }

  rafId = requestAnimationFrame(renderLoop);
}

function resizeRenderer() {
  const el = containerRef.value;
  if (!el || !renderer || !cameraCtrl) return;
  const width = Math.max(el.clientWidth, 1);
  const height = Math.max(el.clientHeight, 1);
  renderer.setSize(width, height, false);
  cameraCtrl.setAspect(width / height);
  updateProjectionMarkers(width, height);
}

function disposeScene({ forceLoss = false } = {}) {
  if (disposed) return;
  disposed = true;
  if (rafId) {
    cancelAnimationFrame(rafId);
    rafId = 0;
  }
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  resizeObserver?.disconnect();
  resizeObserver = null;

  if (canvasRef.value) {
    canvasRef.value.removeEventListener("webglcontextlost", handleContextLost);
  }

  world?.dispose();
  world = null;

  if (renderer) {
    renderer.renderLists?.dispose?.();
    renderer.dispose();
    if (forceLoss) {
      try {
        renderer.forceContextLoss();
      } catch {
        // Ignore if context already lost.
      }
    }
    renderer = null;
  }
  cameraCtrl = null;
}

defineExpose({
  skipIntro() {
    cameraCtrl?.skipIntro();
  },
  replayIntro() {
    cameraCtrl?.replayIntro();
  },
  resetView() {
    cameraCtrl?.resetView();
  },
  flyToLandmark(id, cb) {
    cameraCtrl?.flyToLandmark(id, cb);
  },
  teardownBeforeNavigate() {
    disposeScene({ forceLoss: true });
  },
});

onMounted(() => {
  const container = containerRef.value;
  const canvas = canvasRef.value;
  if (!container || !canvas) {
    emit("error", "画布容器不可用");
    return;
  }

  try {
    const width = Math.max(container.clientWidth || window.innerWidth, 1);
    const height = Math.max(container.clientHeight || window.innerHeight, 1);
    const qualityTier = detectInitialQualityTier({
      width,
      deviceMemory: navigator.deviceMemory,
      cores: navigator.hardwareConcurrency,
    });

    perfMonitor = createPortalPerformanceMonitor({
      initialTier: qualityTier,
      onDprChange(newDpr) {
        renderer?.setPixelRatio(newDpr);
      },
    });

    renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: qualityTier !== "low",
      alpha: false,
      powerPreference: "high-performance",
      stencil: false,
    });
    renderer.setPixelRatio(perfMonitor.getInitialDpr());
    renderer.setSize(width, height, false);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.04;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;

    canvas.addEventListener("webglcontextlost", handleContextLost, false);
    document.addEventListener("visibilitychange", handleVisibilityChange);

    world = createLingshanWorld({ qualityTier });
    cameraCtrl = createPortalCameraController({
      aspect: width / height,
      reducedMotion: props.reducedMotion,
      shortIntro: props.shortIntro,
    });

    if (props.focusedId) {
      world.setFocusedLandmark(props.focusedId);
    }

    resizeObserver = new ResizeObserver(() => resizeRenderer());
    resizeObserver.observe(container);

    // Render frame 1 synchronously so first meaningful visual appears immediately
    world.update(0, 0.016, cameraCtrl.camera, props.reducedMotion);
    renderer.render(world.scene, cameraCtrl.camera);
    updateProjectionMarkers(width, height);
    lastReportedMode = cameraCtrl.getMode();
    emit("mode-change", lastReportedMode);
    emit("ready", { qualityTier, treeCount: world.treeCount });

    lastFrameTime = performance.now();
    rafId = requestAnimationFrame(renderLoop);
  } catch (err) {
    disposeScene();
    emit("error", err?.message || "WebGL 初始化失败");
  }
});

onBeforeUnmount(() => {
  disposeScene({ forceLoss: true });
});
</script>

<style scoped>
.portal-canvas-shell {
  position: absolute;
  inset: 0;
  overflow: hidden;
  cursor: grab;
  touch-action: none;
  user-select: none;
}

.portal-canvas-shell.is-dragging {
  cursor: grabbing;
}

.portal-canvas-shell.is-hovering-landmark {
  cursor: pointer;
}

.portal-webgl-canvas {
  display: block;
  width: 100%;
  height: 100%;
}
</style>
