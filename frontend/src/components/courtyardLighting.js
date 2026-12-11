import * as THREE from 'three';

const originalMaterialValues = new WeakMap();

export function addCourtyardLights(scene) {
  const hemisphere = new THREE.HemisphereLight(0xe4eaf0, 0x77766f, 0.68);
  scene.add(hemisphere);

  const key = new THREE.DirectionalLight(0xfff0df, 1.28);
  key.position.set(-1.5, 4, 6);
  scene.add(key);

  const rim = new THREE.DirectionalLight(0xc5ddff, 0.2);
  rim.position.set(3, 3, -4);
  scene.add(rim);
}

export function tuneCourtyardMaterials(vrm, enabled) {
  for (const material of vrm?.materials ?? []) {
    if (!material?.isMToonMaterial) continue;

    const original = originalMaterialValues.get(material);
    if (!enabled) {
      if (!original) continue;
      material.shadingToonyFactor = original.shadingToonyFactor;
      material.shadingShiftFactor = original.shadingShiftFactor;
      material.matcapFactor.copy(original.matcapFactor);
      continue;
    }

    const name = material.name?.toUpperCase() ?? '';
    if (/EYE|LIP|MOUTH/.test(name)) continue;

    const tuning = /HAIR/.test(name)
      ? [0.84, -0.02, 0.62]
      : /CLOTH/.test(name)
        ? [0.64, 0.02, 1]
        : /FACE/.test(name)
          ? [0.72, 0.35, 0.9]
          : /BODY/.test(name)
            ? [0.78, 0.1, 0.9]
            : /SKIN/.test(name)
              ? [0.76, 0.18, 0.9]
              : null;
    if (!tuning) continue;

    const values = original ?? {
      shadingToonyFactor: material.shadingToonyFactor,
      shadingShiftFactor: material.shadingShiftFactor,
      matcapFactor: material.matcapFactor.clone(),
    };
    if (!original) originalMaterialValues.set(material, values);

    if (typeof values.shadingToonyFactor === 'number') material.shadingToonyFactor = tuning[0];
    if (typeof values.shadingShiftFactor === 'number') material.shadingShiftFactor = tuning[1];
    material.matcapFactor.copy(values.matcapFactor).multiplyScalar(tuning[2]);
  }
}
