import * as THREE from "three";

/**
 * Custom GLSL Golden Jiangnan Morning Sky Dome + restrained sunbeam shafts.
 * Creates seamless atmospheric continuity with the terrain mist and Taihu horizon.
 */
export function buildSky(qualityTier = "high") {
  const group = new THREE.Group();
  group.name = "lingshan-sky";

  const ownedGeometries = [];
  const ownedMaterials = [];

  const sunDirection = new THREE.Vector3(0.68, 0.34, 0.64).normalize();

  const skyGeo = new THREE.SphereGeometry(210, 40, 28);
  const skyMat = new THREE.ShaderMaterial({
    side: THREE.BackSide,
    depthWrite: false,
    uniforms: {
      uSunDir: { value: sunDirection.clone() },
      uZenithColor: { value: new THREE.Color("#638fa3") },
      uMidSkyColor: { value: new THREE.Color("#bccdc6") },
      uHorizonColor: { value: new THREE.Color("#f5e7cc") },
      uWarmHorizon: { value: new THREE.Color("#fce1af") },
      uTime: { value: 0 },
    },
    vertexShader: /* glsl */ `
      varying vec3 vWorldDir;
      void main() {
        vec4 wp = modelMatrix * vec4(position, 1.0);
        vWorldDir = normalize(wp.xyz);
        gl_Position = projectionMatrix * viewMatrix * wp;
      }
    `,
    fragmentShader: /* glsl */ `
      uniform vec3 uSunDir;
      uniform vec3 uZenithColor;
      uniform vec3 uMidSkyColor;
      uniform vec3 uHorizonColor;
      uniform vec3 uWarmHorizon;
      uniform float uTime;
      varying vec3 vWorldDir;

      float hash(vec2 p) {
        return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
      }
      float noise(vec2 p) {
        vec2 i = floor(p);
        vec2 f = fract(p);
        f = f * f * (3.0 - 2.0 * f);
        return mix(
          mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x),
          mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x),
          f.y
        );
      }
      float fbm(vec2 p) {
        float v = 0.0;
        float a = 0.5;
        for (int i = 0; i < 4; i++) {
          v += a * noise(p);
          p *= 2.02;
          a *= 0.5;
        }
        return v;
      }

      void main() {
        vec3 dir = normalize(vWorldDir);
        float elev = clamp(dir.y, -0.1, 1.0);
        float h1 = smoothstep(-0.04, 0.24, elev);
        float h2 = smoothstep(0.18, 0.78, elev);

        vec3 sky = mix(uHorizonColor, uMidSkyColor, h1);
        sky = mix(sky, uZenithColor, h2);

        // Soft solar scattering
        float sunDot = max(dot(dir, normalize(uSunDir)), 0.0);
        float mie = pow(sunDot, 4.5) * 0.42;
        float core = smoothstep(0.9965, 0.9994, sunDot) * 0.55;
        sky = mix(sky, uWarmHorizon, clamp(mie + pow(sunDot, 2.0) * 0.16 * (1.0 - h2), 0.0, 1.0));
        sky += vec3(1.0, 0.94, 0.80) * core;

        // Subtle high silk-wash morning clouds (Song painting atmosphere)
        if (dir.y > 0.04) {
          vec2 cloudUv = dir.xz / (dir.y + 0.26) * 0.85 + vec2(uTime * 0.0045, -uTime * 0.002);
          float c = fbm(cloudUv * 2.1);
          float cloudMask = smoothstep(0.54, 0.78, c) * smoothstep(0.04, 0.22, dir.y) * (1.0 - smoothstep(0.55, 0.92, dir.y));
          vec3 cloudCol = mix(vec3(0.96, 0.94, 0.89), vec3(1.0, 0.92, 0.78), pow(sunDot, 2.0));
          sky = mix(sky, cloudCol, cloudMask * 0.28);
        }

        gl_FragColor = vec4(sky, 1.0);
      }
    `,
  });
  const skyDome = new THREE.Mesh(skyGeo, skyMat);
  skyDome.renderOrder = -10;
  group.add(skyDome);
  ownedGeometries.push(skyGeo);
  ownedMaterials.push(skyMat);

  // Subtle volumetric morning sun shafts slanting quietly behind Little Lingshan
  const shafts = [];
  if (qualityTier !== "low") {
    const shaftGeo = new THREE.PlaneGeometry(18, 42);
    const shaftMat = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      uniforms: {
        uColor: { value: new THREE.Color("#f9e4bc") },
        uTime: { value: 0 },
      },
      vertexShader: /* glsl */ `
        varying vec2 vUv;
        void main() {
          vUv = uv;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: /* glsl */ `
        uniform vec3 uColor;
        uniform float uTime;
        varying vec2 vUv;
        void main() {
          float horiz = sin(vUv.x * 3.14159265);
          horiz = pow(max(0.0, horiz), 2.4);
          float vert = smoothstep(0.0, 0.35, vUv.y) * (1.0 - smoothstep(0.55, 1.0, vUv.y));
          float shimmer = 0.86 + 0.14 * sin(uTime * 0.45 + vUv.x * 4.0);
          float alpha = horiz * vert * 0.048 * shimmer;
          gl_FragColor = vec4(uColor, alpha);
        }
      `,
    });

    const shaftSpecs = [
      { pos: [-8, 22, -26], rotZ: -0.34, rotY: 0.18, scale: 1.05 },
      { pos: [6, 23, -24], rotZ: -0.31, rotY: -0.1, scale: 1.2 },
      { pos: [20, 19, -15], rotZ: -0.28, rotY: -0.25, scale: 0.9 },
    ];
    for (const spec of shaftSpecs) {
      const m = new THREE.Mesh(shaftGeo, shaftMat);
      m.position.set(...spec.pos);
      m.rotation.set(0, spec.rotY, spec.rotZ);
      m.scale.setScalar(spec.scale);
      m.renderOrder = 3;
      group.add(m);
      shafts.push(m);
    }
    ownedGeometries.push(shaftGeo);
    ownedMaterials.push(shaftMat);
  }

  return {
    group,
    sunDirection,
    update(elapsed) {
      skyMat.uniforms.uTime.value = elapsed;
      if (ownedMaterials[1]) {
        ownedMaterials[1].uniforms.uTime.value = elapsed;
      }
    },
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
