import * as THREE from "three";
import { createFeiyanRoof, createPalaceLantern } from "./archHelpers.js";

/**
 * Builds Five Mudras Mandala (五印坛城) perched on its Perfume Sea island:
 * Tibetan Potala-inspired receding white-and-crimson tiers, golden upturned
 * palace crown, corner golden spires, lakeside wooden covered promenade,
 * and arched white-marble causeway bridge.
 */
export function buildMandalaLandmark(textures) {
  const group = new THREE.Group();
  group.name = "landmark-quiz";
  group.userData.landmarkId = "quiz";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownGeo = (g) => { ownedGeometries.push(g); return g; };
  const ownMat = (m) => { ownedMaterials.push(m); return m; };

  const baseX = 22.0;
  const baseZ = 16.5;
  const baseY = 0.68;

  const mandala = new THREE.Group();
  mandala.position.set(baseX, baseY, baseZ);
  mandala.rotation.y = -0.34;
  group.add(mandala);

  const tibetanWallMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.tibetanWallColor,
    color: "#f7f1e6",
    roughness: 0.72,
    metalness: 0.02,
  }));
  const crimsonMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#a83831",
    roughness: 0.6,
    metalness: 0.08,
    emissive: new THREE.Color("#3b100e"),
    emissiveIntensity: 0.12,
  }));
  const goldRoofMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#f2c65e",
    roughness: 0.24,
    metalness: 0.68,
    emissive: new THREE.Color("#9e701d"),
    emissiveIntensity: 0.28,
  }));
  const timberMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#6e4734",
    roughness: 0.7,
    metalness: 0.06,
  }));
  const slateRoofMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.roofTileColor,
    color: "#566d77",
    roughness: 0.54,
  }));
  const stoneMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.stoneColor,
    color: "#e6dfd2",
    roughness: 0.76,
  }));

  // 1. Lakeside covered timber gallery hovering around the island perimeter
  const galleryRadius = 4.95;
  const postCount = 24;
  const postGeo = ownGeo(new THREE.CylinderGeometry(0.06, 0.07, 1.15, 6));
  for (let i = 0; i < postCount; i++) {
    const a = (i / postCount) * Math.PI * 2;
    const post = new THREE.Mesh(postGeo, timberMat);
    post.position.set(Math.sin(a) * galleryRadius, 0.56, Math.cos(a) * galleryRadius * 0.9);
    mandala.add(post);
  }
  const galleryRoof = new THREE.Mesh(
    ownGeo(new THREE.TorusGeometry(galleryRadius, 0.36, 5, 32)),
    slateRoofMat,
  );
  galleryRoof.rotation.x = Math.PI / 2;
  galleryRoof.scale.set(1, 0.9, 0.36);
  galleryRoof.position.y = 1.2;
  galleryRoof.castShadow = true;
  mandala.add(galleryRoof);

  // 2. Tiered Battered Tibetan Sanctuary (White Base Tiers + Crimson Upper Palace)
  const tier1 = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(4.15, 4.48, 1.55, 8)), tibetanWallMat);
  tier1.rotation.y = Math.PI / 8;
  tier1.position.y = 0.78;
  tier1.castShadow = true;
  tier1.receiveShadow = true;
  mandala.add(tier1);

  const tier2 = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(3.35, 3.62, 1.45, 8)), tibetanWallMat);
  tier2.rotation.y = Math.PI / 8;
  tier2.position.y = 2.24;
  tier2.castShadow = true;
  tier2.receiveShadow = true;
  mandala.add(tier2);

  // Crimson Potala-inspired upper palace block (红宫)
  const redPalace = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(4.2, 1.55, 3.85)), crimsonMat);
  redPalace.position.y = 3.72;
  redPalace.castShadow = true;
  redPalace.receiveShadow = true;
  mandala.add(redPalace);

  // Golden frieze cornice crowning the red palace
  const frieze = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(4.42, 0.22, 4.06)), goldRoofMat);
  frieze.position.y = 4.52;
  mandala.add(frieze);

  // Four corner miniature golden Tibetan turrets
  const turretGeo = ownGeo(new THREE.CylinderGeometry(0.18, 0.24, 0.65, 8));
  const turretRoofGeo = ownGeo(new THREE.ConeGeometry(0.42, 0.42, 4));
  for (const sx of [-1, 1]) {
    for (const sz of [-1, 1]) {
      const tBase = new THREE.Mesh(turretGeo, crimsonMat);
      tBase.position.set(sx * 2.05, 4.78, sz * 1.88);
      mandala.add(tBase);

      const tRoof = new THREE.Mesh(turretRoofGeo, goldRoofMat);
      tRoof.rotation.y = Math.PI / 4;
      tRoof.position.set(sx * 2.05, 5.25, sz * 1.88);
      tRoof.castShadow = true;
      mandala.add(tRoof);
    }
  }

  // 3. Sweeping Upturned Golden Double-Eave Crown Roof (鎏金飞檐宝顶)
  const lowerRoof = createFeiyanRoof({
    width: 5.35,
    depth: 4.85,
    height: 1.1,
    ridgeWidthRatio: 0.56,
    eaveFlare: 0.32,
    roofMat: goldRoofMat,
    ridgeMat: goldRoofMat,
    ownGeo,
  });
  lowerRoof.position.y = 4.58;
  mandala.add(lowerRoof);

  const upperLantern = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(2.35, 0.76, 2.1)), crimsonMat);
  upperLantern.position.y = 5.62;
  mandala.add(upperLantern);

  const crownRoof = createFeiyanRoof({
    width: 3.45,
    depth: 3.05,
    height: 1.12,
    ridgeWidthRatio: 0.52,
    eaveFlare: 0.34,
    roofMat: goldRoofMat,
    ridgeMat: goldRoofMat,
    ownGeo,
  });
  crownRoof.position.y = 5.95;
  mandala.add(crownRoof);

  // Golden Dharma Wheel & Tibetan Chuang Banner Finials (法轮与金幢)
  const finial = new THREE.Mesh(ownGeo(new THREE.ConeGeometry(0.22, 0.92, 10)), goldRoofMat);
  finial.position.y = 7.42;
  mandala.add(finial);

  const dharmaWheel = new THREE.Mesh(ownGeo(new THREE.TorusGeometry(0.3, 0.055, 8, 20)), goldRoofMat);
  dharmaWheel.position.set(0, 6.18, 1.18);
  mandala.add(dharmaWheel);

  // Warm glowing lanterns spaced along the lakeside covered walkway
  const galleryLanternMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#ffdda0",
    emissive: new THREE.Color("#eb8a30"),
    emissiveIntensity: 0.85,
    roughness: 0.35,
  }));
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2;
    const gl = createPalaceLantern({ lanternGlowMat: galleryLanternMat, capMat: goldRoofMat, ownGeo, scale: 0.62 });
    gl.position.set(Math.sin(a) * (galleryRadius - 0.15), 0.92, Math.cos(a) * (galleryRadius - 0.15) * 0.9);
    mandala.add(gl);
  }

  // 4. Arched White-Stone Causeway Bridge connecting Mandala Island to the North Shore
  const bridgeGroup = new THREE.Group();
  bridgeGroup.position.set(20.6, 0.08, 9.6);
  bridgeGroup.rotation.y = 0.12;
  group.add(bridgeGroup);

  const deckCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0, 0.35, -3.2),
    new THREE.Vector3(0, 1.08, 0),
    new THREE.Vector3(0, 0.52, 3.2),
  ]);
  const bridgeDeck = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(deckCurve, 16, 0.65, 6, false)), stoneMat);
  bridgeDeck.scale.set(1.45, 0.32, 1);
  bridgeDeck.castShadow = true;
  bridgeDeck.receiveShadow = true;
  bridgeGroup.add(bridgeDeck);

  for (const side of [-1, 1]) {
    const rail = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(deckCurve, 16, 0.08, 6, false)), stoneMat);
    rail.position.set(side * 0.85, 0.35, 0);
    bridgeGroup.add(rail);
  }

  const hitProxy = new THREE.Mesh(
    ownGeo(new THREE.CylinderGeometry(5.2, 5.5, 9.2, 12)),
    ownMat(new THREE.MeshBasicMaterial({ visible: false })),
  );
  hitProxy.position.set(0, 4.4, 0);
  hitProxy.userData.landmarkId = "quiz";
  mandala.add(hitProxy);

  return {
    id: "quiz",
    group,
    hitTarget: hitProxy,
    anchorPosition: new THREE.Vector3(baseX, baseY + 9.2, baseZ),
    focusTarget: new THREE.Vector3(baseX, baseY + 3.6, baseZ),
    setHighlight(strength) {
      goldRoofMat.emissiveIntensity = 0.16 + strength * 0.56;
    },
    update(elapsed) {
      dharmaWheel.rotation.z = elapsed * 0.35;
    },
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
