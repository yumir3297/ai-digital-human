import * as THREE from "three";

export function createCourtyard(group) {
  const scene = new THREE.Group();
  scene.name = "courtyard-ground";
  group.add(scene);

  const geometries = new Set();
  const materials = new Set();
  const textures = new Set();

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

  // Composite the moving silhouette over the paving in the photo.
  const receiver = new THREE.Mesh(
    ownGeometry(new THREE.PlaneGeometry(9, 7)),
    ownMaterial(new THREE.ShadowMaterial({ color: 0x292d27, opacity: 0.29, depthWrite: false })),
  );
  receiver.rotation.x = -Math.PI / 2;
  receiver.position.set(0, -1.905, -1.5);
  receiver.receiveShadow = true;
  receiver.renderOrder = 1;
  scene.add(receiver);

  // The CSS garden image remains available when 2D canvas is unsupported.
  // In that case the stage still works, just without its optional contact shadow.
  try {
    const canvas = document.createElement("canvas");
    canvas.width = 256;
    canvas.height = 256;
    const context = canvas.getContext("2d");
    if (context) {
      const gradient = context.createRadialGradient(128, 128, 12, 128, 128, 126);
      gradient.addColorStop(0, "rgba(36, 34, 29, 0.54)");
      gradient.addColorStop(0.35, "rgba(43, 41, 34, 0.29)");
      gradient.addColorStop(0.72, "rgba(58, 53, 45, 0.055)");
      gradient.addColorStop(1, "rgba(58, 53, 45, 0)");
      context.fillStyle = gradient;
      context.fillRect(0, 0, 256, 256);

      const texture = ownTexture(new THREE.CanvasTexture(canvas));
      texture.colorSpace = THREE.SRGBColorSpace;
      texture.wrapS = THREE.ClampToEdgeWrapping;
      texture.wrapT = THREE.ClampToEdgeWrapping;
      texture.anisotropy = 4;

      const createShadow = (name, width, depth, x, z, opacity = 1, rotationZ = 0) => {
        const material = ownMaterial(new THREE.MeshBasicMaterial({
          map: texture,
          transparent: true,
          depthWrite: false,
          toneMapped: false,
          side: THREE.DoubleSide,
          opacity,
        }));
        const shadow = new THREE.Mesh(
          ownGeometry(new THREE.PlaneGeometry(width, depth)),
          material,
        );
        shadow.name = name;
        shadow.rotation.set(-Math.PI / 2, 0, rotationZ);
        shadow.position.set(x, -1.9, z);
        shadow.renderOrder = 2;
        shadow.castShadow = false;
        shadow.receiveShadow = false;
        scene.add(shadow);
      };

      createShadow("soft-foot-shadow", 1.62, 1.04, 0.18, -0.16, 0.72, 0.24);
      for (const x of [-0.16, 0.16]) {
        createShadow("close-contact-shadow", 0.40, 0.38, x, 0.06);
      }
    }
  } catch {
    // Keep the courtyard stage usable if canvas creation or its 2D context fails.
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
