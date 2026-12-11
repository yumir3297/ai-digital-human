import * as THREE from "three";
import pavingUrl from "../assets/courtyard/paving.webp";
import { paintCourtyardVista } from "./courtyardVista.js";

export function createCourtyard(group) {
  const createCanvas2d = (width, height) => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("无法创建庭院 2D Canvas 上下文");
    return { canvas, context };
  };
  const vistaSurface = createCanvas2d(1536, 768);
  const waterSurface = createCanvas2d(1024, 256);
  const shadowSurface = createCanvas2d(256, 256);
  const pavingSurface = createCanvas2d(1, 1);

  const scene = new THREE.Group();
  scene.name = "courtyard-decoration";
  group.add(scene);

  const geometries = new Set();
  const materials = new Set();
  const textures = new Set();
  let activeGroup = scene;

  const ownGeometry = (geometry) => {
    geometries.add(geometry);
    return geometry;
  };
  const ownMaterial = (material) => {
    materials.add(material);
    return material;
  };
  const ownTexture = (texture) => {
    textures.add(texture);
    return texture;
  };
  const mesh = (geometry, material, name) => {
    const object = new THREE.Mesh(ownGeometry(geometry), ownMaterial(material));
    object.name = name;
    object.castShadow = false;
    object.receiveShadow = false;
    activeGroup.add(object);
    return object;
  };
  const standard = (color, roughness = 0.88) =>
    new THREE.MeshStandardMaterial({ color, roughness, metalness: 0.02 });
  const box = (name, x, y, z, width, height, depth, material) => {
    const object = mesh(
      new THREE.BoxGeometry(width, height, depth),
      material,
      name,
    );
    object.position.set(x, y, z);
    return object;
  };
  const beam = (name, start, end, radius, material, radialSegments = 7) => {
    const a = new THREE.Vector3(...start);
    const b = new THREE.Vector3(...end);
    const direction = new THREE.Vector3().subVectors(b, a);
    const object = mesh(
      new THREE.CylinderGeometry(radius * 0.92, radius, direction.length(), radialSegments),
      material,
      name,
    );
    object.position.copy(a).add(b).multiplyScalar(0.5);
    object.quaternion.setFromUnitVectors(
      new THREE.Vector3(0, 1, 0),
      direction.normalize(),
    );
    return object;
  };
  const canvasTexture = (canvas) => {
    const texture = ownTexture(new THREE.CanvasTexture(canvas));
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.wrapS = THREE.ClampToEdgeWrapping;
    texture.wrapT = THREE.ClampToEdgeWrapping;
    texture.anisotropy = 4;
    return texture;
  };

  // The painted landscape sits on the camera's sightline at the far end.
  const vistaCanvas = paintCourtyardVista(vistaSurface.canvas, vistaSurface.context);
  const vistaTexture = canvasTexture(vistaCanvas);
  const vista = mesh(
    new THREE.PlaneGeometry(34, 17),
    new THREE.MeshBasicMaterial({
      map: vistaTexture,
      toneMapped: false,
      side: THREE.DoubleSide,
    }),
    "painted-mountain-backdrop",
  );
  vista.position.set(0, -1.35, -22);
  vista.rotation.x = -0.115;
  vista.renderOrder = -2;

  // A broad, quiet reflecting pool begins beyond the terrace's stone edge.
  const { canvas: waterCanvas, context: waterContext } = waterSurface;
  const waterWash = waterContext.createLinearGradient(0, 0, 0, 256);
  waterWash.addColorStop(0, "#91aaa0");
  waterWash.addColorStop(0.42, "#a5bbb0");
  waterWash.addColorStop(1, "#829f98");
  waterContext.fillStyle = waterWash;
  waterContext.fillRect(0, 0, 1024, 256);
  for (let i = 0; i < 38; i += 1) {
    const y = 10 + i * 6.3;
    const x = (i * 137) % 1024;
    const length = 90 + ((i * 53) % 260);
    waterContext.strokeStyle =
      i % 3 === 0 ? "rgba(238, 232, 210, 0.17)" : "rgba(55, 81, 76, 0.07)";
    waterContext.lineWidth = i % 4 === 0 ? 2 : 1;
    waterContext.beginPath();
    waterContext.moveTo(x, y);
    waterContext.bezierCurveTo(
      x + length * 0.28,
      y - 2,
      x + length * 0.68,
      y + 2,
      x + length,
      y,
    );
    waterContext.stroke();
  }
  const waterTexture = canvasTexture(waterCanvas);
  const pool = mesh(
    new THREE.PlaneGeometry(34, 9.2),
    new THREE.MeshBasicMaterial({
      map: waterTexture,
      toneMapped: false,
      side: THREE.DoubleSide,
    }),
    "still-courtyard-pool",
  );
  pool.rotation.x = -Math.PI / 2;
  pool.position.set(0, -1.895, -7.1);

  // Real stone paving runs from the waterline toward the camera.
  const pavingTexture = ownTexture(
    new THREE.TextureLoader().load(pavingUrl, (texture) => {
      const source = texture.image;
      const canvas = pavingSurface.canvas;
      canvas.width = source.width;
      canvas.height = source.height;
      const context = pavingSurface.context;
      context.filter = "contrast(78%) saturate(72%) brightness(112%) sepia(10%)";
      context.drawImage(source, 0, 0);
      texture.image = canvas;
      texture.needsUpdate = true;
    }),
  );
  pavingTexture.colorSpace = THREE.SRGBColorSpace;
  pavingTexture.wrapS = THREE.RepeatWrapping;
  pavingTexture.wrapT = THREE.RepeatWrapping;
  pavingTexture.repeat.set(2.4, 1.8);
  pavingTexture.anisotropy = 8;
  const terrace = mesh(
    new THREE.PlaneGeometry(34, 19),
    new THREE.MeshStandardMaterial({
      map: pavingTexture,
      color: 0xe0d9ca,
      roughness: 0.96,
      metalness: 0,
      emissive: 0x504a3f,
      emissiveIntensity: 0.08,
    }),
    "near-stone-terrace",
  );
  terrace.rotation.x = -Math.PI / 2;
  terrace.position.set(0, -1.92, 6);

  const stone = standard(0x9b988b);
  const pavilionStone = standard(0xb9b3a5);
  box("terrace-waterline-coping", 0, -1.98, -2.5, 34, 0.14, 0.22, stone);
  const copingLight = standard(0x92968d);
  box("coping-worn-top", 0, -1.9, -2.52, 34, 0.035, 0.2, copingLight);

  // A soft, layered contact shadow is intentionally independent of scene lights.
  const { canvas: shadowCanvas, context: shadowContext } = shadowSurface;
  const shadowGradient = shadowContext.createRadialGradient(
    128,
    128,
    12,
    128,
    128,
    126,
  );
  shadowGradient.addColorStop(0, "rgba(50, 45, 37, 0.29)");
  shadowGradient.addColorStop(0.35, "rgba(58, 53, 45, 0.19)");
  shadowGradient.addColorStop(0.72, "rgba(58, 53, 45, 0.055)");
  shadowGradient.addColorStop(1, "rgba(58, 53, 45, 0)");
  shadowContext.fillStyle = shadowGradient;
  shadowContext.fillRect(0, 0, 256, 256);
  const shadowTexture = canvasTexture(shadowCanvas);
  const shadowMaterial = new THREE.MeshBasicMaterial({
    map: shadowTexture,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
    side: THREE.DoubleSide,
  });
  const footShadow = mesh(
    new THREE.PlaneGeometry(1.75, 0.62),
    shadowMaterial,
    "soft-foot-shadow",
  );
  footShadow.rotation.set(-Math.PI / 2, 0, -0.12);
  footShadow.position.set(0, -1.895, 0.43);
  footShadow.renderOrder = 2;
  for (const x of [-0.16, 0.16]) {
    const contactShadow = mesh(
      new THREE.PlaneGeometry(0.36, 0.2),
      new THREE.MeshBasicMaterial({
        map: shadowTexture,
        transparent: true,
        depthWrite: false,
        toneMapped: false,
        side: THREE.DoubleSide,
        opacity: 0.82,
      }),
      "close-contact-shadow",
    );
    contactShadow.rotation.x = -Math.PI / 2;
    contactShadow.position.set(x, -1.888, 0.02);
    contactShadow.renderOrder = 3;
  }

  // The pavilion is open and finely framed, with a lifted, swept tiled roof.
  const pavilionX = 4.1;
  const pavilionZ = -6.8;
  const halfWidth = 1.35;
  const halfDepth = 1.5;
  const floorY = -1.62;
  const eaveY = 0.68;
  const ridgeY = 1.48;
  const pavilionGroup = new THREE.Group();
  pavilionGroup.name = "courtyard-pavilion";
  scene.add(pavilionGroup);
  activeGroup = pavilionGroup;
  const wood = standard(0x58483a, 0.8);
  const woodLight = standard(0x79614a, 0.82);
  const roofMaterial = new THREE.MeshStandardMaterial({
    color: 0x465958,
    roughness: 0.9,
    metalness: 0.02,
    side: THREE.DoubleSide,
  });
  const roofEdgeMaterial = standard(0x344746, 0.88);

  box(
    "pavilion-stone-platform",
    pavilionX,
    -1.77,
    pavilionZ,
    4.25,
    0.24,
    3.9,
    pavilionStone,
  );
  box(
    "pavilion-stone-bridge",
    pavilionX,
    -1.77,
    -3.65,
    1.55,
    0.24,
    2.45,
    pavilionStone,
  );

  // Pale stone piers and understated bridge rails keep the approach legible.
  for (const xSide of [-1, 1]) {
    for (const zSide of [-1, 1]) {
      box(
        "pavilion-platform-pier",
        pavilionX + xSide * 1.72,
        -1.91,
        pavilionZ + zSide * 1.48,
        0.28,
        0.46,
        0.3,
        pavilionStone,
      );
    }
    const railX = pavilionX + xSide * 0.72;
    for (const z of [-4.78, -2.55]) {
      box("pavilion-bridge-baluster", railX, -1.53, z, 0.13, 0.5, 0.13, pavilionStone);
    }
    box("pavilion-bridge-rail", railX, -1.32, -3.66, 0.15, 0.12, 2.35, pavilionStone);
  }

  // Four slender posts leave the interior fully open.
  for (const xSide of [-1, 1]) {
    for (const zSide of [-1, 1]) {
      const post = mesh(
        new THREE.CylinderGeometry(0.075, 0.105, 2.4, 9),
        wood,
        "pavilion-timber-post",
      );
      post.position.set(
        pavilionX + xSide * (halfWidth - 0.18),
        floorY + 1.2,
        pavilionZ + zSide * (halfDepth - 0.15),
      );
    }
  }
  // Low rails and restrained lattice work, kept below the open sightline.
  for (const zSide of [-1, 1]) {
    const z = pavilionZ + zSide * (halfDepth - 0.15);
    beam(
      "pavilion-side-rail",
      [pavilionX - halfWidth + 0.18, floorY + 0.55, z],
      [pavilionX + halfWidth - 0.18, floorY + 0.55, z],
      0.055,
      woodLight,
    );
  }
  for (let i = 0; i < 7; i += 1) {
    const x = pavilionX - 1.15 + i * (2.3 / 6);
    beam(
      "fine-pavilion-lattice",
      [x, floorY + 0.68, pavilionZ + halfDepth - 0.16],
      [x + 0.25, floorY + 1.72, pavilionZ + halfDepth - 0.16],
      0.022,
      woodLight,
      5,
    );
    beam(
      "fine-pavilion-lattice",
      [x + 0.25, floorY + 0.68, pavilionZ + halfDepth - 0.16],
      [x, floorY + 1.72, pavilionZ + halfDepth - 0.16],
      0.022,
      woodLight,
      5,
    );
  }

  // Roof panels are gently curved in section; the upturned tips avoid a boxy silhouette.
  const roofPoint = (side, t, z) => {
    const x = side * t * (halfWidth + 0.38);
    const lift = t > 0.82 ? 0.15 * ((t - 0.82) / 0.18) ** 2 : 0;
    const y = ridgeY - t * 0.95 + lift;
    return [pavilionX + x, y, pavilionZ + z];
  };
  const makeRoofPanel = (side) => {
    const positions = [];
    const indices = [];
    const across = 12;
    const along = 8;
    for (let row = 0; row <= across; row += 1) {
      const t = row / across;
      for (let col = 0; col <= along; col += 1) {
        const z = -halfDepth - 0.32 + (col / along) * (2 * halfDepth + 0.64);
        positions.push(...roofPoint(side, t, z));
      }
    }
    for (let row = 0; row < across; row += 1) {
      for (let col = 0; col < along; col += 1) {
        const a = row * (along + 1) + col;
        const b = a + along + 1;
        if (side > 0) indices.push(a, a + 1, b, b, a + 1, b + 1);
        else indices.push(a, b, a + 1, b, b + 1, a + 1);
      }
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute(
      "position",
      new THREE.Float32BufferAttribute(positions, 3),
    );
    geometry.setIndex(indices);
    geometry.computeVertexNormals();
    return geometry;
  };
  mesh(makeRoofPanel(-1), roofMaterial, "curved-pavilion-roof-left");
  mesh(makeRoofPanel(1), roofMaterial, "curved-pavilion-roof-right");

  const eaveCurve = (side) => {
    const points = [];
    for (let i = 0; i <= 8; i += 1) {
      points.push(
        new THREE.Vector3(
          ...roofPoint(side, 1, -halfDepth - 0.32 + (i / 8) * (2 * halfDepth + 0.64)),
        ),
      );
    }
    return new THREE.CatmullRomCurve3(points);
  };
  for (const side of [-1, 1]) {
    mesh(
      new THREE.TubeGeometry(eaveCurve(side), 32, 0.075, 7, false),
      roofEdgeMaterial,
      "swept-roof-eave",
    );
  }
  beam(
    "pavilion-ridge-cap",
    [pavilionX, ridgeY + 0.025, pavilionZ - halfDepth - 0.38],
    [pavilionX, ridgeY + 0.025, pavilionZ + halfDepth + 0.38],
    0.095,
    roofEdgeMaterial,
  );
  // Open gable tracery gives the front a crafted silhouette rather than a solid fascia.
  for (const side of [-1, 1]) {
    beam(
      "gable-brace",
      [pavilionX + side * (halfWidth - 0.12), eaveY + 0.08, pavilionZ + halfDepth + 0.13],
      [pavilionX, ridgeY - 0.04, pavilionZ + halfDepth + 0.13],
      0.055,
      woodLight,
    );
  }
  beam(
    "gable-tie",
    [pavilionX - halfWidth + 0.12, eaveY + 0.08, pavilionZ + halfDepth + 0.13],
    [pavilionX + halfWidth - 0.12, eaveY + 0.08, pavilionZ + halfDepth + 0.13],
    0.05,
    wood,
  );
  activeGroup = scene;

  // Keep the frame at the margin; move garden stones and foliage inward to
  // create a deliberate foreground edge.
  const darkWood = standard(0x403b34);
  beam(
    "left-edge-frame-post",
    [-7.15, -1.88, 1.35],
    [-7.15, 2.65, 1.35],
    0.09,
    darkWood,
  );
  beam(
    "left-edge-frame-crosspiece",
    [-8.0, 2.43, 1.35],
    [-6.25, 2.87, 1.35],
    0.085,
    darkWood,
  );
  const rockMaterial = standard(0x4e5752, 0.98);
  const rockA = mesh(
    new THREE.DodecahedronGeometry(0.8, 1),
    rockMaterial,
    "left-margin-stone",
  );
  rockA.position.set(-1.3, -1.45, -0.9);
  rockA.scale.set(1.35, 0.62, 0.8);
  const rockB = mesh(
    new THREE.DodecahedronGeometry(0.62, 1),
    standard(0x656b62, 0.98),
    "left-margin-stone",
  );
  rockB.position.set(-1.95, -1.55, -0.65);
  rockB.scale.set(1.05, 0.52, 0.84);

  const foliage = [
    standard(0x526554, 0.95),
    standard(0x69745f, 0.95),
    standard(0x485c50, 0.95),
  ];
  // A few restrained upright stems and soft clusters suggest bamboo and garden pine.
  for (let i = 0; i < 4; i += 1) {
    const x = -1.72 + i * 0.24;
    const z = -1.15 + (i % 2) * 0.28;
    const height = 2.25 + (i % 3) * 0.34;
    beam(
      "slender-garden-stem",
      [x, -1.55, z],
      [x + (i % 2 ? 0.08 : -0.05), -1.55 + height, z],
      0.028,
      woodLight,
      5,
    );
    for (let j = 0; j < 3; j += 1) {
      const leaf = mesh(
        new THREE.IcosahedronGeometry(0.34 + (j % 2) * 0.08, 1),
        foliage[(i + j) % foliage.length],
        "muted-garden-foliage",
      );
      leaf.position.set(
        x + (j - 1) * 0.25,
        -0.2 + j * 0.48 + (i % 2) * 0.12,
        z - 0.04,
      );
      leaf.scale.set(1.25, 0.42, 0.68);
    }
  }

  return {
    dispose() {
      group.remove(scene);
      for (const geometry of geometries) geometry.dispose();
      for (const material of materials) material.dispose();
      for (const texture of textures) texture.dispose();
      geometries.clear();
      materials.clear();
      textures.clear();
    },
  };
}
