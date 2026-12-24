import * as THREE from "three";

/**
 * Custom GLSL Jade-Reflective Water for Perfume Sea (香水海) & Taihu Lake (太湖).
 * Features dual-octave animated ripples, Fresnel sky reflection, warm morning
 * solar shimmer, and soft shoreline turquoise-jade shallow tinting.
 */
export function buildWater(sunDirection, qualityTier = "high") {
  const segs = qualityTier === "low" ? 32 : 64;
  const geo = new THREE.PlaneGeometry(260, 260, segs, segs);
  geo.rotateX(-Math.PI / 2);

  const mat = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: true,
    uniforms: {
      uTime: { value: 0 },
      uSunDir: { value: sunDirection.clone() },
      uDeepColor: { value: new THREE.Color("#29535c") },
      uShallowColor: { value: new THREE.Color("#4f8781") },
      uSkyReflect: { value: new THREE.Color("#dce2d6") },
      uSunColor: { value: new THREE.Color("#ffe5b3") },
      uFogColor: { value: new THREE.Color("#e8dfd0") },
    },
    vertexShader: /* glsl */ `
      uniform float uTime;
      varying vec3 vWorldPos;
      varying vec2 vUv;
      void main() {
        vUv = uv;
        vec3 pos = position;
        float w1 = sin(pos.x * 0.35 + uTime * 0.9) * cos(pos.z * 0.32 - uTime * 0.7) * 0.045;
        float w2 = sin((pos.x - pos.z) * 0.62 + uTime * 1.25) * 0.022;
        pos.y += w1 + w2;
        vec4 wp = modelMatrix * vec4(pos, 1.0);
        vWorldPos = wp.xyz;
        gl_Position = projectionMatrix * viewMatrix * wp;
      }
    `,
    fragmentShader: /* glsl */ `
      uniform float uTime;
      uniform vec3 uSunDir;
      uniform vec3 uDeepColor;
      uniform vec3 uShallowColor;
      uniform vec3 uSkyReflect;
      uniform vec3 uSunColor;
      uniform vec3 uFogColor;
      varying vec3 vWorldPos;
      varying vec2 vUv;

      float wavePattern(vec2 p, float t) {
        float a = sin(p.x * 0.95 + t * 0.85) * cos(p.y * 0.82 - t * 0.65);
        float b = sin(p.x * 1.9 - p.y * 1.4 + t * 1.15) * 0.5;
        float c = cos(p.x * 3.1 + p.y * 2.7 - t * 1.45) * 0.25;
        return a + b + c;
      }

      void main() {
        vec2 p = vWorldPos.xz;
        float eps = 0.14;
        float hC = wavePattern(p * 0.48, uTime);
        float hX = wavePattern((p + vec2(eps, 0.0)) * 0.48, uTime);
        float hZ = wavePattern((p + vec2(0.0, eps)) * 0.48, uTime);
        vec3 normal = normalize(vec3((hC - hX) * 0.26, 1.0, (hC - hZ) * 0.26));

        vec3 viewDir = normalize(cameraPosition - vWorldPos);
        float fresnel = pow(1.0 - max(dot(viewDir, normal), 0.0), 3.2);
        fresnel = clamp(0.18 + fresnel * 0.76, 0.0, 0.94);

        // Shallow turquoise near Perfume Sea basin & Mandala island
        float mandalaDist = length((p - vec2(22.0, 16.5)) * vec2(0.95, 1.08));
        float mandalaRim = exp(-pow((mandalaDist - 5.9) / 1.45, 2.0));
        float channelShallow = exp(-pow((p.y - 20.5) / 5.8, 2.0)) * smoothstep(36.0, 12.0, abs(p.x));
        float shallowFactor = clamp(channelShallow * 0.65 + mandalaRim * 0.95 + smoothstep(42.0, 26.0, p.y) * 0.25, 0.0, 1.0);

        vec3 waterBody = mix(uDeepColor, uShallowColor, shallowFactor);
        vec3 col = mix(waterBody, uSkyReflect, fresnel * 0.68);

        // Soft shoreline foam halo around the Mandala island
        float foam = smoothstep(0.65, 0.96, mandalaRim) * (0.55 + 0.45 * sin(uTime * 1.6 + mandalaDist * 3.0));
        col = mix(col, vec3(0.93, 0.94, 0.90), foam * 0.34);

        // Warm morning solar specular shimmer
        vec3 halfVec = normalize(normalize(uSunDir) + viewDir);
        float specBroad = pow(max(dot(normal, halfVec), 0.0), 28.0) * 0.22;
        float specTight = pow(max(dot(normal, halfVec), 0.0), 150.0) * 0.72;
        col += uSunColor * (specBroad + specTight);

        // Smooth atmospheric perspective into morning Taihu mist
        float dist = length(vWorldPos.xz - vec2(0.0, 6.0));
        float fogFactor = smoothstep(52.0, 132.0, dist);
        col = mix(col, uFogColor, fogFactor * 0.92);

        gl_FragColor = vec4(col, 0.93);
      }
    `,
  });

  const mesh = new THREE.Mesh(geo, mat);
  mesh.position.y = 0.0;
  mesh.name = "perfume-sea-water";
  mesh.renderOrder = 1;

  return {
    mesh,
    update(elapsed) {
      mat.uniforms.uTime.value = elapsed;
    },
    dispose() {
      geo.dispose();
      mat.dispose();
    },
  };
}
