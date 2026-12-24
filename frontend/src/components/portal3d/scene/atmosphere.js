import * as THREE from "three";
import { sampleTerrainHeight } from "./terrain.js";

/**
 * Builds subtle, atmospheric living details:
 * 1) Drifting morning mountain valley mist ribbons (流岚薄雾)
 * 2) Graceful gliding Jiangnan white egrets / cranes (飞鸟掠过)
 * 3) Restrained luminous golden-jade tour route silk path (游览金脉)
 * 4) Sparse warm morning sunlight motes (晨光微尘)
 */
export function buildAtmosphere(textures, qualityTier = "high") {
  const group = new THREE.Group();
  group.name = "lingshan-atmosphere";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownGeo = (g) => { ownedGeometries.push(g); return g; };
  const ownMat = (m) => { ownedMaterials.push(m); return m; };

  // =========================================================================
  // 1. Drifting Mountain Valley Mist Ribbons (流岚云带)
  // =========================================================================
  const mistGroup = new THREE.Group();
  group.add(mistGroup);

  const mistGeo = ownGeo(new THREE.PlaneGeometry(1, 1));
  const mistSpecs = [
    { x: -16, y: 11.5, z: -26, w: 34, h: 11, opacity: 0.32, speed: 0.28, amp: 4.5, phase: 0.2 },
    { x: 18, y: 10.2, z: -24, w: 36, h: 10.5, opacity: 0.3, speed: 0.24, amp: 5.0, phase: 1.8 },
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
  // 2. Graceful Gliding White Egrets / Cranes (高空盘旋江南白鹭)
  // =========================================================================
  const birdCount = qualityTier === "low" ? 3 : 5;
  const birds = [];
  // Tapered curved bird wing silhouette (zero rectangular white paper look!)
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
  // 3. Flowing Golden-Jade Tour Route Silk Path (游览路线金脉)
  // =========================================================================
  const liftPoint = (x, z, extra = 0.28) => new THREE.Vector3(x, Math.max(0.45, sampleTerrainHeight(x, z)) + extra, z);

  const mainRouteCurve = new THREE.CatmullRomCurve3([
    liftPoint(0, 25.4, 0.3),
    liftPoint(0, 20.5, 1.38), // over center Fivefold Bridge arch
    liftPoint(0, 15.8, 0.34),
    liftPoint(3.4, 13.8, 0.34),
    liftPoint(4.8, 10.5, 0.36), // hugging Nine Dragons plaza gracefully
    liftPoint(3.2, 6.2, 0.36),
    liftPoint(0, 3.2, 0.36),
    liftPoint(0, -5.5, 0.42),
    liftPoint(0, -13.6, 0.45),
  ]);

  const eastBranchCurve = new THREE.CatmullRomCurve3([
    liftPoint(4.8, 10.5, 0.36),
    liftPoint(10.6, 6.0, 0.34),
    liftPoint(16.2, 3.0, 0.38), // toward Brahma Palace forecourt
    liftPoint(20.6, 9.5, 1.12), // across Mandala stone bridge
    liftPoint(21.6, 13.2, 0.35),
  ]);

  const westBranchCurve = new THREE.CatmullRomCurve3([
    liftPoint(-4.6, 10.5, 0.36),
    liftPoint(-11.2, 9.2, 0.36),
    liftPoint(-15.6, 7.6, 0.42), // up to Xiangfu Overlook terrace
  ]);

  const routeMat = ownMat(new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    uniforms: {
      uTime: { value: 0 },
      uHighlight: { value: 0.0 },
      uColorA: { value: new THREE.Color("#e8c36a") },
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
        float baseGlow = 0.22 + uHighlight * 0.42;
        vec3 col = mix(uColorB, uColorA, 0.55 + head * 0.45);
        float alpha = clamp(baseGlow + head * (0.48 + uHighlight * 0.36), 0.0, 0.92);
        gl_FragColor = vec4(col, alpha);
      }
    `,
  }));

  for (const curve of [mainRouteCurve, eastBranchCurve, westBranchCurve]) {
    const tube = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(curve, 48, 0.11, 6, false)), routeMat);
    tube.renderOrder = 3;
    group.add(tube);
  }

  // =========================================================================
  // 4. Restrained Sunlit Morning Dust Motes (晨曦微尘)
  // =========================================================================
  let motes = null;
  if (qualityTier !== "low") {
    const moteCount = qualityTier === "high" ? 56 : 30;
    const positions = new Float32Array(moteCount * 3);
    const phases = new Float32Array(moteCount);
    for (let i = 0; i < moteCount; i++) {
      positions[i * 3] = (Math.sin(i * 41.3) * 0.5) * 44;
      positions[i * 3 + 1] = 2.5 + ((i * 7.13) % 14);
      positions[i * 3 + 2] = -20 + ((i * 11.7) % 44);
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
        uPixelRatio: { value: Math.min(window.devicePixelRatio || 1, 2) },
      },
      vertexShader: /* glsl */ `
        attribute float aPhase;
        uniform float uTime;
        uniform float uPixelRatio;
        varying float vAlpha;
        void main() {
          vec3 p = position;
          p.x += sin(uTime * 0.25 + aPhase) * 0.9;
          p.y += cos(uTime * 0.2 + aPhase * 1.3) * 0.45;
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = clamp((18.0 * uPixelRatio) / max(-mv.z, 1.0), 1.5, 4.5);
          vAlpha = 0.22 + 0.18 * sin(uTime * 0.9 + aPhase);
        }
      `,
      fragmentShader: /* glsl */ `
        varying float vAlpha;
        void main() {
          float d = length(gl_PointCoord - vec2(0.5));
          float mask = smoothstep(0.5, 0.08, d);
          gl_FragColor = vec4(1.0, 0.92, 0.72, mask * vAlpha);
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

      // Softly billboard and drift valley mist ribbons
      for (const { mesh, spec } of mistPlanes) {
        mesh.position.x = spec.x + Math.sin(t * spec.speed + spec.phase) * spec.amp;
        mesh.position.y = spec.y + Math.cos(t * spec.speed * 0.7 + spec.phase) * 0.35;
        if (camera) {
          mesh.lookAt(camera.position.x, mesh.position.y, camera.position.z);
        }
      }

      // Update gliding white egrets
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
