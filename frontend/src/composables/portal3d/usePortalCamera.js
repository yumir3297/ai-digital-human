import * as THREE from "three";

function easeOutCubic(t) {
  return 1 - Math.pow(1 - t, 3);
}

function easeInOutCubic(t) {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

/**
 * Curated close-up arrival vantages when the visitor chooses a landmark
 * to enter its corresponding tourist module.
 */
const ENTER_VANTAGES = {
  guide: {
    pos: new THREE.Vector3(0.4, 15.2, -3.5),
    target: new THREE.Vector3(0, 15.6, -19.5),
  },
  explore: {
    pos: new THREE.Vector3(14.5, 9.6, 11.2),
    target: new THREE.Vector3(20.0, 6.2, -2.0),
  },
  map: {
    pos: new THREE.Vector3(-4.0, 44.0, 32.0),
    target: new THREE.Vector3(1.0, 3.0, 1.5),
  },
  route: {
    pos: new THREE.Vector3(5.8, 8.8, 22.0),
    target: new THREE.Vector3(0.0, 3.2, 10.5),
  },
  quiz: {
    pos: new THREE.Vector3(11.8, 7.6, 26.8),
    target: new THREE.Vector3(22.0, 4.0, 16.5),
  },
  offline: {
    pos: new THREE.Vector3(-8.5, 6.8, 28.5),
    target: new THREE.Vector3(-17.5, 3.2, 18.0),
  },
};

/**
 * 4-stage camera choreography controller:
 *  Stage 1 & 2 ("intro"): Misted Taihu approach sweeping upward into the grand panorama (3.8s first visit, 0.95s revisit)
 *  Stage 3 ("interactive"): Damped restrained orbit + gentle hover parallax + subtle breathing drift
 *  Stage 4 ("entering"): Smooth glide into chosen landmark before route transition
 */
export function createPortalCameraController({
  aspect = 16 / 9,
  reducedMotion = false,
  shortIntro = false,
} = {}) {
  const isPortrait = aspect < 0.95;
  const camera = new THREE.PerspectiveCamera(isPortrait ? 47 : 38, aspect, 0.5, 420);

  let mode = reducedMotion ? "interactive" : "intro"; // "intro" | "interactive" | "entering"
  let introDuration = shortIntro ? 0.95 : 3.8;
  let introElapsed = reducedMotion ? introDuration : 0;

  let currentAspect = aspect;
  let pointerNdcX = 0;
  let pointerNdcY = 0;

  // Damped orbit offsets relative to the curated panorama base
  let targetYaw = 0;
  let currentYaw = 0;
  let targetPitch = 0;
  let currentPitch = 0;
  let targetZoom = 1;
  let currentZoom = 1;

  // Subtle focus pull toward hovered/selected landmark
  const hoverPullTarget = new THREE.Vector3(0, 0, 0);
  const hoverPullCurrent = new THREE.Vector3(0, 0, 0);

  // Entering flight animation state
  const enterStartPos = new THREE.Vector3();
  const enterStartTarget = new THREE.Vector3();
  const enterEndPos = new THREE.Vector3();
  const enterEndTarget = new THREE.Vector3();
  let enterElapsed = 0;
  let enterDuration = 0.85;
  let onEnterComplete = null;

  const currentPos = new THREE.Vector3();
  const currentLook = new THREE.Vector3();
  const desiredPos = new THREE.Vector3();
  const desiredLook = new THREE.Vector3();

  // Intro Bezier waypoints (over Taihu & Five Wisdom Gate -> sweeping up to full skyline panorama)
  const introStartPos = new THREE.Vector3(-4.0, 6.2, 43.5);
  const introMidPos = new THREE.Vector3(11.0, 12.2, 47.0);
  const introStartLook = new THREE.Vector3(0.0, 10.8, -16.0);
  const introMidLook = new THREE.Vector3(2.0, 8.4, -5.0);

  function getPanoramaBase() {
    const portrait = currentAspect < 0.95;
    const narrowDesktop = currentAspect >= 0.95 && currentAspect < 1.35;
    if (portrait) {
      return {
        fov: 49,
        radius: 71.0,
        baseHeight: 24.8,
        baseYaw: -0.03,
        target: new THREE.Vector3(1.0, 6.2, 0.2),
      };
    }
    if (narrowDesktop) {
      return {
        fov: 42,
        radius: 61.5,
        baseHeight: 19.6,
        baseYaw: -0.045,
        target: new THREE.Vector3(1.5, 6.8, -0.8),
      };
    }
    return {
      fov: 39,
      radius: 60.5,
      baseHeight: 18.4,
      baseYaw: -0.05,
      target: new THREE.Vector3(1.4, 6.9, -1.0),
    };
  }

  function computeInteractivePose(elapsed, outPos, outLook) {
    const base = getPanoramaBase();
    const yaw = base.baseYaw + currentYaw + pointerNdcX * 0.048;
    const pitchLift = currentPitch * 14.0 - pointerNdcY * 1.4;
    const breathX = reducedMotion ? 0 : Math.sin(elapsed * 0.24) * 0.72;
    const breathY = reducedMotion ? 0 : Math.cos(elapsed * 0.19) * 0.36;
    const dist = base.radius * currentZoom;

    outLook.copy(base.target).add(hoverPullCurrent);
    outPos.set(
      outLook.x + Math.sin(yaw) * dist + breathX,
      Math.max(11.5, base.baseHeight * currentZoom + pitchLift + breathY),
      outLook.z + Math.cos(yaw) * dist,
    );
  }

  function setAspect(newAspect) {
    currentAspect = Math.max(0.4, newAspect || 1.6);
    const base = getPanoramaBase();
    camera.fov = base.fov;
    camera.aspect = currentAspect;
    camera.updateProjectionMatrix();
  }

  function skipIntro() {
    if (mode !== "intro") return;
    mode = "interactive";
    introElapsed = introDuration;
  }

  function replayIntro() {
    if (mode === "entering") return;
    targetYaw = 0;
    targetPitch = 0;
    targetZoom = 1;
    hoverPullTarget.set(0, 0, 0);
    introDuration = 3.8;
    introElapsed = 0;
    mode = reducedMotion ? "interactive" : "intro";
  }

  function resetView() {
    targetYaw = 0;
    targetPitch = 0;
    targetZoom = 1;
    hoverPullTarget.set(0, 0, 0);
  }

  function applyOrbitDelta(dx, dy) {
    if (mode === "entering") return;
    if (mode === "intro") skipIntro();
    targetYaw = THREE.MathUtils.clamp(targetYaw - dx * 0.0046, -0.58, 0.58);
    targetPitch = THREE.MathUtils.clamp(targetPitch + dy * 0.0036, -0.45, 0.62);
  }

  function applyZoomDelta(deltaY) {
    if (mode === "entering") return;
    if (mode === "intro") skipIntro();
    targetZoom = THREE.MathUtils.clamp(targetZoom + deltaY * 0.00055, 0.78, 1.24);
  }

  function setPointerNdc(nx, ny) {
    pointerNdcX = THREE.MathUtils.clamp(nx, -1, 1);
    pointerNdcY = THREE.MathUtils.clamp(ny, -1, 1);
  }

  function setFocusLandmark(worldFocusVec) {
    if (!worldFocusVec || mode === "entering") {
      hoverPullTarget.set(0, 0, 0);
      return;
    }
    const base = getPanoramaBase();
    const portrait = currentAspect < 0.95;
    // On mobile portrait, pan generously toward the tapped landmark so side sanctuaries
    // (Brahma Palace, Mandala, Xiangfu Temple) swing cleanly into center frame!
    const pullFactor = portrait ? 0.62 : 0.18;
    hoverPullTarget.copy(worldFocusVec).sub(base.target).multiplyScalar(pullFactor);
    hoverPullTarget.y = THREE.MathUtils.clamp(hoverPullTarget.y, -1.6, 2.6);
  }

  function flyToLandmark(landmarkId, callback) {
    if (mode === "entering") return;
    const vantage = ENTER_VANTAGES[landmarkId] || ENTER_VANTAGES.guide;
    if (reducedMotion) {
      camera.position.copy(vantage.pos);
      camera.lookAt(vantage.target);
      callback?.();
      return;
    }
    mode = "entering";
    enterStartPos.copy(currentPos);
    enterStartTarget.copy(currentLook);
    enterEndPos.copy(vantage.pos);
    enterEndTarget.copy(vantage.target);
    enterElapsed = 0;
    enterDuration = 0.85;
    onEnterComplete = callback || null;
  }

  // Initialize starting pose immediately so frame 1 is perfectly framed
  setAspect(aspect);
  if (mode === "intro") {
    currentPos.copy(shortIntro ? introMidPos : introStartPos);
    currentLook.copy(shortIntro ? introMidLook : introStartLook);
  } else {
    computeInteractivePose(0, currentPos, currentLook);
  }
  camera.position.copy(currentPos);
  camera.lookAt(currentLook);

  function update(elapsed, delta) {
    const dt = Math.min(delta, 0.05);
    const damp = 1 - Math.exp(-dt * 5.2);

    if (mode === "intro") {
      introElapsed += dt;
      const rawT = Math.min(1, introElapsed / introDuration);
      const t = easeOutCubic(rawT);
      computeInteractivePose(elapsed, desiredPos, desiredLook);

      if (shortIntro) {
        currentPos.lerpVectors(introMidPos, desiredPos, t);
        currentLook.lerpVectors(introMidLook, desiredLook, t);
      } else {
        // Smooth quadratic Bezier camera flight from Taihu Gate up to full panorama
        const inv = 1 - t;
        currentPos.set(
          inv * inv * introStartPos.x + 2 * inv * t * introMidPos.x + t * t * desiredPos.x,
          inv * inv * introStartPos.y + 2 * inv * t * introMidPos.y + t * t * desiredPos.y,
          inv * inv * introStartPos.z + 2 * inv * t * introMidPos.z + t * t * desiredPos.z,
        );
        currentLook.set(
          inv * inv * introStartLook.x + 2 * inv * t * introMidLook.x + t * t * desiredLook.x,
          inv * inv * introStartLook.y + 2 * inv * t * introMidLook.y + t * t * desiredLook.y,
          inv * inv * introStartLook.z + 2 * inv * t * introMidLook.z + t * t * desiredLook.z,
        );
      }

      if (rawT >= 1) {
        mode = "interactive";
      }
    } else if (mode === "interactive") {
      currentYaw += (targetYaw - currentYaw) * damp;
      currentPitch += (targetPitch - currentPitch) * damp;
      currentZoom += (targetZoom - currentZoom) * damp;
      hoverPullCurrent.lerp(hoverPullTarget, damp * 0.85);
      computeInteractivePose(elapsed, desiredPos, desiredLook);
      currentPos.lerp(desiredPos, damp);
      currentLook.lerp(desiredLook, damp);
    } else if (mode === "entering") {
      enterElapsed += dt;
      const t = easeInOutCubic(Math.min(1, enterElapsed / enterDuration));
      currentPos.lerpVectors(enterStartPos, enterEndPos, t);
      currentLook.lerpVectors(enterStartTarget, enterEndTarget, t);
      if (enterElapsed >= enterDuration && onEnterComplete) {
        const done = onEnterComplete;
        onEnterComplete = null;
        done();
      }
    }

    camera.position.copy(currentPos);
    camera.lookAt(currentLook);

    return {
      mode,
      introProgress: mode === "intro" ? Math.min(1, introElapsed / introDuration) : 1,
    };
  }

  return {
    camera,
    setAspect,
    skipIntro,
    replayIntro,
    resetView,
    applyOrbitDelta,
    applyZoomDelta,
    setPointerNdc,
    setFocusLandmark,
    flyToLandmark,
    update,
    getMode: () => mode,
  };
}
