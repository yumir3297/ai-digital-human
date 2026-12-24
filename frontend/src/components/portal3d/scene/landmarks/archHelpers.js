import * as THREE from "three";

/**
 * Shared procedural Chinese architectural craft helpers:
 * - Authentic concave-sloped hip roofs with upturned corner flying eaves (飞檐)
 * - Sweeping octagonal/hexagonal pavilion pagoda roofs
 * - Timber Dougong eaves bracket strips (斗拱)
 * - Warm glowing Chinese courtyard lanterns (宫灯)
 */

/**
 * Builds a traditional Chinese concave hip-and-gable inspired roof with
 * graceful upturned corner eaves (飞檐) + sculpted ridge & Chiwen finials.
 */
export function createFeiyanRoof({
  width = 6.0,
  depth = 4.2,
  height = 1.45,
  ridgeWidthRatio = 0.56,
  eaveFlare = 0.24,
  roofMat,
  ridgeMat,
  ownGeo,
}) {
  const group = new THREE.Group();

  const segX = 18;
  const segZ = 14;
  const geo = ownGeo(new THREE.PlaneGeometry(width, depth, segX, segZ));
  geo.rotateX(-Math.PI / 2);

  const pos = geo.attributes.position;
  const halfW = width * 0.5;
  const halfD = depth * 0.5;
  const ridgeHalfW = halfW * ridgeWidthRatio;

  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const z = pos.getZ(i);

    const ax = Math.abs(x);
    const az = Math.abs(z);

    // Distance from central ridge line segment [-ridgeHalfW, +ridgeHalfW]
    const dxRidge = Math.max(0, ax - ridgeHalfW) / Math.max(halfW - ridgeHalfW, 0.001);
    const dzRidge = az / halfD;
    const edgeDist = Math.min(1, Math.max(dxRidge, dzRidge));

    // Classic Chinese concave roof sag (举折曲线): steeper near ridge, sweeping flat near eaves
    let y = height * Math.pow(1 - edgeDist, 1.55);

    // Upturned flying corner eaves (飞檐起翘) concentrated near outer corners
    const cornerFactor = Math.pow((ax / halfW) * (az / halfD), 1.65);
    const outerBand = Math.pow(edgeDist, 2.6);
    y += cornerFactor * outerBand * eaveFlare * height;

    // Gentle upward lip all along outer eaves edge
    y += Math.pow(edgeDist, 5.0) * 0.08 * height;

    pos.setY(i, y);
  }
  geo.computeVertexNormals();

  const roofMesh = new THREE.Mesh(geo, roofMat);
  roofMesh.castShadow = true;
  roofMesh.receiveShadow = true;
  group.add(roofMesh);

  // Subtle underside eaves soffit skirt so roof never reads paper-thin from low angles
  const soffitGeo = ownGeo(new THREE.BoxGeometry(width * 0.86, 0.14, depth * 0.84));
  const soffit = new THREE.Mesh(soffitGeo, roofMat);
  soffit.position.y = 0.05;
  group.add(soffit);

  // Sculpted main ridge beam (正脊) + upturned dragon-tail Chiwen finials (鸱吻)
  if (ridgeMat) {
    const ridgeLen = width * ridgeWidthRatio + 0.18;
    const mainRidge = new THREE.Mesh(ownGeo(new THREE.BoxGeometry(ridgeLen, 0.18, 0.16)), ridgeMat);
    mainRidge.position.y = height + 0.07;
    group.add(mainRidge);

    const chiwenGeo = ownGeo(new THREE.ConeGeometry(0.14, 0.36, 6));
    for (const side of [-1, 1]) {
      const chiwen = new THREE.Mesh(chiwenGeo, ridgeMat);
      chiwen.position.set(side * (ridgeLen * 0.5 - 0.04), height + 0.24, 0);
      chiwen.rotation.z = -side * 0.28;
      group.add(chiwen);
    }

    // Subtle corner ridge beads at the 4 upturned flying eaves tips
    const beadGeo = ownGeo(new THREE.SphereGeometry(0.085, 8, 6));
    for (const sx of [-1, 1]) {
      for (const sz of [-1, 1]) {
        const bead = new THREE.Mesh(beadGeo, ridgeMat);
        bead.position.set(sx * halfW * 0.98, (eaveFlare + 0.08) * height + 0.06, sz * halfD * 0.98);
        group.add(bead);
      }
    }
  }

  return group;
}

/**
 * Builds a graceful concave hexagonal or octagonal pavilion roof with
 * upturned corner tips and a golden lotus finial spire (攒尖飞檐亭顶).
 */
export function createPolygonalFeiyanRoof({
  radius = 2.4,
  height = 1.45,
  sides = 8,
  eaveLift = 0.22,
  roofMat,
  finialMat,
  ownGeo,
}) {
  const group = new THREE.Group();

  // Lathe concave profile ordered BOTTOM-to-TOP (outer eave -> tip) so Three.js computes outward front-facing normals!
  const rings = 9;
  const pts = [];
  for (let r = rings; r >= 0; r--) {
    const t = r / rings; // 1 = outer eave, 0 = tip
    const rad = Math.max(0.01, t * radius);
    let y = height * Math.pow(1 - t, 1.55);
    y += Math.pow(t, 4.0) * eaveLift * height;
    pts.push(new THREE.Vector2(rad, y));
  }
  const geo = ownGeo(new THREE.LatheGeometry(pts, sides));
  // Subtle extra uplift right at the polygonal corners (ribs)
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const vx = pos.getX(i);
    const vy = pos.getY(i);
    const vz = pos.getZ(i);
    const rNorm = Math.hypot(vx, vz) / Math.max(radius, 0.001);
    if (rNorm > 0.75) {
      pos.setY(i, vy + Math.pow((rNorm - 0.75) / 0.25, 2) * 0.14);
    }
  }
  geo.computeVertexNormals();

  const roof = new THREE.Mesh(geo, roofMat);
  roof.castShadow = true;
  roof.receiveShadow = true;
  group.add(roof);

  if (finialMat) {
    const baseRing = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.14, 0.24, 0.22, sides)), finialMat);
    baseRing.position.y = height + 0.08;
    group.add(baseRing);

    const orb = new THREE.Mesh(ownGeo(new THREE.SphereGeometry(0.16, 12, 10)), finialMat);
    orb.position.y = height + 0.3;
    group.add(orb);

    const tip = new THREE.Mesh(ownGeo(new THREE.ConeGeometry(0.08, 0.34, 8)), finialMat);
    tip.position.y = height + 0.56;
    group.add(tip);
  }

  return group;
}

/**
 * Adds a rhythmic timber Dougong (斗拱) bracket frieze beneath temple eaves.
 */
export function createDougongFrieze({ width, depth, y, mat, ownGeo, spacing = 0.85 }) {
  const group = new THREE.Group();
  const blockGeo = ownGeo(new THREE.BoxGeometry(0.22, 0.18, 0.28));
  const countX = Math.max(3, Math.floor(width / spacing));
  for (let i = 0; i < countX; i++) {
    const t = countX === 1 ? 0.5 : i / (countX - 1);
    const x = (t - 0.5) * (width - 0.5);
    for (const sz of [-1, 1]) {
      const b = new THREE.Mesh(blockGeo, mat);
      b.position.set(x, y, sz * (depth * 0.5 + 0.05));
      group.add(b);
    }
  }
  return group;
}

/**
 * Builds a refined glowing warm Chinese palace lantern (宫灯 / 廊灯).
 */
export function createPalaceLantern({ lanternGlowMat, capMat, ownGeo, scale = 1.0 }) {
  const group = new THREE.Group();
  const body = new THREE.Mesh(ownGeo(new THREE.SphereGeometry(0.18 * scale, 10, 8)), lanternGlowMat);
  body.scale.set(0.88, 1.25, 0.88);
  group.add(body);

  const topCap = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.12 * scale, 0.18 * scale, 0.08 * scale, 6)), capMat);
  topCap.position.y = 0.23 * scale;
  group.add(topCap);

  const botCap = new THREE.Mesh(ownGeo(new THREE.CylinderGeometry(0.13 * scale, 0.08 * scale, 0.08 * scale, 6)), capMat);
  botCap.position.y = -0.22 * scale;
  group.add(botCap);

  return group;
}
