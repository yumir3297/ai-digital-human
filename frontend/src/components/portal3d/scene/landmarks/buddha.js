import * as THREE from "three";
import { sampleTerrainHeight } from "../terrain.js";

/**
 * Builds Lingshan Grand Buddha (灵山大佛), its double bronze lotus throne,
 * trapezoidal granite podium with curved flanking pavilions, and the
 * 216-step Cloud-Ascending Grand Stairway (登云大道).
 */
export function buildBuddhaLandmark(textures) {
  const group = new THREE.Group();
  group.name = "landmark-guide";
  group.userData.landmarkId = "guide";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownGeo = (g) => { ownedGeometries.push(g); return g; };
  const ownMat = (m) => { ownedMaterials.push(m); return m; };

  const baseY = sampleTerrainHeight(0, -19.5);
  const podiumGroup = new THREE.Group();
  podiumGroup.position.set(0, baseY, -19.5);
  group.add(podiumGroup);

  const stoneMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.stoneColor,
    color: "#e2d9c8",
    roughness: 0.78,
    metalness: 0.04,
  }));
  const stoneTrimMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#efe8da",
    roughness: 0.68,
    metalness: 0.06,
  }));
  const bronzeMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.bronzeColor,
    color: "#b89563",
    roughness: 0.42,
    metalness: 0.54,
    emissive: new THREE.Color("#453118"),
    emissiveIntensity: 0.12,
  }));
  const darkBronzeMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.bronzeColor,
    color: "#806645",
    roughness: 0.5,
    metalness: 0.48,
    emissive: new THREE.Color("#312312"),
    emissiveIntensity: 0.08,
  }));
  const goldAccentMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#e2b55c",
    roughness: 0.28,
    metalness: 0.76,
    emissive: new THREE.Color("#7d5818"),
    emissiveIntensity: 0.16,
  }));
  const roofMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.roofTileColor,
    color: "#576e78",
    roughness: 0.52,
    metalness: 0.14,
  }));

  // 1. Multi-tiered trapezoidal granite podium
  const tier1 = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(5.6, 6.4, 1.5, 8)), stoneMat);
  tier1.rotation.y = Math.PI / 8;
  tier1.position.y = 0.65;
  tier1.castShadow = true;
  tier1.receiveShadow = true;
  podiumGroup.add(tier1);

  const tier2 = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(4.35, 4.95, 1.35, 8)), stoneMat);
  tier2.rotation.y = Math.PI / 8;
  tier2.position.y = 2.0;
  tier2.castShadow = true;
  tier2.receiveShadow = true;
  podiumGroup.add(tier2);

  // Carved marble balustrade cornice around podium tiers
  const rail1 = new THREE.Mesh(ownGeo(new THREE.TorusGeometry(5.55, 0.12, 8, 8)), stoneTrimMat);
  rail1.rotation.x = Math.PI / 2;
  rail1.rotation.z = Math.PI / 8;
  rail1.position.y = 1.48;
  podiumGroup.add(rail1);

  const rail2 = new THREE.Mesh(ownGeo(new THREE.TorusGeometry(4.32, 0.1, 8, 8)), stoneTrimMat);
  rail2.rotation.x = Math.PI / 2;
  rail2.rotation.z = Math.PI / 8;
  rail2.position.y = 2.74;
  podiumGroup.add(rail2);

  // Curved flanking gallery pavilions (matching the real aerial photo of Lingshan Buddha)
  for (const side of [-1, 1]) {
    const arcCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(side * 5.2, 0.55, 1.4),
      new THREE.Vector3(side * 7.2, 0.55, 0.2),
      new THREE.Vector3(side * 7.6, 0.55, -1.6),
    ]);
    const roofTube = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(arcCurve, 14, 0.42, 6, false)), roofMat);
    roofTube.scale.set(1, 0.48, 1);
    roofTube.position.y = 1.05;
    roofTube.castShadow = true;
    podiumGroup.add(roofTube);

    const baseWall = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(arcCurve, 14, 0.52, 6, false)), stoneMat);
    baseWall.scale.set(1, 0.9, 1);
    baseWall.position.y = 0.2;
    baseWall.receiveShadow = true;
    podiumGroup.add(baseWall);
  }

  // 2. Double-Tier Sculpted Bronze Lotus Throne (莲花座)
  const lotusBaseY = 2.68;
  const lotusCorePts = [
    new THREE.Vector2(0.0, 0.0),
    new THREE.Vector2(3.15, 0.0),
    new THREE.Vector2(2.85, 0.45),
    new THREE.Vector2(2.25, 0.95),
    new THREE.Vector2(2.75, 1.55),
    new THREE.Vector2(2.35, 1.98),
    new THREE.Vector2(1.85, 2.08),
    new THREE.Vector2(0.0, 2.08),
  ];
  const lotusCore = new THREE.Mesh(ownGeo(new THREE.LatheGeometry(lotusCorePts, 32)), darkBronzeMat);
  lotusCore.position.y = lotusBaseY;
  lotusCore.castShadow = true;
  lotusCore.receiveShadow = true;
  podiumGroup.add(lotusCore);

  // Sculpted petal geometry for double lotus rings
  const petalShape = new THREE.Shape();
  petalShape.moveTo(0, 0);
  petalShape.quadraticCurveTo(0.42, 0.35, 0.32, 0.92);
  petalShape.quadraticCurveTo(0.0, 1.24, 0.0, 1.24);
  petalShape.quadraticCurveTo(0.0, 1.24, -0.32, 0.92);
  petalShape.quadraticCurveTo(-0.42, 0.35, 0, 0);
  const petalGeo = ownGeo(new THREE.ExtrudeGeometry(petalShape, {
    depth: 0.12,
    bevelEnabled: true,
    bevelThickness: 0.05,
    bevelSize: 0.04,
    bevelSegments: 2,
  }));
  petalGeo.center();

  const lowerCount = 18;
  for (let i = 0; i < lowerCount; i++) {
    const a = (i / lowerCount) * Math.PI * 2;
    const petal = new THREE.Mesh(petalGeo, darkBronzeMat);
    petal.position.set(Math.sin(a) * 2.72, lotusBaseY + 0.58, Math.cos(a) * 2.72);
    petal.rotation.y = a;
    petal.rotation.x = 0.62;
    petal.scale.set(0.95, 0.92, 0.9);
    petal.castShadow = true;
    podiumGroup.add(petal);
  }

  const upperCount = 16;
  for (let i = 0; i < upperCount; i++) {
    const a = ((i + 0.5) / upperCount) * Math.PI * 2;
    const petal = new THREE.Mesh(petalGeo, bronzeMat);
    petal.position.set(Math.sin(a) * 2.52, lotusBaseY + 1.48, Math.cos(a) * 2.52);
    petal.rotation.y = a;
    petal.rotation.x = -0.34;
    petal.scale.set(0.88, 1.05, 0.85);
    petal.castShadow = true;
    podiumGroup.add(petal);
  }

  // 3. Sculpted Standing 88m Bronze Shakyamuni Buddha (灵山大佛主体)
  const statueGroup = new THREE.Group();
  statueGroup.position.y = lotusBaseY + 2.02;
  podiumGroup.add(statueGroup);

  // Flowing lower monastic robe with soft vertical drapery flutes
  const robePts = [
    new THREE.Vector2(1.78, 0.0),
    new THREE.Vector2(1.72, 0.75),
    new THREE.Vector2(1.56, 2.2),
    new THREE.Vector2(1.42, 4.1),
    new THREE.Vector2(1.36, 5.75),
    new THREE.Vector2(1.54, 7.15),
    new THREE.Vector2(1.78, 8.25),
    new THREE.Vector2(1.62, 8.85),
    new THREE.Vector2(0.88, 9.25),
    new THREE.Vector2(0.58, 9.55),
  ];
  const robeGeo = ownGeo(new THREE.LatheGeometry(robePts, 36));
  // Modulate subtle vertical robe folds and slightly elliptical human torso proportions
  const rPos = robeGeo.attributes.position;
  for (let i = 0; i < rPos.count; i++) {
    const vx = rPos.getX(i);
    const vy = rPos.getY(i);
    const vz = rPos.getZ(i);
    const angle = Math.atan2(vz, vx);
    const foldAmp = vy < 7.8 ? 0.055 : 0.02;
    const fold = Math.sin(angle * 10.0 + vy * 0.35) * foldAmp;
    // Gently flatten front-to-back (Z) relative to broad shoulders (X)
    const zScale = 0.72 + 0.1 * Math.max(0, 1 - vy / 9.5);
    const xScale = 1.0 + 0.14 * Math.exp(-Math.pow((vy - 8.1) / 1.4, 2));
    rPos.setX(i, (vx + Math.cos(angle) * fold) * xScale);
    rPos.setZ(i, (vz + Math.sin(angle) * fold) * zScale);
  }
  robeGeo.computeVertexNormals();
  const bodyMesh = new THREE.Mesh(robeGeo, bronzeMat);
  bodyMesh.castShadow = true;
  bodyMesh.receiveShadow = true;
  statueGroup.add(bodyMesh);

  // Draped kasaya collar & diagonal chest folds (袈裟衣纹)
  for (let i = 0; i < 4; i++) {
    const t = i * 0.42;
    const drapeCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-1.35 + i * 0.15, 8.65 - t * 0.55, 0.35),
      new THREE.Vector3(-0.35, 7.55 - t * 0.85, 1.18 + i * 0.04),
      new THREE.Vector3(0.95 - i * 0.08, 6.85 - t * 0.75, 0.82),
      new THREE.Vector3(1.38 - i * 0.1, 7.95 - t * 0.4, 0.15),
    ]);
    const drape = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(drapeCurve, 20, 0.16 - i * 0.015, 8, false)), bronzeMat);
    drape.castShadow = true;
    statueGroup.add(drape);
  }

  // Right Arm raised in Abhaya Mudra (施无畏印 — viewer's left, statue's right = -X when facing +Z)
  const rightArmCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-1.62, 8.35, 0.05),
    new THREE.Vector3(-2.12, 7.25, 0.32),
    new THREE.Vector3(-1.95, 6.55, 0.92),
    new THREE.Vector3(-1.42, 7.45, 1.38),
  ]);
  const rightArm = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(rightArmCurve, 18, 0.42, 12, false)), bronzeMat);
  rightArm.castShadow = true;
  statueGroup.add(rightArm);

  // Flowing right sleeve drape beneath forearm
  const rSleeve = new THREE.Mesh(ownGeo(new THREE.ConeGeometry(0.68, 2.2, 12)), bronzeMat);
  rSleeve.position.set(-1.92, 6.35, 0.52);
  rSleeve.rotation.z = 0.25;
  rSleeve.scale.set(0.75, 1, 0.55);
  rSleeve.castShadow = true;
  statueGroup.add(rSleeve);

  // Open upright Abhaya palm
  const rightPalm = new THREE.Mesh(ownGeo(new THREE.CapsuleGeometry(0.24, 0.48, 6, 12)), bronzeMat);
  rightPalm.position.set(-1.38, 7.92, 1.48);
  rightPalm.scale.set(1.05, 1.0, 0.42);
  rightPalm.castShadow = true;
  statueGroup.add(rightPalm);

  // Left Arm extended downward in Varada Mudra (与愿印 — statue's left = +X)
  const leftArmCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(1.62, 8.35, 0.05),
    new THREE.Vector3(2.08, 6.95, 0.25),
    new THREE.Vector3(1.98, 5.25, 0.55),
    new THREE.Vector3(1.75, 4.15, 0.88),
  ]);
  const leftArm = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(leftArmCurve, 18, 0.42, 12, false)), bronzeMat);
  leftArm.castShadow = true;
  statueGroup.add(leftArm);

  const lSleeve = new THREE.Mesh(ownGeo(new THREE.ConeGeometry(0.72, 2.5, 12)), bronzeMat);
  lSleeve.position.set(1.96, 5.15, 0.35);
  lSleeve.rotation.z = -0.14;
  lSleeve.scale.set(0.78, 1, 0.58);
  lSleeve.castShadow = true;
  statueGroup.add(lSleeve);

  const leftPalm = new THREE.Mesh(ownGeo(new THREE.CapsuleGeometry(0.24, 0.48, 6, 12)), bronzeMat);
  leftPalm.position.set(1.72, 3.72, 0.95);
  leftPalm.rotation.x = 0.18;
  leftPalm.scale.set(1.05, 1.0, 0.42);
  leftPalm.castShadow = true;
  statueGroup.add(leftPalm);

  // Serene Neck, Head, Elongated Earlobes & Ushnisha Crown
  const neck = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.52, 0.64, 0.72, 18)), bronzeMat);
  neck.position.y = 9.52;
  statueGroup.add(neck);

  const head = new THREE.Mesh(ownGeo(new THREE.SphereGeometry(0.96, 24, 20)), bronzeMat);
  head.position.set(0, 10.55, 0.08);
  head.scale.set(0.92, 1.12, 0.94);
  head.castShadow = true;
  statueGroup.add(head);

  // Sculpted hair cap & cranial ushnisha (肉髻)
  const hairCap = new THREE.Mesh(ownGeo(new THREE.SphereGeometry(0.98, 22, 16, 0, Math.PI * 2, 0, Math.PI * 0.58)), darkBronzeMat);
  hairCap.position.set(0, 10.66, 0.04);
  hairCap.scale.set(0.94, 1.06, 0.96);
  statueGroup.add(hairCap);

  const ushnisha = new THREE.Mesh(ownGeo(new THREE.SphereGeometry(0.46, 18, 14)), darkBronzeMat);
  ushnisha.position.set(0, 11.72, -0.02);
  ushnisha.scale.set(1.0, 0.84, 1.0);
  ushnisha.castShadow = true;
  statueGroup.add(ushnisha);

  // Elongated auspicious earlobes
  for (const side of [-1, 1]) {
    const ear = new THREE.Mesh(ownGeo(new THREE.CapsuleGeometry(0.11, 0.56, 4, 8)), bronzeMat);
    ear.position.set(side * 0.88, 10.32, 0.05);
    statueGroup.add(ear);
  }

  // Subtle gilded urna jewel on brow
  const urna = new THREE.Mesh(ownGeo(new THREE.SphereGeometry(0.065, 10, 8)), goldAccentMat);
  urna.position.set(0, 10.74, 0.98);
  statueGroup.add(urna);

  // Restrained delicate golden-bronze sun-halo ring behind head (highlights subtly on hover)
  const haloMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#e2ba68",
    roughness: 0.35,
    metalness: 0.72,
    emissive: new THREE.Color("#b4832c"),
    emissiveIntensity: 0.12,
    transparent: true,
    opacity: 0.52,
  }));
  const haloRing = new THREE.Mesh(ownGeo(new THREE.TorusGeometry(2.15, 0.055, 8, 48)), haloMat);
  haloRing.position.set(0, 10.55, -0.78);
  statueGroup.add(haloRing);

  const haloOuter = new THREE.Mesh(ownGeo(new THREE.TorusGeometry(2.58, 0.032, 6, 48)), haloMat);
  haloOuter.position.set(0, 10.55, -0.84);
  statueGroup.add(haloOuter);

  // Sculpted three-legged bronze incense cauldron (灵山宝鼎) on the front podium axis
  const dingGroup = new THREE.Group();
  dingGroup.position.set(0, 1.45, 4.65);
  podiumGroup.add(dingGroup);
  const dingBowl = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.58, 0.44, 0.65, 16)), darkBronzeMat);
  dingBowl.position.y = 0.52;
  dingBowl.castShadow = true;
  dingGroup.add(dingBowl);
  const dingRim = new THREE.Mesh(ownGeo(new THREE.TorusGeometry(0.58, 0.06, 8, 20)), goldAccentMat);
  dingRim.rotation.x = Math.PI / 2;
  dingRim.position.y = 0.84;
  dingGroup.add(dingRim);
  for (let leg = 0; leg < 3; leg++) {
    const la = (leg / 3) * Math.PI * 2;
    const legMesh = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.07, 0.09, 0.42, 6)), darkBronzeMat);
    legMesh.position.set(Math.sin(la) * 0.34, 0.18, Math.cos(la) * 0.34);
    dingGroup.add(legMesh);
  }

  // 4. Grand 216-Step Cloud-Ascending Stairway (登云大道)
  const stairGroup = new THREE.Group();
  stairGroup.name = "cloud-ascending-stairway";
  group.add(stairGroup);

  const stairStartZ = 2.6;
  const stairEndZ = -14.0;
  const stepFlights = 24;
  const stepGeo = ownGeo(new THREE.BoxGeometry(5.2, 0.34, 0.82));
  const runnerGeo = ownGeo(new THREE.BoxGeometry(1.15, 0.38, 0.84));
  const sideWallGeo = ownGeo(new THREE.BoxGeometry(0.42, 0.85, 0.88));

  for (let i = 0; i < stepFlights; i++) {
    const t = i / (stepFlights - 1);
    const z = THREE.MathUtils.lerp(stairStartZ, stairEndZ, t);
    const y = sampleTerrainHeight(0, z);

    const step = new THREE.Mesh(stepGeo, stoneMat);
    step.position.set(0, y + 0.04, z);
    step.receiveShadow = true;
    step.castShadow = true;
    stairGroup.add(step);

    // Central carved stone imperial runner (丹陛)
    const runner = new THREE.Mesh(runnerGeo, stoneTrimMat);
    runner.position.set(0, y + 0.08, z);
    runner.receiveShadow = true;
    stairGroup.add(runner);

    // Flanking stepped marble balustrades
    for (const side of [-1, 1]) {
      const wall = new THREE.Mesh(sideWallGeo, stoneTrimMat);
      wall.position.set(side * 2.72, y + 0.28, z);
      wall.castShadow = true;
      wall.receiveShadow = true;
      stairGroup.add(wall);
    }

    // Bronze-capped stone lanterns at every 6th flight
    if (i % 6 === 3) {
      for (const side of [-1, 1]) {
        const post = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.11, 0.14, 0.82, 8)), stoneTrimMat);
        post.position.set(side * 2.75, y + 1.05, z);
        stairGroup.add(post);
        const cap = new THREE.Mesh(ownGeo(new THREE.ConeGeometry(0.24, 0.24, 6)), goldAccentMat);
        cap.position.set(side * 2.75, y + 1.54, z);
        stairGroup.add(cap);
      }
    }
  }

  // Interactive invisible raycast proxy covering Buddha + podium cleanly
  const hitProxy = new THREE.Mesh(
    ownGeo(new THREE.CylinderGeometry(5.8, 6.8, 18.5, 12)),
    ownMat(new THREE.MeshBasicMaterial({ visible: false })),
  );
  hitProxy.position.set(0, baseY + 9.2, -19.5);
  hitProxy.userData.landmarkId = "guide";
  group.add(hitProxy);

  return {
    id: "guide",
    group,
    hitTarget: hitProxy,
    anchorPosition: new THREE.Vector3(0, baseY + 16.0, -19.5),
    focusTarget: new THREE.Vector3(0, baseY + 9.2, -19.2),
    setHighlight(strength) {
      haloMat.emissiveIntensity = 0.12 + strength * 0.55;
      haloMat.opacity = 0.48 + strength * 0.42;
      goldAccentMat.emissiveIntensity = 0.14 + strength * 0.45;
    },
    update(elapsed) {
      haloRing.rotation.z = elapsed * 0.08;
    },
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
