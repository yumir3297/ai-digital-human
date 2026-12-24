import * as THREE from "three";
import { createPortalTextures } from "./textures.js";
import { buildSky } from "./sky.js";
import { buildTerrain } from "./terrain.js";
import { buildWater } from "./water.js";
import { buildBuddhaLandmark } from "./landmarks/buddha.js";
import { buildBrahmaPalace } from "./landmarks/brahmaPalace.js";
import { buildMandalaLandmark } from "./landmarks/mandala.js";
import { buildNineDragons } from "./landmarks/nineDragons.js";
import { buildGateAndTemple } from "./landmarks/gateAndTemple.js";
import { buildMountainTrailLandmark } from "./landmarks/mountainTrail.js";
import { buildFoliage } from "./foliage.js";
import { buildAtmosphere } from "./atmosphere.js";

/**
 * Assembles the complete Wuxi Lingshan 3D world with cohesive golden morning
 * lighting, shadows, landmarks, instanced flora, and atmospheric life.
 */
export function createLingshanWorld({ qualityTier = "high" } = {}) {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#efe4cf");
  // Luminous golden-ivory morning mist matching the sky horizon
  scene.fog = new THREE.FogExp2("#efe4cf", 0.0052);

  const textures = createPortalTextures();
  const sky = buildSky(qualityTier);
  scene.add(sky.group);

  // =========================================================================
  // Lighting Rig: Warm Jiangnan Morning Key + Airy Mineral Sky Fill + Rim
  // =========================================================================
  const hemiLight = new THREE.HemisphereLight("#d8e8ee", "#647a69", 1.08);
  scene.add(hemiLight);

  const sunLight = new THREE.DirectionalLight("#ffe8c2", 2.28);
  sunLight.position.copy(sky.sunDirection).multiplyScalar(78);
  sunLight.castShadow = true;
  const shadowSize = qualityTier === "high" ? 2048 : qualityTier === "medium" ? 1024 : 512;
  sunLight.shadow.mapSize.set(shadowSize, shadowSize);
  sunLight.shadow.camera.left = -46;
  sunLight.shadow.camera.right = 46;
  sunLight.shadow.camera.top = 42;
  sunLight.shadow.camera.bottom = -42;
  sunLight.shadow.camera.near = 18;
  sunLight.shadow.camera.far = 165;
  sunLight.shadow.bias = -0.0005;
  sunLight.shadow.normalBias = 0.035;
  scene.add(sunLight);

  // Airy cool sky fill from northwest so shaded slopes & slate roofs stay crisp and luminous
  const coolFill = new THREE.DirectionalLight("#b0d3e4", 0.72);
  coolFill.position.set(-48, 30, -32);
  scene.add(coolFill);

  // Delicate warm bounce rim from Taihu Lake water to sculpt architectural edges
  const waterBounce = new THREE.DirectionalLight("#f7dca8", 0.42);
  waterBounce.position.set(16, 10, 52);
  scene.add(waterBounce);

  // =========================================================================
  // World Modules
  // =========================================================================
  const terrain = buildTerrain(textures, qualityTier);
  scene.add(terrain.group);

  const water = buildWater(sky.sunDirection, qualityTier);
  scene.add(water.mesh);

  const landmarks = [
    buildBuddhaLandmark(textures),
    buildBrahmaPalace(textures),
    buildGateAndTemple(textures),
    buildNineDragons(textures),
    buildMandalaLandmark(textures),
    buildMountainTrailLandmark(textures),
  ];

  const landmarkMap = new Map();
  const hitTargets = [];
  for (const lm of landmarks) {
    scene.add(lm.group);
    landmarkMap.set(lm.id, lm);
    if (lm.hitTarget) hitTargets.push(lm.hitTarget);
  }

  const foliage = buildFoliage(qualityTier);
  scene.add(foliage.group);

  const atmosphere = buildAtmosphere(textures, qualityTier);
  scene.add(atmosphere.group);

  // Smooth highlight state per landmark
  const highlightState = new Map(landmarks.map((lm) => [lm.id, { current: 0, target: 0 }]));
  let activeFocusId = null;

  function setFocusedLandmark(id) {
    activeFocusId = id || null;
    for (const lm of landmarks) {
      const st = highlightState.get(lm.id);
      if (st) st.target = lm.id === activeFocusId ? 1 : 0;
    }
    atmosphere.setRouteHighlight(activeFocusId === "route");
  }

  function update(elapsed, delta, camera, reducedMotion = false) {
    sky.update(reducedMotion ? 0 : elapsed);
    water.update(reducedMotion ? 0 : elapsed);
    foliage.update(elapsed, reducedMotion);
    atmosphere.update(elapsed, delta, camera, reducedMotion);

    const step = Math.min(1, delta * 6);
    for (const lm of landmarks) {
      lm.update(reducedMotion ? 0 : elapsed, delta);
      const st = highlightState.get(lm.id);
      if (st && Math.abs(st.target - st.current) > 0.002) {
        st.current += (st.target - st.current) * step;
        lm.setHighlight(st.current);
      }
    }
  }

  function dispose() {
    sky.dispose();
    terrain.dispose();
    water.dispose();
    foliage.dispose();
    atmosphere.dispose();
    for (const lm of landmarks) lm.dispose();
    sunLight.shadow.map?.dispose();
    textures.dispose();
    scene.clear();
  }

  return {
    scene,
    landmarks,
    landmarkMap,
    hitTargets,
    treeCount: foliage.treeCount,
    setFocusedLandmark,
    getLandmark(id) {
      return landmarkMap.get(id) || null;
    },
    update,
    dispose,
  };
}
