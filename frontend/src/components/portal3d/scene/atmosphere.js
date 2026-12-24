import * as THREE from "three";
import { sampleTerrainHeight } from "./terrain.js";

/**
 * Builds subtle, layered atmospheric life:
 * 1) Drifting morning mountain valley mist ribbons (流岚薄雾)
 * 2) Graceful high-altitude gliding white egrets (江南白鹭)
 * 3) Restrained luminous golden-jade tour route silk paths (游览金脉 + 鹿鸣湖畔山径)
 * 4) Drifting golden osmanthus & blossom petals (桂花落英)
 * 5) Rising Zen incense smoke wisps (袅袅禅烟) from Buddha cauldron & Xiangfu Temple
 * 6) Shimmering Nine Dragons water-mist sparkles & morning sunlit dust motes (水雾与晨光浮尘)
 */
export function buildAtmosphere(textures, qualityTier = "high") {
  const group = new THREE.Group();
  group.name = "lingshan-atmosphere";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownGeo = (g) => { ownedGeometries.push(g); return g; };
  const ownMat = (m) => { ownedMaterials.push(m); return m; };

  const pixelRatio = typeof window !== "undefined" ? Math.min(window.devicePixelRatio || 1, 2) : 1;

  // =========================================================================
  // 1. Drifting Mountain Valley Mist Ribbons (流岚云带)
  // =========================================================================
  const mistGroup = new THREE.Group();
  group.add(mistGroup);

  const mistGeo = ownGeo(new THREE.PlaneGeometry(1, 1));
  const mistSpecs = [
    { x: -16, y: 11.5, z: -26, w: 34, h: 11, opacity: 0.3, speed: 0.28, amp: 4.5, phase: 0.2 },
    { x: 18, y: 10.2, z: -24, w: 36, h: 10.5, opacity: 0.28, speed: 0.24, amp: 5.0, phase: 1.8 },
    { x: 0, y: 14.5, z: -38, w: 54, h: 14, opacity: 0.34, speed: 0.19, amp: 6.2, phase: 3.1 },
    { x: -28, y: 5.2, z: 16, w: 28, h: 7.5, opacity: 0.22, speed: 0.32, amp: 3.8, phase: 2.2 },
    { x: 30, y: 4.8, z: 22, w: 30, h: 8, opacity: 0.22, speed: 0.26, amp: 4.2, phase: 4.1 },
    { x: -6, y: 2.6, z: 32, w: 34, h: 6.5, opacity: 0.18, speed: 0.35, amp: 3.4, phase: 0.9 },
  ];
  const mistPlanes = [];
  const activeMistSpecs = qualityTier === "low" ? mistSpecs.slice(0, 4) : mistSpecs;

  for (const spec of activeMistSpecs) {
    const mMat = ownMat(new THREE.MeshBasicMaterial({
      map: textures.mistSprite,
      transparent: true,
      opacity: spec.opacity,
      depthWrite: false,
      side: THREE.DoubleSide,
    }));
    const plane = new THREE.Mesh(mistGeo, mMat);
    plane.position.set(spec.x, spec.y, spec.z);
    plane.scale.set(spec.w, spec.h, 1);
    plane.renderOrder = 4;
    mistGroup.add(plane);
    mistPlanes.push({ mesh: plane, spec });
  }

  // =========================================================================
  // 2. Graceful Gliding White Egrets (高空盘旋江南白鹭)
  // =========================================================================
  const birdCount = qualityTier === "low" ? 3 : 5;
  const birds = [];
  const wingShape = new THREE.Shape();
  wingShape.moveTo(0, 0);
  wingShape.quadraticCurveTo(0.22, 0.08, 0.48, -0.02);
  wingShape.quadraticCurveTo(0.22, -0.05, 0, -0.06);
  wingShape.closePath();
  const wingGeo = ownGeo(new THREE.ShapeGeometry(wingShape, 6));
  wingGeo.rotateX(Math.PI / 2);
  const birdMat = ownMat(new THREE.MeshBasicMaterial({
    color: "#f4efe4",
    side: THREE.DoubleSide,
    transparent: true,
    opacity: 0.78,
  }));

  for (let i = 0; i < birdCount; i++) {
    const bird = new THREE.Group();
    const leftWing = new THREE.Mesh(wingGeo, birdMat);
    const rightWing = new THREE.Mesh(wingGeo, birdMat);
    rightWing.scale.x = -1;
    bird.add(leftWing);
    bird.add(rightWing);
    group.add(bird);

    birds.push({
      root: bird,
      leftWing,
      rightWing,
      radiusX: 18 + (i % 3) * 8.0,
      radiusZ: 12 + (i % 3) * 5.0,
      centerX: i % 2 === 0 ? 5 : -6,
      centerZ: -12 - i * 2.4,
      altitude: 19.5 + (i % 3) * 2.6,
      speed: 0.12 + (i % 3) * 0.024,
      phase: i * 1.4,
      flapSpeed: 4.2 + (i % 3) * 0.5,
    });
  }

  // =========================================================================
  // 3. Flowing Golden-Jade Tour Route Silk Paths (游览金脉 + 湖畔山径)
  // =========================================================================
  const liftPoint = (x, z, extra = 0.28) => new THREE.Vector3(x, Math.max(0.45, sampleTerrainHeight(x, z)) + extra, z);

  const mainRouteCurve = new THREE.CatmullRomCurve3([
    liftPoint(0, 25.4, 0.3),
    liftPoint(0, 20.5, 1.38),
    liftPoint(0, 15.8, 0.34),
    liftPoint(3.4, 13.8, 0.34),
    liftPoint(4.8, 10.5, 0.36),
    liftPoint(3.2, 6.2, 0.36),
    liftPoint(0, 3.2, 0.36),
    liftPoint(0, -5.5, 0.42),
    liftPoint(0, -13.6, 0.45),
  ]);

  const eastBranchCurve = new THREE.CatmullRomCurve3([
    liftPoint(4.8, 10.5, 0.36),
    liftPoint(10.6, 6.0, 0.34),
    liftPoint(16.2, 3.0, 0.38),
    liftPoint(20.6, 9.5, 1.12),
    liftPoint(21.6, 13.2, 0.35),
  ]);

  const westBranchCurve = new THREE.CatmullRomCurve3([
    liftPoint(-4.6, 10.5, 0.36),
    liftPoint(-11.2, 9.2, 0.36),
    liftPoint(-15.6, 7.6, 0.42),
  ]);

  const trailBranchCurve = new THREE.CatmullRomCurve3([
    liftPoint(-4.2, 13.2, 0.35),
    liftPoint(-8.8, 15.6, 0.45),
    liftPoint(-13.4, 17.4, 0.45),
    liftPoint(-16.2, 18.0, 0.42),
  ]);

  const routeMat = ownMat(new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    uniforms: {
      uTime: { value: 0 },
      uHighlight: { value: 0.0 },
      uColorA: { value: new THREE.Color("#ecd080") },
      uColorB: { value: new THREE.Color("#9be0c8") },
    },
    vertexShader: /* glsl */ `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: /* glsl */ `
      uniform float uTime;
      uniform float uHighlight;
      uniform vec3 uColorA;
      uniform vec3 uColorB;
      varying vec2 vUv;
      void main() {
        float pulse = fract(vUv.x * 2.2 - uTime * 0.28);
        float head = smoothstep(0.0, 0.14, pulse) * (1.0 - smoothstep(0.14, 0.65, pulse));
        float baseGlow = 0.20 + uHighlight * 0.44;
        vec3 col = mix(uColorB, uColorA, 0.55 + head * 0.45);
        float alpha = clamp(baseGlow + head * (0.48 + uHighlight * 0.36), 0.0, 0.9);
        gl_FragColor = vec4(col, alpha);
      }
    `,
  }));

  for (const curve of [mainRouteCurve, eastBranchCurve, westBranchCurve, trailBranchCurve]) {
    const tube = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(curve, 44, 0.1, 6, false)), routeMat);
    tube.renderOrder = 3;
    group.add(tube);
  }

  // =========================================================================
  // 4. Drifting Golden Osmanthus & Blossom Petals (桂花与落英飘瓣)
  // =========================================================================
  const petalCount = qualityTier === "high" ? 130 : qualityTier === "medium" ? 72 : 34;
  const petalPos = new Float32Array(petalCount * 3);
  const petalSeed = new Float32Array(petalCount * 3); // x: phase, y: speed, z: tint(0=gold,1=blossom)
  for (let i = 0; i < petalCount; i++) {
    const h1 = Math.sin(i * 73.13 + 1.1) * 43758.5453;
    const h2 = Math.sin(i * 19.71 + 4.3) * 43758.5453;
    const h3 = Math.sin(i * 53.97 + 9.2) * 43758.5453;
    const r1 = h1 - Math.floor(h1);
    const r2 = h2 - Math.floor(h2);
    const r3 = h3 - Math.floor(h3);

    petalPos[i * 3] = (r1 - 0.5) * 58;
    petalPos[i * 3 + 1] = 2.0 + r2 * 18.0;
    petalPos[i * 3 + 2] = -22 + r3 * 48;

    petalSeed[i * 3] = r1 * Math.PI * 2;
    petalSeed[i * 3 + 1] = 0.55 + r2 * 0.65;
    petalSeed[i * 3 + 2] = r3 > 0.42 ? 0.0 : 1.0;
  }
  const petalGeo = ownGeo(new THREE.BufferGeometry());
  petalGeo.setAttribute("position", new THREE.BufferAttribute(petalPos, 3));
  petalGeo.setAttribute("aSeed", new THREE.BufferAttribute(petalSeed, 3));

  const petalMat = ownMat(new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    uniforms: {
      uTime: { value: 0 },
      uPixelRatio: { value: pixelRatio },
    },
    vertexShader: /* glsl */ `
      attribute vec3 aSeed;
      uniform float uTime;
      uniform float uPixelRatio;
      varying float vTint;
      varying float vAngle;
      varying float vAlpha;
      void main() {
        vec3 p = position;
        float t = uTime * aSeed.y;
        // Gentle autumn-morning downward drift with looping height
        float fallSpan = 19.0;
        p.y = 1.6 + mod(p.y - t * 0.72, fallSpan);
        p.x += sin(t * 0.75 + aSeed.x) * 2.1 + cos(t * 0.32 + aSeed.x * 2.0) * 1.1;
        p.z += cos(t * 0.62 + aSeed.x * 1.3) * 1.6;

        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * mv;
        gl_PointSize = clamp((76.0 * uPixelRatio) / max(-mv.z, 1.0), 3.2, 9.2);
        vTint = aSeed.z;
        vAngle = t * 1.8 + aSeed.x;
        float heightFade = smoothstep(1.6, 4.0, p.y) * (1.0 - smoothstep(17.5, 20.6, p.y));
        vAlpha = 0.84 * heightFade;
      }
    `,
    fragmentShader: /* glsl */ `
      varying float vTint;
      varying float vAngle;
      varying float vAlpha;
      void main() {
        vec2 uv = gl_PointCoord - vec2(0.5);
        float c = cos(vAngle);
        float s = sin(vAngle);
        vec2 r = vec2(uv.x * c - uv.y * s, uv.x * s + uv.y * c);
        // Sculpted elongated petal silhouette
        vec2 petalSpace = vec2(r.x * 1.45, r.y * 2.45);
        float d = length(petalSpace);
        float mask = smoothstep(0.52, 0.14, d);
        if (mask < 0.02) discard;
        vec3 goldPetal = vec3(0.97, 0.85, 0.56);
        vec3 ivoryBlossom = vec3(0.99, 0.92, 0.86);
        vec3 col = mix(goldPetal, ivoryBlossom, vTint);
        gl_FragColor = vec4(col, mask * vAlpha);
      }
    `,
  }));
  const petalsPoints = new THREE.Points(petalGeo, petalMat);
  petalsPoints.renderOrder = 5;
  group.add(petalsPoints);

  // =========================================================================
  // 5. Rising Zen Incense Smoke Wisps (袅袅禅烟) + Fountain Mist Sparkles
  // =========================================================================
  const wispCount = qualityTier === "high" ? 56 : qualityTier === "medium" ? 36 : 18;
  const wispOrigins = [
    new THREE.Vector3(0, sampleTerrainHeight(0, -19.5) + 2.35, -14.85), // Grand Buddha bronze cauldron
    new THREE.Vector3(-18.6, sampleTerrainHeight(-18.5, 6.5) + 2.0, 9.0), // Xiangfu Temple censer
    new THREE.Vector3(0, sampleTerrainHeight(0, 10.5) + 2.9, 10.5), // Nine Dragons spray mist
  ];
  const wispPos = new Float32Array(wispCount * 3);
  const wispMeta = new Float32Array(wispCount * 3); // x: phase, y: radius, z: kind (0=incense,1=waterMist)
  for (let i = 0; i < wispCount; i++) {
    const originIdx = i % 3;
    const orig = wispOrigins[originIdx];
    const spread = originIdx === 2 ? 2.6 : 0.45;
    const ang = i * 2.39996;
    wispPos[i * 3] = orig.x + Math.cos(ang) * spread * ((i % 5) / 5);
    wispPos[i * 3 + 1] = orig.y;
    wispPos[i * 3 + 2] = orig.z + Math.sin(ang) * spread * ((i % 5) / 5);
    wispMeta[i * 3] = (i / wispCount) * 6.28318;
    wispMeta[i * 3 + 1] = originIdx === 2 ? 1.8 : 4.2; // rise height
    wispMeta[i * 3 + 2] = originIdx === 2 ? 1.0 : 0.0;
  }
  const wispGeo = ownGeo(new THREE.BufferGeometry());
  wispGeo.setAttribute("position", new THREE.BufferAttribute(wispPos, 3));
  wispGeo.setAttribute("aMeta", new THREE.BufferAttribute(wispMeta, 3));

  const wispMat = ownMat(new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    uniforms: {
      uTime: { value: 0 },
      uPixelRatio: { value: pixelRatio },
    },
    vertexShader: /* glsl */ `
      attribute vec3 aMeta;
      uniform float uTime;
      uniform float uPixelRatio;
      varying float vAlpha;
      varying float vKind;
      void main() {
        float cycle = fract(uTime * 0.16 + aMeta.x * 0.159);
        vec3 p = position;
        p.y += cycle * aMeta.y;
        float sway = (0.35 + cycle * 0.85);
        p.x += sin(uTime * 0.65 + aMeta.x + cycle * 3.5) * sway * 0.55;
        p.z += cos(uTime * 0.52 + aMeta.x * 1.4) * sway * 0.35;

        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * mv;
        float baseSize = mix(115.0, 72.0, aMeta.z);
        gl_PointSize = clamp((baseSize * (0.65 + cycle * 0.8) * uPixelRatio) / max(-mv.z, 1.0), 4.0, 22.0);
        float env = smoothstep(0.0, 0.22, cycle) * (1.0 - smoothstep(0.55, 1.0, cycle));
        vAlpha = env * mix(0.32, 0.42, aMeta.z);
        vKind = aMeta.z;
      }
    `,
    fragmentShader: /* glsl */ `
      varying float vAlpha;
      varying float vKind;
      void main() {
        float d = length(gl_PointCoord - vec2(0.5));
        float soft = pow(max(0.0, 1.0 - d * 2.0), 2.1);
        vec3 incenseCol = vec3(0.96, 0.94, 0.88);
        vec3 waterMistCol = vec3(0.84, 0.97, 0.95);
        vec3 col = mix(incenseCol, waterMistCol, vKind);
        gl_FragColor = vec4(col, soft * vAlpha);
      }
    `,
  }));
  const wispPoints = new THREE.Points(wispGeo, wispMat);
  wispPoints.renderOrder = 4;
  group.add(wispPoints);

  // =========================================================================
  // 6. Luminous Morning Sunlight Dust Motes (晨曦金辉微尘)
  // =========================================================================
  let motes = null;
  if (qualityTier !== "low") {
    const moteCount = qualityTier === "high" ? 88 : 48;
    const positions = new Float32Array(moteCount * 3);
    const phases = new Float32Array(moteCount);
    for (let i = 0; i < moteCount; i++) {
      positions[i * 3] = Math.sin(i * 41.3) * 28;
      positions[i * 3 + 1] = 2.2 + ((i * 7.13) % 16);
      positions[i * 3 + 2] = -22 + ((i * 11.7) % 48);
      phases[i] = i * 0.73;
    }
    const moteGeo = ownGeo(new THREE.BufferGeometry());
    moteGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    moteGeo.setAttribute("aPhase", new THREE.BufferAttribute(phases, 1));

    const moteMat = ownMat(new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      uniforms: {
        uTime: { value: 0 },
        uPixelRatio: { value: pixelRatio },
      },
      vertexShader: /* glsl */ `
        attribute float aPhase;
        uniform float uTime;
        uniform float uPixelRatio;
        varying float vAlpha;
        void main() {
          vec3 p = position;
          p.x += sin(uTime * 0.25 + aPhase) * 1.1;
          p.y += cos(uTime * 0.22 + aPhase * 1.3) * 0.55;
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = clamp((32.0 * uPixelRatio) / max(-mv.z, 1.0), 1.8, 5.2);
          vAlpha = 0.28 + 0.24 * sin(uTime * 1.1 + aPhase);
        }
      `,
      fragmentShader: /* glsl */ `
        varying float vAlpha;
        void main() {
          float d = length(gl_PointCoord - vec2(0.5));
          float mask = smoothstep(0.5, 0.05, d);
          gl_FragColor = vec4(1.0, 0.93, 0.74, mask * vAlpha);
        }
      `,
    }));
    motes = new THREE.Points(moteGeo, moteMat);
    motes.renderOrder = 4;
    group.add(motes);
  }

  let routeTargetHighlight = 0;
  let routeCurrentHighlight = 0;

  return {
    group,
    setRouteHighlight(active) {
      routeTargetHighlight = active ? 1 : 0;
    },
    update(elapsed, delta, camera, reducedMotion = false) {
      const t = reducedMotion ? 0 : elapsed;
      routeCurrentHighlight += (routeTargetHighlight - routeCurrentHighlight) * Math.min(1, delta * 5);
      routeMat.uniforms.uTime.value = t;
      routeMat.uniforms.uHighlight.value = routeCurrentHighlight;
      petalMat.uniforms.uTime.value = t;
      wispMat.uniforms.uTime.value = t;

      for (const { mesh, spec } of mistPlanes) {
        mesh.position.x = spec.x + Math.sin(t * spec.speed + spec.phase) * spec.amp;
        mesh.position.y = spec.y + Math.cos(t * spec.speed * 0.7 + spec.phase) * 0.35;
        if (camera) {
          mesh.lookAt(camera.position.x, mesh.position.y, camera.position.z);
        }
      }

      for (const b of birds) {
        const angle = t * b.speed + b.phase;
        const nx = b.centerX + Math.cos(angle) * b.radiusX;
        const nz = b.centerZ + Math.sin(angle) * b.radiusZ;
        const ny = b.altitude + Math.sin(angle * 2.0 + b.phase) * 0.65;

        const nextA = angle + 0.04;
        const tx = b.centerX + Math.cos(nextA) * b.radiusX;
        const tz = b.centerZ + Math.sin(nextA) * b.radiusZ;

        b.root.position.set(nx, ny, nz);
        b.root.rotation.y = Math.atan2(tx - nx, tz - nz);

        const flap = reducedMotion ? 0.12 : Math.sin(t * b.flapSpeed + b.phase * 3) * 0.42;
        b.leftWing.rotation.z = flap;
        b.rightWing.rotation.z = -flap;
      }

      if (motes) {
        motes.material.uniforms.uTime.value = t;
      }
    },
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
