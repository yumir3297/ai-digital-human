import * as THREE from "three";
import { sampleTerrainHeight } from "./terrain.js";

function makeSeededRandom(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

function isClearForTree(x, z, y) {
  if (y < 0.72) return false;
  // Keep central axis corridor & stairway clean
  if (Math.abs(x) < 5.4 && z > -16.5 && z < 26.8) return false;
  // Keep Grand Buddha podium & immediate front plaza clean
  if (Math.hypot(x * 0.85, (z + 19.5) * 0.95) < 8.6) return false;
  // Keep Nine Dragons circular plaza clean
  if (Math.hypot(x, z - 10.5) < 8.4) return false;
  // Keep Brahma Palace plaza & forecourt clean
  if (Math.hypot((x - 20.0) * 0.78, (z + 2.5) * 1.05) < 9.8) return false;
  // Keep Five Mudras Mandala island & surrounding Perfume Sea clean
  if (Math.hypot((x - 22.0) * 0.88, (z - 16.5) * 0.94) < 9.8) return false;
  // Keep Xiangfu Temple terrace clean
  if (Math.hypot((x + 18.5) * 0.85, (z - 6.5) * 0.95) < 8.6) return false;
  // Keep Deer-Call Lakeside Mountain Trail peninsula & boardwalk clean
  if (Math.hypot((x + 17.5) * 0.82, (z - 18.0) * 0.92) < 7.8) return false;
  // Keep Five Wisdom Gate plaza clean
  if (Math.hypot(x * 0.75, (z - 24.8) * 1.2) < 6.6) return false;
  return true;
}

/**
 * Builds lush, painterly Jiangnan forest canopies (smooth sculpted organic
 * multi-cluster crowns — zero faceted low-poly balls!) with rich Qinglv
 * mineral color variation and a gentle vertex-shader wind breeze.
 */
export function buildFoliage(qualityTier = "high") {
  const group = new THREE.Group();
  group.name = "lingshan-foliage";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const windUniform = { value: 0 };

  const applyWindShader = (material, swayAmp = 0.14) => {
    material.onBeforeCompile = (shader) => {
      shader.uniforms.uWindTime = windUniform;
      shader.vertexShader = shader.vertexShader
        .replace(
          "#include <common>",
          `#include <common>
           uniform float uWindTime;`,
        )
        .replace(
          "#include <begin_vertex>",
          `#include <begin_vertex>
           vec4 instWorld = instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0);
           float windPhase = instWorld.x * 0.22 + instWorld.z * 0.18 + uWindTime * 1.15;
           float bend = max(0.0, position.y + 0.25) * ${swayAmp.toFixed(3)};
           transformed.x += sin(windPhase) * bend;
           transformed.z += cos(windPhase * 0.82) * bend * 0.6;`,
        );
    };
  };

  // Smooth sculpted soft organic foliage cloud (eliminates harsh faceted triangles!)
  const canopyGeo = new THREE.SphereGeometry(0.96, 12, 9);
  const cPos = canopyGeo.attributes.position;
  for (let i = 0; i < cPos.count; i++) {
    const vx = cPos.getX(i);
    const vy = cPos.getY(i);
    const vz = cPos.getZ(i);
    const organic = 1 + 0.14 * Math.sin(vx * 3.4 + vz * 2.9) * Math.cos(vy * 2.6);
    // Slightly fuller base, gently domed top like Jiangnan camphor & pine canopies
    const yProfile = vy < 0 ? vy * 0.62 : vy * 0.84;
    cPos.setXYZ(i, vx * organic, yProfile, vz * organic);
  }
  canopyGeo.computeVertexNormals();
  ownedGeometries.push(canopyGeo);

  const trunkGeo = new THREE.CylinderGeometry(0.08, 0.16, 1.35, 6);
  trunkGeo.translate(0, 0.68, 0);
  ownedGeometries.push(trunkGeo);

  const canopyMat = new THREE.MeshStandardMaterial({
    color: "#ffffff",
    roughness: 0.88,
    metalness: 0.01,
    flatShading: false,
  });
  applyWindShader(canopyMat, 0.12);
  ownedMaterials.push(canopyMat);

  const trunkMat = new THREE.MeshStandardMaterial({
    color: "#5b483a",
    roughness: 0.9,
  });
  ownedMaterials.push(trunkMat);

  const placements = [];
  const rand = makeSeededRandom(20261224);

  // 1. Curated Bodhi Tree Avenue (菩提大道) flanking central approach
  for (let z = 16.2; z >= -13.2; z -= 2.75) {
    if (z > 3.2 && z < 16.0) continue;
    for (const side of [-1, 1]) {
      const tx = side * (4.35 + rand() * 0.45);
      const tz = z + (rand() - 0.5) * 0.35;
      const ty = sampleTerrainHeight(tx, tz);
      if (ty > 0.55) {
        placements.push({ x: tx, y: ty, z: tz, scale: 0.85 + rand() * 0.25, kind: "bodhi" });
      }
    }
  }

  // 2. Dense, lush forest blanketing Little Lingshan slopes & flanking ridges
  const targetForestCount = qualityTier === "low" ? 320 : qualityTier === "medium" ? 540 : 760;
  let attempts = 0;
  while (placements.length < targetForestCount && attempts < targetForestCount * 10) {
    attempts++;
    const tx = (rand() - 0.5) * 100;
    const tz = -46 + rand() * 72;
    const ty = sampleTerrainHeight(tx, tz);
    if (!isClearForTree(tx, tz, ty)) continue;

    // Keep only the immediate base ring around the Buddha podium clear while letting lush trees clothe the amphitheater bowl
    const amphDist = Math.hypot(tx * 0.85, (tz + 20.5) * 1.1);
    if (tz < -16 && amphDist < 9.8 && rand() < 0.55) continue;

    const mountainDensity = tz < -8 ? 1.0 : 0.78;
    if (rand() > mountainDensity) continue;

    const scale = 0.9 + rand() * 1.25;
    placements.push({ x: tx, y: ty, z: tz, scale, kind: rand() > 0.28 ? "pine" : "camphor" });
  }

  const trunkCount = placements.length;
  const puffCount = placements.length * 3; // 3 overlapping puffs per tree = rich billowing canopy!

  const trunkInst = new THREE.InstancedMesh(trunkGeo, trunkMat, trunkCount);
  trunkInst.castShadow = qualityTier === "high";
  trunkInst.receiveShadow = true;

  const canopyInst = new THREE.InstancedMesh(canopyGeo, canopyMat, puffCount);
  canopyInst.castShadow = qualityTier !== "low";
  canopyInst.receiveShadow = true;

  const dummy = new THREE.Object3D();
  const palette = [
    new THREE.Color("#255346"), // deep pine jade
    new THREE.Color("#2e6150"), // malachite mountain green
    new THREE.Color("#3b7057"), // lush camphor green
    new THREE.Color("#4f7f59"), // sunlit morning foliage
    new THREE.Color("#22494b"), // blue-pine shadow teal
    new THREE.Color("#698c56"), // warm sunlit bodhi sage
  ];
  const color = new THREE.Color();

  for (let i = 0; i < placements.length; i++) {
    const p = placements[i];
    const yaw = rand() * Math.PI * 2;

    // Trunk
    dummy.position.set(p.x, p.y - 0.14, p.z);
    dummy.rotation.set(0, yaw, 0);
    dummy.scale.set(p.scale, p.scale * (0.85 + rand() * 0.3), p.scale);
    dummy.updateMatrix();
    trunkInst.setMatrixAt(i, dummy.matrix);

    const basePalette = p.kind === "bodhi" ? palette[5] : palette[Math.floor(rand() * 5)];
    color.copy(basePalette).offsetHSL((rand() - 0.5) * 0.018, (rand() - 0.5) * 0.04, (rand() - 0.5) * 0.04);

    // Puff 1: broad base canopy
    dummy.position.set(p.x, p.y + 1.08 * p.scale, p.z);
    dummy.rotation.set(0, yaw, 0);
    dummy.scale.set(p.scale * 1.24, p.scale * 0.88, p.scale * 1.18);
    dummy.updateMatrix();
    canopyInst.setMatrixAt(i * 3, dummy.matrix);
    canopyInst.setColorAt(i * 3, color);

    // Puff 2: side organic lobe
    const a1 = yaw + 1.3;
    dummy.position.set(
      p.x + Math.cos(a1) * 0.42 * p.scale,
      p.y + 1.38 * p.scale,
      p.z + Math.sin(a1) * 0.42 * p.scale,
    );
    dummy.rotation.set(0, yaw + 0.7, 0);
    dummy.scale.set(p.scale * 0.92, p.scale * 0.8, p.scale * 0.92);
    dummy.updateMatrix();
    canopyInst.setMatrixAt(i * 3 + 1, dummy.matrix);
    color.offsetHSL(0.008, 0.02, 0.04);
    canopyInst.setColorAt(i * 3 + 1, color);

    // Puff 3: sunlit upper crown
    const a2 = yaw + 3.6;
    dummy.position.set(
      p.x + Math.cos(a2) * 0.24 * p.scale,
      p.y + 1.76 * p.scale,
      p.z + Math.sin(a2) * 0.24 * p.scale,
    );
    dummy.rotation.set(0, yaw + 1.6, 0);
    dummy.scale.set(p.scale * 0.78, p.scale * 0.74, p.scale * 0.78);
    dummy.updateMatrix();
    canopyInst.setMatrixAt(i * 3 + 2, dummy.matrix);
    color.offsetHSL(0.012, 0.03, 0.055);
    canopyInst.setColorAt(i * 3 + 2, color);
  }

  trunkInst.instanceMatrix.needsUpdate = true;
  canopyInst.instanceMatrix.needsUpdate = true;
  if (canopyInst.instanceColor) canopyInst.instanceColor.needsUpdate = true;

  group.add(trunkInst);
  group.add(canopyInst);

  return {
    group,
    treeCount: placements.length,
    update(elapsed, reducedMotion = false) {
      windUniform.value = reducedMotion ? 0 : elapsed;
    },
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
