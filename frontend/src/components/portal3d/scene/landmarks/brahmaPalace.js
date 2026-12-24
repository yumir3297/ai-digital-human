import * as THREE from "three";
import { sampleTerrainHeight } from "../terrain.js";

/**
 * Builds Lingshan Brahma Palace (灵山梵宫) on the elevated Eastern Terrace:
 * symmetrical warm sandstone neoclassical-Buddhist colonnade crowned by the
 * unmistakable FIVE ribbed golden lotus-stupa spires (五座金顶华塔).
 */
export function buildBrahmaPalace(textures) {
  const group = new THREE.Group();
  group.name = "landmark-explore";
  group.userData.landmarkId = "explore";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownGeo = (g) => { ownedGeometries.push(g); return g; };
  const ownMat = (m) => { ownedMaterials.push(m); return m; };

  const baseX = 20.0;
  const baseZ = -2.5;
  const baseY = sampleTerrainHeight(baseX, baseZ);

  const palace = new THREE.Group();
  palace.position.set(baseX, baseY, baseZ);
  palace.rotation.y = -0.26;
  group.add(palace);

  const sandstoneMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.sandstoneColor,
    color: "#e6d5b8",
    roughness: 0.72,
    metalness: 0.05,
  }));
  const trimStoneMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#f2e7d2",
    roughness: 0.65,
    metalness: 0.06,
  }));
  const goldDomeMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#dfae4a",
    roughness: 0.28,
    metalness: 0.84,
    emissive: new THREE.Color("#734f12"),
    emissiveIntensity: 0.14,
  }));
  const portalGlowMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#f7d694",
    roughness: 0.4,
    metalness: 0.1,
    emissive: new THREE.Color("#d99a3c"),
    emissiveIntensity: 0.36,
  }));
  const darkRecessMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#4d4236",
    roughness: 0.85,
  }));

  // 1. Broad Ceremonial Forecourt Plinth & Entry Steps
  const plinth = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(14.8, 1.0, 9.2)), sandstoneMat);
  plinth.position.set(0, 0.42, 0);
  plinth.castShadow = true;
  plinth.receiveShadow = true;
  palace.add(plinth);

  for (let s = 0; s < 4; s++) {
    const step = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(6.8 + s * 0.5, 0.22, 0.55)), trimStoneMat);
    step.position.set(0, 0.78 - s * 0.2, 4.7 + s * 0.48);
    step.receiveShadow = true;
    palace.add(step);
  }

  // 2. Stepped Monumental Main Facade
  const mainHall = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(12.2, 2.8, 6.8)), sandstoneMat);
  mainHall.position.set(0, 2.3, -0.4);
  mainHall.castShadow = true;
  mainHall.receiveShadow = true;
  palace.add(mainHall);

  const upperTier = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(9.2, 1.55, 5.2)), sandstoneMat);
  upperTier.position.set(0, 4.45, -0.55);
  upperTier.castShadow = true;
  upperTier.receiveShadow = true;
  palace.add(upperTier);

  // Horizontal carved cornices
  const cornice1 = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(12.6, 0.22, 7.15)), trimStoneMat);
  cornice1.position.set(0, 3.74, -0.4);
  palace.add(cornice1);

  const cornice2 = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(9.55, 0.2, 5.5)), trimStoneMat);
  cornice2.position.set(0, 5.26, -0.55);
  palace.add(cornice2);

  // Outer wing pavilions (matching the twin end-blocks of Brahma Palace)
  for (const side of [-1, 1]) {
    const wing = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(2.6, 2.55, 5.4)), sandstoneMat);
    wing.position.set(side * 6.8, 2.15, 0.2);
    wing.castShadow = true;
    wing.receiveShadow = true;
    palace.add(wing);

    const wingCap = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(2.85, 0.2, 5.65)), trimStoneMat);
    wingCap.position.set(side * 6.8, 3.48, 0.2);
    palace.add(wingCap);
  }

  // Front grand arched portals (3 ceremonial golden-lit bays + colonnade pillars)
  const portalXs = [-3.3, 0, 3.3];
  for (const px of portalXs) {
    const frame = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(1.45, 2.1, 0.28)), trimStoneMat);
    frame.position.set(px, 2.0, 3.04);
    palace.add(frame);

    const door = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(1.02, 1.78, 0.18)), portalGlowMat);
    door.position.set(px, 1.88, 3.12);
    palace.add(door);
  }

  // Rhythmic facade pilasters & upper gallery windows
  const pillarGeo = ownGeo(new THREE.CylinderGeometry(0.14, 0.17, 2.5, 10));
  for (let i = -5; i <= 5; i++) {
    const p = new THREE.Mesh(pillarGeo, trimStoneMat);
    p.position.set(i * 1.12, 2.25, 3.08);
    p.castShadow = true;
    palace.add(p);
  }
  const winGeo = ownGeo(new THREE.BoxGeometry(0.45, 0.72, 0.12));
  for (let i = -4; i <= 4; i++) {
    const w = new THREE.Mesh(winGeo, darkRecessMat);
    w.position.set(i * 0.92, 4.42, 2.08);
    palace.add(w);
  }

  // 3. The Signature FIVE Golden Stupa Spires (五座金顶华塔)
  const domePts = [
    new THREE.Vector2(0.0, 0.0),
    new THREE.Vector2(0.86, 0.0),
    new THREE.Vector2(0.95, 0.45),
    new THREE.Vector2(0.88, 1.05),
    new THREE.Vector2(0.68, 1.68),
    new THREE.Vector2(0.36, 2.25),
    new THREE.Vector2(0.14, 2.65),
    new THREE.Vector2(0.0, 2.95),
  ];
  const domeGeo = ownGeo(new THREE.LatheGeometry(domePts, 16));
  // Subtle longitudinal stupa ribs
  const dPos = domeGeo.attributes.position;
  for (let i = 0; i < dPos.count; i++) {
    const x = dPos.getX(i);
    const y = dPos.getY(i);
    const z = dPos.getZ(i);
    const a = Math.atan2(z, x);
    const rib = 1 + Math.sin(a * 8) * 0.045 * (1 - y / 3.1);
    dPos.setX(i, x * rib);
    dPos.setZ(i, z * rib);
  }
  domeGeo.computeVertexNormals();

  const buildSpireTower = (x, y, z, scale) => {
    const tower = new THREE.Group();
    tower.position.set(x, y, z);

    const drum = new THREE.Mesh(
      ownGeo(new THREE.CylinderGeometry(0.92 * scale, 1.04 * scale, 1.35 * scale, 8)),
      trimStoneMat,
    );
    drum.position.y = 0.67 * scale;
    drum.castShadow = true;
    tower.add(drum);

    const collar = new THREE.Mesh(
      ownGeo(new THREE.CylinderGeometry(1.06 * scale, 1.06 * scale, 0.16 * scale, 8)),
      goldDomeMat,
    );
    collar.position.y = 1.38 * scale;
    tower.add(collar);

    const dome = new THREE.Mesh(domeGeo, goldDomeMat);
    dome.position.y = 1.44 * scale;
    dome.scale.setScalar(scale);
    dome.castShadow = true;
    tower.add(dome);

    // Ornate multi-ring golden Chhatra (宝刹相轮) spire crowning each golden stupa dome
    const spireRod = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.045 * scale, 0.09 * scale, 0.82 * scale, 8)), goldDomeMat);
    spireRod.position.y = 4.45 * scale;
    tower.add(spireRod);

    for (let r = 0; r < 3; r++) {
      const ring = new THREE.Mesh(
        ownGeo(new THREE.TorusGeometry((0.18 - r * 0.04) * scale, 0.03 * scale, 6, 12)),
        goldDomeMat,
      );
      ring.rotation.x = Math.PI / 2;
      ring.position.y = (4.24 + r * 0.16) * scale;
      tower.add(ring);
    }

    palace.add(tower);
  };

  // Sculpted emerald parterre hedges flanking the ceremonial entrance stairway
  const hedgeMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#33664c",
    roughness: 0.86,
  }));
  for (const side of [-1, 1]) {
    const hedge = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(3.2, 0.48, 1.6)), hedgeMat);
    hedge.position.set(side * 5.2, 0.24, 5.4);
    hedge.receiveShadow = true;
    hedge.castShadow = true;
    palace.add(hedge);
  }

  // Tallest central spire + 2 mid flanking spires + 2 outer corner spires
  buildSpireTower(0, 5.28, -0.55, 1.28);
  buildSpireTower(-3.85, 5.22, -0.35, 0.94);
  buildSpireTower(3.85, 5.22, -0.35, 0.94);
  buildSpireTower(-6.8, 3.52, 0.2, 0.78);
  buildSpireTower(6.8, 3.52, 0.2, 0.78);

  const hitProxy = new THREE.Mesh(
    ownGeo(new THREE.BoxGeometry(16.5, 10.5, 10.5)),
    ownMat(new THREE.MeshBasicMaterial({ visible: false })),
  );
  hitProxy.position.set(0, 4.8, 0);
  hitProxy.userData.landmarkId = "explore";
  palace.add(hitProxy);

  return {
    id: "explore",
    group,
    hitTarget: hitProxy,
    anchorPosition: new THREE.Vector3(baseX, baseY + 11.4, baseZ),
    focusTarget: new THREE.Vector3(baseX, baseY + 4.4, baseZ),
    setHighlight(strength) {
      goldDomeMat.emissiveIntensity = 0.14 + strength * 0.52;
      portalGlowMat.emissiveIntensity = 0.36 + strength * 0.5;
    },
    update() {},
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
