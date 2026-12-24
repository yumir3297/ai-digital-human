import * as THREE from "three";
import { sampleTerrainHeight } from "../terrain.js";

/**
 * Builds Nine Dragons Bathing the Buddha (九龙灌浴广场) at the heart of the
 * central axis: concentric granite plaza, turquoise reflection pool, ornate
 * bronze chalice & blooming golden lotus, gilded rotating Prince Siddhartha,
 * 9 sculpted dragon fountains, and animated GLSL arching water-jet ribbons.
 */
export function buildNineDragons(textures) {
  const group = new THREE.Group();
  group.name = "landmark-route";
  group.userData.landmarkId = "route";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownGeo = (g) => { ownedGeometries.push(g); return g; };
  const ownMat = (m) => { ownedMaterials.push(m); return m; };

  const baseX = 0;
  const baseZ = 10.5;
  const baseY = sampleTerrainHeight(baseX, baseZ);

  const plaza = new THREE.Group();
  plaza.position.set(baseX, baseY, baseZ);
  group.add(plaza);

  const stoneMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.stoneColor,
    color: "#e5dccb",
    roughness: 0.76,
    metalness: 0.04,
  }));
  const marbleRimMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#f2ece0",
    roughness: 0.62,
    metalness: 0.06,
  }));
  const darkBronzeMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.bronzeColor,
    color: "#574635",
    roughness: 0.46,
    metalness: 0.62,
  }));
  const goldMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#e6b856",
    roughness: 0.24,
    metalness: 0.86,
    emissive: new THREE.Color("#885f18"),
    emissiveIntensity: 0.18,
  }));
  const poolWaterMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#3d8784",
    roughness: 0.14,
    metalness: 0.22,
    transparent: true,
    opacity: 0.9,
  }));

  // 1. Concentric Stepped Marble Plaza & Fountain Pool
  const outerApron = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(6.8, 7.1, 0.24, 48)), stoneMat);
  outerApron.position.y = 0.08;
  outerApron.receiveShadow = true;
  plaza.add(outerApron);

  const poolRim = new THREE.Mesh(ownGeo(new THREE.TorusGeometry(4.4, 0.26, 10, 48)), marbleRimMat);
  poolRim.rotation.x = Math.PI / 2;
  poolRim.position.y = 0.34;
  poolRim.castShadow = true;
  poolRim.receiveShadow = true;
  plaza.add(poolRim);

  const poolWater = new THREE.Mesh(ownGeo(new THREE.CircleGeometry(4.32, 48)), poolWaterMat);
  poolWater.rotation.x = -Math.PI / 2;
  poolWater.position.y = 0.26;
  plaza.add(poolWater);

  // 2. Central Sculpted Bronze Chalice Pedestal & Blooming Golden Lotus
  const chalicePts = [
    new THREE.Vector2(0.0, 0.0),
    new THREE.Vector2(1.45, 0.0),
    new THREE.Vector2(1.22, 0.62),
    new THREE.Vector2(0.74, 1.38),
    new THREE.Vector2(0.92, 1.98),
    new THREE.Vector2(1.25, 2.38),
    new THREE.Vector2(0.85, 2.55),
    new THREE.Vector2(0.0, 2.55),
  ];
  const chalice = new THREE.Mesh(ownGeo(new THREE.LatheGeometry(chalicePts, 24)), darkBronzeMat);
  chalice.position.y = 0.22;
  chalice.castShadow = true;
  plaza.add(chalice);

  // 8 Unfolding Golden Lotus Petals
  const petalShape = new THREE.Shape();
  petalShape.moveTo(0, 0);
  petalShape.quadraticCurveTo(0.36, 0.4, 0.25, 0.95);
  petalShape.quadraticCurveTo(0, 1.25, 0, 1.25);
  petalShape.quadraticCurveTo(0, 1.25, -0.25, 0.95);
  petalShape.quadraticCurveTo(-0.36, 0.4, 0, 0);
  const petalGeo = ownGeo(new THREE.ExtrudeGeometry(petalShape, {
    depth: 0.08,
    bevelEnabled: true,
    bevelThickness: 0.03,
    bevelSize: 0.03,
    bevelSegments: 2,
  }));
  petalGeo.center();

  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2;
    const petal = new THREE.Mesh(petalGeo, goldMat);
    petal.position.set(Math.sin(a) * 0.92, 2.92, Math.cos(a) * 0.92);
    petal.rotation.y = a;
    petal.rotation.x = 0.46;
    petal.scale.setScalar(0.85);
    petal.castShadow = true;
    plaza.add(petal);
  }

  // Gilded Infant Prince Siddhartha (太子佛) gently rotating at center
  const princeGroup = new THREE.Group();
  princeGroup.position.y = 2.75;
  plaza.add(princeGroup);

  const pBody = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.24, 0.32, 0.95, 14)), goldMat);
  pBody.position.y = 0.5;
  pBody.castShadow = true;
  princeGroup.add(pBody);

  const pHead = new THREE.Mesh(ownGeo(new THREE.SphereGeometry(0.25, 14, 12)), goldMat);
  pHead.position.y = 1.18;
  pHead.castShadow = true;
  princeGroup.add(pHead);

  // One hand pointing skyward, one pointing earthward
  const upArm = new THREE.Mesh(ownGeo(new THREE.CapsuleGeometry(0.06, 0.48, 4, 8)), goldMat);
  upArm.position.set(-0.26, 1.05, 0.04);
  upArm.rotation.z = 0.16;
  princeGroup.add(upArm);

  const downArm = new THREE.Mesh(ownGeo(new THREE.CapsuleGeometry(0.06, 0.36, 4, 8)), goldMat);
  downArm.position.set(0.28, 0.62, 0.06);
  downArm.rotation.z = -0.22;
  princeGroup.add(downArm);

  // 3. Nine Sculpted Bronze Dragon Pillars & Animated Arching Water Jets (九龙吐水)
  const jetMat = ownMat(new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.NormalBlending,
    side: THREE.DoubleSide,
    uniforms: {
      uTime: { value: 0 },
      uIntensity: { value: 1.0 },
      uColor: { value: new THREE.Color("#dff3f0") },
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
      uniform float uIntensity;
      uniform vec3 uColor;
      varying vec2 vUv;
      void main() {
        float flow = fract(vUv.x * 3.8 - uTime * 1.35);
        float pulse = smoothstep(0.0, 0.32, flow) * (1.0 - smoothstep(0.55, 1.0, flow));
        float edge = sin(vUv.y * 3.14159265);
        float ends = smoothstep(0.0, 0.14, vUv.x) * (1.0 - smoothstep(0.84, 1.0, vUv.x));
        float alpha = clamp((0.24 + pulse * 0.36) * edge * ends * uIntensity, 0.0, 0.72);
        vec3 col = mix(vec3(0.68, 0.89, 0.88), uColor, 0.45 + pulse * 0.55);
        gl_FragColor = vec4(col, alpha);
      }
    `,
  }));

  const dragonPedestalGeo = ownGeo(new THREE.CylinderGeometry(0.28, 0.38, 0.82, 8));
  const dragonHeadGeo = ownGeo(new THREE.SphereGeometry(0.22, 10, 8));

  for (let i = 0; i < 9; i++) {
    const a = (i / 9) * Math.PI * 2;
    const rx = Math.sin(a) * 3.65;
    const rz = Math.cos(a) * 3.65;

    const ped = new THREE.Mesh(dragonPedestalGeo, darkBronzeMat);
    ped.position.set(rx, 0.56, rz);
    ped.castShadow = true;
    plaza.add(ped);

    // Arched bronze dragon neck facing inward
    const neckCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(rx, 0.92, rz),
      new THREE.Vector3(Math.sin(a) * 3.45, 1.36, Math.cos(a) * 3.45),
      new THREE.Vector3(Math.sin(a) * 3.12, 1.48, Math.cos(a) * 3.12),
    ]);
    const dNeck = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(neckCurve, 8, 0.14, 6, false)), darkBronzeMat);
    plaza.add(dNeck);

    const dHead = new THREE.Mesh(dragonHeadGeo, darkBronzeMat);
    dHead.position.set(Math.sin(a) * 3.08, 1.5, Math.cos(a) * 3.08);
    plaza.add(dHead);

    // Parabolic arching water fountain jet curving gracefully over the lotus
    const jetCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(Math.sin(a) * 2.98, 1.52, Math.cos(a) * 2.98),
      new THREE.Vector3(Math.sin(a) * 1.95, 3.85, Math.cos(a) * 1.95),
      new THREE.Vector3(Math.sin(a) * 0.72, 4.35, Math.cos(a) * 0.72),
      new THREE.Vector3(Math.sin(a) * 0.25, 3.45, Math.cos(a) * 0.25),
    ]);
    const jetMesh = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(jetCurve, 18, 0.085, 6, false)), jetMat);
    jetMesh.renderOrder = 3;
    plaza.add(jetMesh);
  }

  const hitProxy = new THREE.Mesh(
    ownGeo(new THREE.CylinderGeometry(6.2, 6.5, 6.0, 14)),
    ownMat(new THREE.MeshBasicMaterial({ visible: false })),
  );
  hitProxy.position.set(0, 2.8, 0);
  hitProxy.userData.landmarkId = "route";
  plaza.add(hitProxy);

  return {
    id: "route",
    group,
    hitTarget: hitProxy,
    anchorPosition: new THREE.Vector3(baseX, baseY + 6.4, baseZ),
    focusTarget: new THREE.Vector3(baseX, baseY + 2.4, baseZ),
    setHighlight(strength) {
      goldMat.emissiveIntensity = 0.18 + strength * 0.56;
      jetMat.uniforms.uIntensity.value = 1.0 + strength * 0.45;
    },
    update(elapsed) {
      princeGroup.rotation.y = elapsed * 0.35;
      jetMat.uniforms.uTime.value = elapsed;
    },
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
