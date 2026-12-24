import * as THREE from "three";
import { sampleTerrainHeight } from "../terrain.js";
import { createPalaceLantern, createPolygonalFeiyanRoof } from "./archHelpers.js";

/**
 * Builds the 6th Landmark: Deer-Call Lakeside Mountain Trail Pavilion (鹿鸣山径亭)
 * on the Southwest Perfume Sea shore — anchoring the offline "Mountain Trail Runner"
 * mini-game & offline companion experience (/offline.html).
 */
export function buildMountainTrailLandmark(textures) {
  const group = new THREE.Group();
  group.name = "landmark-offline";
  group.userData.landmarkId = "offline";

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownGeo = (g) => { ownedGeometries.push(g); return g; };
  const ownMat = (m) => { ownedMaterials.push(m); return m; };

  const baseX = -17.5;
  const baseZ = 18.0;
  const baseY = sampleTerrainHeight(baseX, baseZ);

  const site = new THREE.Group();
  site.position.set(baseX, baseY, baseZ);
  site.rotation.y = 0.42;
  group.add(site);

  const stoneMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.stoneColor,
    color: "#e6decf",
    roughness: 0.74,
  }));
  const timberMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#6b4432",
    roughness: 0.72,
  }));
  const vermilionMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#a83c30",
    roughness: 0.56,
    emissive: new THREE.Color("#3a100c"),
    emissiveIntensity: 0.14,
  }));
  const roofMat = ownMat(new THREE.MeshStandardMaterial({
    map: textures.roofTileColor,
    color: "#5b7682",
    roughness: 0.46,
    metalness: 0.14,
    emissive: new THREE.Color("#1f2e35"),
    emissiveIntensity: 0.22,
    side: THREE.DoubleSide,
  }));
  const goldMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#e8bd5d",
    roughness: 0.26,
    metalness: 0.76,
    emissive: new THREE.Color("#8a6116"),
    emissiveIntensity: 0.22,
  }));
  const lanternGlowMat = ownMat(new THREE.MeshStandardMaterial({
    color: "#ffd99a",
    emissive: new THREE.Color("#f08834"),
    emissiveIntensity: 0.85,
    roughness: 0.35,
  }));

  // 1. Sculpted Lakeside Hexagonal Stone Platform
  const plinth = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(3.25, 3.65, 0.72, 6)), stoneMat);
  plinth.position.y = 0.28;
  plinth.castShadow = true;
  plinth.receiveShadow = true;
  site.add(plinth);

  const stepRing = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(2.75, 2.95, 0.28, 6)), stoneMat);
  stepRing.position.y = 0.74;
  stepRing.receiveShadow = true;
  site.add(stepRing);

  // 2. Hexagonal Waterside Trail Pavilion (鹿鸣亭) with Double Upturned Feiyan Eaves
  const colRadius = 2.08;
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2;
    const cx = Math.sin(a) * colRadius;
    const cz = Math.cos(a) * colRadius;

    const drum = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.16, 0.2, 0.24, 8)), stoneMat);
    drum.position.set(cx, 0.96, cz);
    site.add(drum);

    const col = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.095, 0.11, 2.35, 8)), vermilionMat);
    col.position.set(cx, 2.2, cz);
    col.castShadow = true;
    site.add(col);
  }

  // Carved wooden low bench railing (美人靠) around 4 sides
  const railRing = new THREE.Mesh(ownGeo(new THREE.TorusGeometry(colRadius, 0.08, 6, 6)), timberMat);
  railRing.rotation.x = Math.PI / 2;
  railRing.rotation.z = Math.PI / 6;
  railRing.position.y = 1.45;
  site.add(railRing);

  // Lower & Upper Sweeping Upturned Hexagonal Feiyan Roofs
  const lowerRoof = createPolygonalFeiyanRoof({
    radius: 3.15,
    height: 1.15,
    sides: 6,
    eaveLift: 0.26,
    roofMat,
    finialMat: null,
    ownGeo,
  });
  lowerRoof.position.y = 3.25;
  site.add(lowerRoof);

  const upperDrum = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(1.38, 1.48, 0.62, 6)), vermilionMat);
  upperDrum.position.y = 4.25;
  site.add(upperDrum);

  const upperRoof = createPolygonalFeiyanRoof({
    radius: 2.25,
    height: 1.32,
    sides: 6,
    eaveLift: 0.28,
    roofMat,
    finialMat: goldMat,
    ownGeo,
  });
  upperRoof.position.y = 4.48;
  site.add(upperRoof);

  // Hanging warm glowing cinnabar courtyard lanterns at the 3 front eaves
  const lanterns = [];
  for (let i = 0; i < 6; i += 2) {
    const a = (i / 6) * Math.PI * 2;
    const lantern = createPalaceLantern({ lanternGlowMat, capMat: goldMat, ownGeo, scale: 0.95 });
    lantern.position.set(Math.sin(a) * 2.45, 3.05, Math.cos(a) * 2.45);
    site.add(lantern);
    lanterns.push(lantern);
  }

  // 3. Curved Wooden Lakeside Boardwalk & Trail Arch (曲桥山径栈道)
  const walkCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(2.4, 0.45, 0.8),
    new THREE.Vector3(4.6, 0.32, 1.7),
    new THREE.Vector3(6.8, 0.28, 0.9),
    new THREE.Vector3(8.6, 0.35, -0.4),
  ]);
  const boardwalk = new THREE.Mesh(ownGeo(new THREE.TubeGeometry(walkCurve, 20, 0.56, 6, false)), timberMat);
  boardwalk.scale.set(1, 0.22, 1);
  boardwalk.position.y = 0.08;
  boardwalk.receiveShadow = true;
  boardwalk.castShadow = true;
  site.add(boardwalk);

  // Boardwalk wooden pilings & warm trail-marker lantern posts (echoing the runner game!)
  const postGeo = ownGeo(new THREE.CylinderGeometry(0.06, 0.075, 1.35, 6));
  const walkPts = [0.22, 0.55, 0.86];
  for (const t of walkPts) {
    const pt = walkCurve.getPoint(t);
    const piling = new THREE.Mesh(postGeo, timberMat);
    piling.position.set(pt.x, pt.y - 0.42, pt.z);
    site.add(piling);

    const lampPost = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.045, 0.055, 1.15, 6)), vermilionMat);
    lampPost.position.set(pt.x, pt.y + 0.62, pt.z + 0.45);
    site.add(lampPost);

    const miniLantern = createPalaceLantern({ lanternGlowMat, capMat: goldMat, ownGeo, scale: 0.65 });
    miniLantern.position.set(pt.x, pt.y + 1.24, pt.z + 0.45);
    site.add(miniLantern);
    lanterns.push(miniLantern);
  }

  // Interactive invisible raycast proxy
  const hitProxy = new THREE.Mesh(
    ownGeo(new THREE.CylinderGeometry(4.4, 4.8, 7.2, 10)),
    ownMat(new THREE.MeshBasicMaterial({ visible: false })),
  );
  hitProxy.position.set(0.5, 3.2, 0);
  hitProxy.userData.landmarkId = "offline";
  site.add(hitProxy);

  return {
    id: "offline",
    group,
    hitTarget: hitProxy,
    anchorPosition: new THREE.Vector3(baseX, baseY + 7.2, baseZ),
    focusTarget: new THREE.Vector3(baseX + 0.6, baseY + 2.6, baseZ),
    setHighlight(strength) {
      goldMat.emissiveIntensity = 0.22 + strength * 0.55;
      lanternGlowMat.emissiveIntensity = 0.85 + strength * 0.75;
    },
    update(elapsed) {
      for (let i = 0; i < lanterns.length; i++) {
        lanterns[i].rotation.z = Math.sin(elapsed * 1.4 + i * 1.1) * 0.05;
      }
    },
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
    },
  };
}
