import * as THREE from "three";

function smoothstep(edge0, edge1, x) {
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

function hash2D(x, z) {
  const s = Math.sin(x * 127.1 + z * 311.7) * 43758.5453123;
  return s - Math.floor(s);
}

function valueNoise(x, z) {
  const ix = Math.floor(x);
  const iz = Math.floor(z);
  const fx = x - ix;
  const fz = z - iz;
  const ux = fx * fx * (3 - 2 * fx);
  const uz = fz * fz * (3 - 2 * fz);
  const a = hash2D(ix, iz);
  const b = hash2D(ix + 1, iz);
  const c = hash2D(ix, iz + 1);
  const d = hash2D(ix + 1, iz + 1);
  return a + (b - a) * ux + (c - a) * uz + (a - b - c + d) * ux * uz;
}

function fbm(x, z) {
  let value = 0;
  let amp = 0.5;
  let freq = 1;
  for (let i = 0; i < 4; i++) {
    value += amp * (valueNoise(x * freq, z * freq) * 2 - 1);
    freq *= 2.04;
    amp *= 0.48;
  }
  return value;
}

/**
 * Deterministic sculpted heightfield for Wuxi Lingshan Scenic Area.
 * Refined in Round 1: sculpted twin-peak mountain saddle behind the Grand Buddha
 * so the Buddha's majestic bronze silhouette crowns proudly against the golden
 * morning sky & layered distant Qinglv mountains!
 */
export function sampleTerrainHeight(x, z) {
  const organic = fbm(x * 0.048 + 3.1, z * 0.048 - 1.7);
  const fine = fbm(x * 0.14 - 4.2, z * 0.14 + 2.5);

  // Base landmass gently descending southward to Perfume Sea & Taihu Lake
  let h = 1.45 - smoothstep(10, 29, z) * 3.6 + organic * 0.95 + fine * 0.2;

  // Sculpted Little Lingshan horseshoe ridge with a graceful saddle behind the Buddha
  // so the upper torso & head of the 88m Buddha rise cleanly into the golden morning sky!
  const saddlePeak = Math.exp(-Math.pow(x / 22, 2) - Math.pow((z + 36) / 14, 2)) * 10.2;
  const leftPeak = Math.exp(-Math.pow((x + 25) / 16, 2) - Math.pow((z + 24) / 18, 2)) * 14.8;
  const rightPeak = Math.exp(-Math.pow((x - 28) / 17, 2) - Math.pow((z + 25) / 19, 2)) * 13.8;

  // Iconic curved terraced hillside shelves hugging behind the Buddha (like the real aerial photo!)
  const amphDist = Math.hypot(x * 0.82, (z + 21.5) * 1.12);
  const amphShell = Math.exp(-Math.pow((amphDist - 11.5) / 5.2, 2)) * 2.8;
  const terraceRipple = (Math.sin(amphDist * 1.45) * 0.5 + 0.5) * Math.exp(-Math.pow((amphDist - 10.5) / 4.2, 2)) * 0.55;

  h += saddlePeak + leftPeak + rightPeak + amphShell + terraceRipple;

  // Gentle western pine ridge behind Xiangfu Temple & eastern hill behind Brahma Palace
  const westRidge = Math.exp(-Math.pow((x + 31) / 14, 2) - Math.pow((z - 4) / 15, 2)) * 7.2;
  const eastRidge = Math.exp(-Math.pow((x - 37) / 14, 2) - Math.pow((z + 2) / 16, 2)) * 6.8;
  h += westRidge + eastRidge;

  // Carve generous Perfume Sea channel & Eastern Lotus Lake (water at y = 0)
  const channelMask = Math.exp(-Math.pow((z - 20.5) / 4.6, 2)) * smoothstep(-36, -16, x) * (1 - smoothstep(28, 46, x));
  const eastLakeMask = Math.exp(-Math.pow((x - 21.8) / 13.5, 2) - Math.pow((z - 16.2) / 9.8, 2));
  const southLakeMask = smoothstep(26.2, 34.5, z);
  const waterDepression = Math.max(channelMask * 3.1, eastLakeMask * 3.3, southLakeMask * 3.4);
  h -= waterDepression;

  const blendPlateau = (px, pz, rx, rz, targetY, falloff = 5.2) => {
    const d = Math.hypot((x - px) / rx, (z - pz) / rz);
    const w = 1 - smoothstep(1.0, 1.0 + falloff / Math.min(rx, rz), d);
    h = h * (1 - w) + targetY * w;
  };

  // 1. Grand Buddha Podium Terrace
  blendPlateau(0, -19.5, 7.6, 6.2, 6.2, 5.2);

  // 2. Central 216-Step Ascent Corridor
  if (Math.abs(x) < 9.5 && z >= -16 && z <= 4) {
    const tAxis = smoothstep(3.5, -14.0, z);
    const axisY = 1.05 + tAxis * (6.2 - 1.05);
    const wx = 1 - smoothstep(3.4, 8.8, Math.abs(x));
    const wz = smoothstep(4.5, 2.0, z) * smoothstep(-16.5, -13.0, z);
    const w = wx * wz;
    h = h * (1 - w) + axisY * w;
  }

  // 3. Nine Dragons Bathing Circular Plaza
  blendPlateau(0, 10.5, 8.2, 7.8, 1.05, 4.5);

  // 4. Southern Entry Plaza (Five Wisdom Gate — pulled slightly closer for balanced framing)
  blendPlateau(0, 24.8, 6.8, 3.2, 0.72, 2.5);

  // 5. Lingshan Brahma Palace Elevated East Terrace
  blendPlateau(20.0, -2.5, 9.8, 7.2, 2.55, 4.8);

  // 6. Five Mudras Mandala Island (surrounded cleanly by turquoise Perfume Sea!)
  const mandalaDist = Math.hypot((x - 22.0) / 6.0, (z - 16.5) / 5.3);
  if (mandalaDist < 1.35) {
    const islandW = 1 - smoothstep(0.84, 1.22, mandalaDist);
    h = h * (1 - islandW) + 0.68 * islandW;
  }

  // 7. Xiangfu Temple & Western Panoramic Overlook Terrace
  blendPlateau(-18.5, 6.5, 7.8, 6.6, 3.15, 4.6);

  // 8. Southwest Lakeside Peninsula for Deer-Call Mountain Trail (山径跑酷 · 离线游园)
  const trailDist = Math.hypot((x + 17.5) / 5.4, (z - 18.0) / 4.8);
  if (trailDist < 1.38) {
    const trailW = 1 - smoothstep(0.84, 1.24, trailDist);
    h = h * (1 - trailW) + 0.92 * trailW;
  }

  // Ensure Perfume Sea channel under Fivefold Bridges stays deeply submerged
  const bridgeChannel = Math.exp(-Math.pow((z - 20.5) / 2.7, 2)) * (1 - smoothstep(10, 18, Math.abs(x)));
  if (bridgeChannel > 0.02) {
    h = Math.min(h, -1.35 * bridgeChannel + h * (1 - bridgeChannel));
  }

  // Smoothly dip outer shores into Taihu Lake mist
  const edgeDist = Math.max(Math.abs(x), Math.abs(z));
  if (edgeDist > 48 && z > -10) {
    const fade = smoothstep(48, 60, edgeDist);
    h = h * (1 - fade) + (-1.9) * fade;
  }

  return h;
}

/**
 * Builds the continuous sculpted Lingshan terrain with rich Song-Dynasty
 * Blue-Green (Qinglv) mineral vertex coloring + painterly brush texture,
 * plus three layered distant ink-wash mountain rings rising gracefully into the morning sky.
 */
export function buildTerrain(textures, qualityTier = "high") {
  const group = new THREE.Group();
  group.name = "lingshan-terrain";

  const ownedGeometries = [];
  const ownedMaterials = [];

  const segs = qualityTier === "low" ? 96 : qualityTier === "medium" ? 140 : 176;
  const size = 128;
  const geo = new THREE.PlaneGeometry(size, size, segs, segs);
  geo.rotateX(-Math.PI / 2);

  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const z = pos.getZ(i);
    pos.setY(i, sampleTerrainHeight(x, z));
  }
  geo.computeVertexNormals();

  // Authentic Qinglv (Blue-Green) Shan-Shui mineral palette — richer emerald/malachite/celadon, zero muddy olive!
  const colors = new Float32Array(pos.count * 3);
  const normals = geo.attributes.normal;

  const cWetShore = new THREE.Color("#526c6b");
  const cPlazaStone = new THREE.Color("#e4dbc9");
  const cEmeraldLow = new THREE.Color("#2f6354");
  const cMalachiteMid = new THREE.Color("#245850");
  const cAzuritePeak = new THREE.Color("#214c59");
  const cSunlitMoss = new THREE.Color("#6b966a");
  const cCliffRock = new THREE.Color("#737f78");
  const cWarmSand = new THREE.Color("#b4a385");
  const tmpColor = new THREE.Color();

  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    const z = pos.getZ(i);
    const ny = normals.getY(i);
    const slope = 1 - Math.max(0, Math.min(1, ny));
    const n = fbm(x * 0.1, z * 0.1);

    if (y < 0.25) {
      tmpColor.copy(cWetShore).lerp(cWarmSand, smoothstep(-0.8, 0.25, y) * 0.42);
    } else {
      const hT = smoothstep(0.5, 14.5, y);
      tmpColor.copy(cEmeraldLow).lerp(cMalachiteMid, smoothstep(0.0, 0.55, hT));
      tmpColor.lerp(cAzuritePeak, smoothstep(0.45, 0.95, hT) * 0.62);

      // Warm morning sunlit mineral-green highlight on southeast-facing slopes
      const sunlit = smoothstep(0.0, 0.62, normals.getX(i) * 0.68 + normals.getZ(i) * 0.45 + 0.2);
      tmpColor.lerp(cSunlitMoss, sunlit * (0.28 + hT * 0.24));
      tmpColor.offsetHSL(n * 0.016, n * 0.035, n * 0.03);

      // Subtle granite cliff ledges on steep slopes (kept lush jade-green behind Buddha!)
      const rockMask = smoothstep(0.32, 0.62, slope);
      tmpColor.lerp(cCliffRock, rockMask * 0.24);

      // Subtle terraced green hedge bands hugging behind the Buddha
      const amphDist = Math.hypot(x * 0.82, (z + 21.5) * 1.12);
      if (z < -18 && amphDist > 7.5 && amphDist < 15.5) {
        const band = smoothstep(0.78, 0.96, Math.sin(amphDist * 1.45) * 0.5 + 0.5);
        tmpColor.lerp(cSunlitMoss, band * 0.24);
      }
    }

    // Architectural stone plazas & ceremonial walkways
    const nineDragonsMask = 1 - smoothstep(6.2, 8.6, Math.hypot(x, z - 10.5));
    const brahmaMask = 1 - smoothstep(7.2, 10.4, Math.hypot((x - 20) * 0.88, (z + 2.5) * 1.15));
    const buddhaBaseMask = 1 - smoothstep(5.8, 8.4, Math.hypot(x * 0.9, (z + 19.5) * 1.1));
    const entryMask = 1 - smoothstep(4.2, 6.8, Math.hypot(x * 0.8, (z - 24.8) * 1.35));
    const xiangfuMask = 1 - smoothstep(5.4, 8.0, Math.hypot((x + 18.5) * 0.95, (z - 6.5) * 1.05));
    const trailShoreMask = 1 - smoothstep(3.8, 5.4, Math.hypot((x + 17.5) * 0.92, (z - 18.0) * 1.05));
    const mandalaShoreMask = 1 - smoothstep(4.7, 6.0, Math.hypot((x - 22.0) * 0.95, (z - 16.5) * 1.08));
    const axisCorridor = (1 - smoothstep(2.4, 4.3, Math.abs(x))) * smoothstep(26, 23.5, z) * smoothstep(-16.5, -13.5, z);
    const stoneWeight = Math.max(
      nineDragonsMask,
      brahmaMask * 0.92,
      buddhaBaseMask * 0.92,
      entryMask * 0.9,
      xiangfuMask * 0.82,
      trailShoreMask * 0.76,
      mandalaShoreMask * 0.85,
      axisCorridor * 0.85,
    );
    if (stoneWeight > 0.01 && y > 0.15) {
      tmpColor.lerp(cPlazaStone, stoneWeight * 0.84);
    }

    colors[i * 3] = tmpColor.r;
    colors[i * 3 + 1] = tmpColor.g;
    colors[i * 3 + 2] = tmpColor.b;
  }
  geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));

  const terrainMat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    map: textures.terrainDetailMap,
    roughness: 0.86,
    metalness: 0.02,
  });

  const terrainMesh = new THREE.Mesh(geo, terrainMat);
  terrainMesh.receiveShadow = true;
  terrainMesh.castShadow = true;
  terrainMesh.name = "terrain-surface";
  group.add(terrainMesh);
  ownedGeometries.push(geo);
  ownedMaterials.push(terrainMat);

  // Carved stone quay ring around Five Mudras Mandala island
  const quayGeo = new THREE.CylinderGeometry(5.6, 6.0, 1.25, 40, 1, false);
  const quayMat = new THREE.MeshStandardMaterial({
    map: textures.stoneColor,
    color: "#e6decf",
    roughness: 0.8,
    metalness: 0.04,
  });
  const mandalaQuay = new THREE.Mesh(quayGeo, quayMat);
  mandalaQuay.position.set(22.0, 0.14, 16.5);
  mandalaQuay.scale.set(1.04, 1, 0.92);
  mandalaQuay.receiveShadow = true;
  mandalaQuay.castShadow = true;
  group.add(mandalaQuay);
  ownedGeometries.push(quayGeo);
  ownedMaterials.push(quayMat);

  // Distant Ink-Wash Layered Qinglv Mountain Rings (visible across the upper sky horizon!)
  const ringConfigs = [
    {
      radius: 84,
      baseHeight: 15,
      amp: 13,
      freqA: 5,
      freqB: 11,
      phase: 0.4,
      nearColor: "#3f6e72",
      farColor: "#d4ddd5",
      opacity: 0.96,
    },
    {
      radius: 114,
      baseHeight: 22,
      amp: 16,
      freqA: 4,
      freqB: 9,
      phase: 1.9,
      nearColor: "#6d969a",
      farColor: "#e4ddd0",
      opacity: 0.84,
    },
    {
      radius: 148,
      baseHeight: 27,
      amp: 18,
      freqA: 3,
      freqB: 7,
      phase: 3.2,
      nearColor: "#9cb7b9",
      farColor: "#f0e7d6",
      opacity: 0.65,
    },
  ];

  const distantRings = [];
  for (let rIdx = 0; rIdx < ringConfigs.length; rIdx++) {
    const cfg = ringConfigs[rIdx];
    const radialSegs = qualityTier === "low" ? 64 : 96;
    const cyl = new THREE.CylinderGeometry(cfg.radius, cfg.radius + 10, 1, radialSegs, 4, true);
    const p = cyl.attributes.position;
    for (let i = 0; i < p.count; i++) {
      const vx = p.getX(i);
      const vy = p.getY(i);
      const vz = p.getZ(i);
      const angle = Math.atan2(vz, vx);
      const northWeight = smoothstep(0.28, -0.85, Math.sin(angle));
      const ridge =
        Math.sin(angle * cfg.freqA + cfg.phase) * 0.55 +
        Math.cos(angle * cfg.freqB - cfg.phase * 1.3) * 0.3 +
        Math.sin(angle * (cfg.freqB + 6) + 0.8) * 0.15;
      const peakH = (cfg.baseHeight * (0.25 + 0.78 * northWeight)) + (ridge * 0.5 + 0.5) * cfg.amp * (0.3 + 0.76 * northWeight);
      const topNorm = vy + 0.5;
      p.setY(i, -4.0 + topNorm * (peakH + 4.0));
    }
    cyl.computeVertexNormals();

    const ringMat = new THREE.ShaderMaterial({
      side: THREE.BackSide,
      transparent: true,
      depthWrite: false,
      uniforms: {
        uColorBottom: { value: new THREE.Color(cfg.farColor) },
        uColorTop: { value: new THREE.Color(cfg.nearColor) },
        uSunColor: { value: new THREE.Color("#f8e2ba") },
        uOpacity: { value: cfg.opacity },
      },
      vertexShader: /* glsl */ `
        varying vec2 vUv;
        varying vec3 vWorldPos;
        void main() {
          vUv = uv;
          vec4 wp = modelMatrix * vec4(position, 1.0);
          vWorldPos = wp.xyz;
          gl_Position = projectionMatrix * viewMatrix * wp;
        }
      `,
      fragmentShader: /* glsl */ `
        uniform vec3 uColorBottom;
        uniform vec3 uColorTop;
        uniform vec3 uSunColor;
        uniform float uOpacity;
        varying vec2 vUv;
        varying vec3 vWorldPos;
        void main() {
          float h = smoothstep(0.08, 0.9, vUv.y);
          vec3 col = mix(uColorBottom, uColorTop, h);
          vec3 dir = normalize(vWorldPos);
          float sunGlow = pow(max(0.0, dot(dir, normalize(vec3(0.72, 0.22, 0.65)))), 3.0);
          col = mix(col, uSunColor, sunGlow * 0.36);
          float baseFade = smoothstep(0.04, 0.42, vUv.y);
          col = mix(col, uColorBottom, (1.0 - baseFade) * 0.52);
          gl_FragColor = vec4(col, uOpacity * smoothstep(0.0, 0.12, vUv.y));
        }
      `,
    });

    const ringMesh = new THREE.Mesh(cyl, ringMat);
    ringMesh.name = `distant-mountain-ring-${rIdx}`;
    group.add(ringMesh);
    distantRings.push(ringMesh);
    ownedGeometries.push(cyl);
    ownedMaterials.push(ringMat);
  }

  return {
    group,
    terrainMesh,
    distantRings,
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
