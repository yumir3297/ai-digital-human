import * as THREE from "three";
import { sampleTerrainHeight } from "../terrain.js";
import {
  createDougongFrieze,
  createFeiyanRoof,
  createPalaceLantern,
  createPolygonalFeiyanRoof,
} from "./archHelpers.js";

/**
 * Builds:
 * 1) Five Wisdom Gate (五智门 — 6-pillar 5-bay granite pailou archway at south entry)
 * 2) Fivefold Marble Bridges (五明桥 — parallel white-marble arched bridges across Perfume Sea)
 * 3) Xiangfu Temple & Panoramic Overlook Pavilion (祥符禅寺与览胜台 on the West Ridge)
 *    which anchors the "Realtime Map / Panoramic Overview" (实时地图) spatial node.
 */
export function buildGateAndTemple(textures) {
  const group = new THREE.Group();
  group.name = "landmark-map";
  group.userData.landmarkId = "map";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownGeo = (g) => { ownedGeometries.push(g); return g; };
  const ownMat = (m) => { ownedMaterials.push(m); return m; };

  const stoneMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.stoneColor,
    color: "#e6dfd1",
    roughness: 0.74,
    metalness: 0.04,
  }));
  const marbleMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#f2ede3",
    roughness: 0.62,
    metalness: 0.06,
  }));
  const roofMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.roofTileColor,
    color: "#607b87",
    roughness: 0.48,
    metalness: 0.14,
    emissive: new THREE.Color("#1e2d34"),
    emissiveIntensity: 0.24,
    side: THREE.DoubleSide,
  }));
  const vermilionMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#9e3a2f",
    roughness: 0.58,
    metalness: 0.08,
    emissive: new THREE.Color("#33110d"),
    emissiveIntensity: 0.1,
  }));
  const creamWallMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#f2ead9",
    roughness: 0.76,
  }));
  const goldTrimMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#e6ba58",
    roughness: 0.26,
    metalness: 0.74,
    emissive: new THREE.Color("#886017"),
    emissiveIntensity: 0.2,
  }));
  const lanternGlowMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#ffd99a",
    emissive: new THREE.Color("#f08a34"),
    emissiveIntensity: 0.85,
    roughness: 0.36,
  }));
  const warmWindowMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#f8d99c",
    emissive: new THREE.Color("#d98b32"),
    emissiveIntensity: 0.45,
    roughness: 0.4,
  }));
  const timberMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#6b4230",
    roughness: 0.7,
  }));

  // =========================================================================
  // 1. Five Wisdom Gate (五智门) — Southern Axis Entry Ceremonial Pailou
  // =========================================================================
  const gateY = sampleTerrainHeight(0, 24.8);
  const gate = new THREE.Group();
  gate.position.set(0, gateY, 24.8);
  group.add(gate);

  const gateBase = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(9.6, 0.36, 2.2)), stoneMat);
  gateBase.position.y = 0.14;
  gateBase.receiveShadow = true;
  gate.add(gateBase);

  const pillarXs = [-4.1, -2.55, -0.95, 0.95, 2.55, 4.1];
  const pillarHs = [2.65, 3.35, 4.15, 4.15, 3.35, 2.65];
  for (let i = 0; i < pillarXs.length; i++) {
    const px = pillarXs[i];
    const ph = pillarHs[i];
    const drum = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(0.46, 0.45, 0.62)), marbleMat);
    drum.position.set(px, 0.45, 0);
    gate.add(drum);

    const col = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(0.26, ph, 0.28)), marbleMat);
    col.position.set(px, 0.32 + ph * 0.5, 0);
    col.castShadow = true;
    gate.add(col);
  }

  // Stepped bay lintels and authentic concave upturned Feiyan eaves (五门错落飞檐)
  const baySpecs = [
    { x: 0, w: 2.55, y: 4.35, roofH: 0.78 },
    { x: -1.75, w: 1.98, y: 3.55, roofH: 0.62 },
    { x: 1.75, w: 1.98, y: 3.55, roofH: 0.62 },
    { x: -3.32, w: 1.82, y: 2.85, roofH: 0.52 },
    { x: 3.32, w: 1.82, y: 2.85, roofH: 0.52 },
  ];
  for (const b of baySpecs) {
    const lintel = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(b.w * 0.9, 0.36, 0.34)), marbleMat);
    lintel.position.set(b.x, b.y - 0.38, 0);
    gate.add(lintel);

    const plaque = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(b.w * 0.48, 0.26, 0.38)), goldTrimMat);
    plaque.position.set(b.x, b.y - 0.36, 0);
    gate.add(plaque);

    const bayRoof = createFeiyanRoof({
      width: b.w * 1.12,
      depth: 1.28,
      height: b.roofH,
      ridgeWidthRatio: 0.64,
      eaveFlare: 0.28,
      roofMat,
      ridgeMat: goldTrimMat,
      ownGeo,
    });
    bayRoof.position.set(b.x, b.y - 0.12, 0);
    gate.add(bayRoof);
  }

  // Hanging warm palace lanterns flanking the central gate bay
  for (const side of [-1, 1]) {
    const lantern = createPalaceLantern({ lanternGlowMat, capMat: goldTrimMat, ownGeo, scale: 0.85 });
    lantern.position.set(side * 0.72, 3.55, 0.26);
    gate.add(lantern);
  }

  // =========================================================================
  // 2. Fivefold Marble Arched Bridges (五明桥) spanning Perfume Sea
  // =========================================================================
  const bridgesGroup = new THREE.Group();
  bridgesGroup.position.set(0, 0.02, 20.5);
  group.add(bridgesGroup);

  // Sculpted solid marble arch bridge profile extruded for authentic masonry solidity
  const archSpan = 6.2;
  const bridgeShape = new THREE.Shape();
  bridgeShape.moveTo(-archSpan * 0.5, -0.35);
  bridgeShape.lineTo(-archSpan * 0.5, 0.52);
  bridgeShape.quadraticCurveTo(0, 1.48, archSpan * 0.5, 0.52);
  bridgeShape.lineTo(archSpan * 0.5, -0.35);
  bridgeShape.lineTo(archSpan * 0.34, -0.35);
  bridgeShape.quadraticCurveTo(0, 1.02, -archSpan * 0.34, -0.35);
  bridgeShape.closePath();

  const solidArchGeo = ownGeo(new THREE.ExtrudeGeometry(bridgeShape, {
    depth: 1.0,
    bevelEnabled: true,
    bevelThickness: 0.04,
    bevelSize: 0.03,
    bevelSegments: 2,
  }));
  solidArchGeo.rotateY(Math.PI / 2);
  solidArchGeo.translate(-0.5, 0, 0);

  const railCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0, 0.68, -archSpan * 0.48),
    new THREE.Vector3(0, 1.18, 0),
    new THREE.Vector3(0, 0.68, archSpan * 0.48),
  ]);
  const railGeo = ownGeo(new THREE.TubeGeometry(railCurve, 18, 0.065, 6, false));

  const bridgeXs = [-3.4, -1.7, 0, 1.7, 3.4];
  for (let i = 0; i < bridgeXs.length; i++) {
    const bx = bridgeXs[i];
    const isCenter = i === 2;
    const widthScale = isCenter ? 1.28 : 0.88;

    const arch = new THREE.Mesh(solidArchGeo, marbleMat);
    arch.position.set(bx, 0, 0);
    arch.scale.set(widthScale, 1, 1);
    arch.castShadow = true;
    arch.receiveShadow = true;
    bridgesGroup.add(arch);

    for (const side of [-1, 1]) {
      const rail = new THREE.Mesh(railGeo, stoneMat);
      rail.position.set(bx + side * (widthScale * 0.46), 0.16, 0);
      bridgesGroup.add(rail);
    }
  }

  // =========================================================================
  // 3. Xiangfu Temple & Panoramic Overlook (祥符禅寺 · 览胜台) — West Ridge
  // =========================================================================
  const westX = -18.5;
  const westZ = 6.5;
  const westY = sampleTerrainHeight(westX, westZ);

  const temple = new THREE.Group();
  temple.position.set(westX, westY, westZ);
  temple.rotation.y = 0.38;
  group.add(temple);

  // Sculpted stone viewing terrace overlooking the entire scenic area
  const terrace = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(11.4, 1.1, 9.2)), stoneMat);
  terrace.position.set(0, 0.45, 0);
  terrace.castShadow = true;
  terrace.receiveShadow = true;
  temple.add(terrace);

  // Courtyard low ochre wall framing the back & sides
  const backWall = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(11.0, 1.25, 0.35)), creamWallMat);
  backWall.position.set(0, 1.55, -4.3);
  temple.add(backWall);

  // Main Jiangnan Monastic Hall (祥符禅寺主殿)
  const hallBase = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(7.2, 0.55, 4.8)), marbleMat);
  hallBase.position.set(-0.6, 1.22, -0.8);
  temple.add(hallBase);

  const hallBody = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(6.4, 2.25, 4.1)), creamWallMat);
  hallBody.position.set(-0.6, 2.55, -0.8);
  hallBody.castShadow = true;
  hallBody.receiveShadow = true;
  temple.add(hallBody);

  // Vermilion timber colonnade along front facade
  const colGeo = ownGeo(new THREE.CylinderGeometry(0.11, 0.12, 2.25, 8));
  for (let i = -3; i <= 3; i++) {
    const c = new THREE.Mesh(colGeo, vermilionMat);
    c.position.set(-0.6 + i * 0.94, 2.55, 1.32);
    c.castShadow = true;
    temple.add(c);
  }

  // Double-eave Jiangnan concave upturned Feiyan hip-and-gable roof (重檐飞檐歇山顶)
  const templeDoors = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(2.1, 1.72, 0.14)), warmWindowMat);
  templeDoors.position.set(-0.6, 2.28, 1.28);
  temple.add(templeDoors);

  const dougong1 = createDougongFrieze({ width: 6.6, depth: 4.3, y: 3.62, mat: timberMat, ownGeo, spacing: 0.78 });
  dougong1.position.set(-0.6, 0, -0.8);
  temple.add(dougong1);

  const lowerFeiyan = createFeiyanRoof({
    width: 8.6,
    depth: 5.9,
    height: 1.32,
    ridgeWidthRatio: 0.58,
    eaveFlare: 0.26,
    roofMat,
    ridgeMat: goldTrimMat,
    ownGeo,
  });
  lowerFeiyan.position.set(-0.6, 3.68, -0.8);
  temple.add(lowerFeiyan);

  const upperWall = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(4.5, 0.84, 2.75)), vermilionMat);
  upperWall.position.set(-0.6, 4.78, -0.8);
  temple.add(upperWall);

  const upperFeiyan = createFeiyanRoof({
    width: 6.5,
    depth: 4.35,
    height: 1.48,
    ridgeWidthRatio: 0.56,
    eaveFlare: 0.3,
    roofMat,
    ridgeMat: goldTrimMat,
    ownGeo,
  });
  upperFeiyan.position.set(-0.6, 5.15, -0.8);
  temple.add(upperFeiyan);

  // Courtyard bronze incense burner tripod & warm entrance lanterns
  const censer = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.45, 0.36, 0.72, 12)), goldTrimMat);
  censer.position.set(-0.6, 1.38, 2.75);
  censer.castShadow = true;
  temple.add(censer);

  for (const side of [-1, 1]) {
    const hallLantern = createPalaceLantern({ lanternGlowMat, capMat: goldTrimMat, ownGeo, scale: 0.92 });
    hallLantern.position.set(-0.6 + side * 2.25, 3.15, 1.45);
    temple.add(hallLantern);
  }

  // Octagonal Jiangnan Overlook Bell Pavilion (观景钟亭) on east edge of terrace
  const pavGroup = new THREE.Group();
  pavGroup.position.set(4.15, 1.0, 2.25);
  temple.add(pavGroup);

  const pavPlinth = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(1.68, 1.85, 0.42, 8)), marbleMat);
  pavPlinth.position.y = 0.2;
  pavGroup.add(pavPlinth);

  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2;
    const pCol = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.08, 0.09, 2.1, 6)), vermilionMat);
    pCol.position.set(Math.sin(a) * 1.35, 1.4, Math.cos(a) * 1.35);
    pavGroup.add(pCol);
  }
  const bell = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.32, 0.48, 0.78, 12)), goldTrimMat);
  bell.position.y = 1.55;
  pavGroup.add(bell);

  const pavRoof = createPolygonalFeiyanRoof({
    radius: 2.52,
    height: 1.48,
    sides: 8,
    eaveLift: 0.26,
    roofMat,
    finialMat: goldTrimMat,
    ownGeo,
  });
  pavRoof.position.y = 2.42;
  pavGroup.add(pavRoof);

  const hitProxy = new THREE.Mesh(
    ownGeo(new THREE.BoxGeometry(12.2, 8.2, 10.2)),
    ownMat(new THREE.MeshBasicMaterial({ visible: false })),
  );
  hitProxy.position.set(0.4, 3.8, 0);
  hitProxy.userData.landmarkId = "map";
  temple.add(hitProxy);

  return {
    id: "map",
    group,
    hitTarget: hitProxy,
    anchorPosition: new THREE.Vector3(westX + 0.6, westY + 8.6, westZ),
    focusTarget: new THREE.Vector3(westX + 0.4, westY + 3.4, westZ),
    setHighlight(strength) {
      goldTrimMat.emissiveIntensity = 0.14 + strength * 0.56;
    },
    update() {},
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
