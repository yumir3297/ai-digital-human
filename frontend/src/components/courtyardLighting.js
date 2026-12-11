import * as THREE from 'three';

const originalMaterialValues = new WeakMap();
const materialTuning = {
  SKIN: {
    toony: 0.7,
    shiftMin: -0.16,
    shiftMax: 0.07,
    matcap: 0.55,
    rim: 0.45,
    emissive: 0.7,
  },
  HAIR: {
    toony: 0.58,
    shiftMin: -0.08,
    shiftMax: 0.08,
    matcap: 0.12,
    rim: 0.25,
    emissive: 0.12,
  },
  CLOTH: {
    toony: 0.84,
    shiftMin: -0.08,
    shiftMax: 0.08,
    matcap: 1,
    rim: 0.4,
    emissive: 0.7,
  },
};

export function addCourtyardLights(scene) {
  const hemisphere = new THREE.HemisphereLight(0xe8f1ec, 0x827b6a, 0.69);
  scene.add(hemisphere);

  // A warm, distinctly left-front key with broad hemispheric and frontal fill.
  const key = new THREE.DirectionalLight(0xfff0dc, 1.75);
  key.target.position.y = -0.8;
  key.position.set(-3.7, 7, 4.2);
  key.castShadow = true;
  key.shadow.mapSize.set(512, 512);
  key.shadow.camera.left = -3.5;
  key.shadow.camera.right = 3.5;
  key.shadow.camera.top = 3.5;
  key.shadow.camera.bottom = -3.5;
  key.shadow.camera.near = 2;
  key.shadow.camera.far = 16;
  key.shadow.normalBias = 0.015;
  key.shadow.radius = 2.8;
  scene.add(key.target);
  scene.add(key);

  const fill = new THREE.DirectionalLight(0xe0ebf1, 0.22);
  fill.position.set(3.2, 2.6, 4.5);
  scene.add(fill);

  const rim = new THREE.DirectionalLight(0xd6e0e5, 0.07);
  rim.position.set(2.5, 3.5, -4);
  scene.add(rim);
  return () => key.shadow.dispose();
}

export function tuneCourtyardMaterials(vrm, enabled) {
  for (const material of vrm?.materials ?? []) {
    if (!material?.isMToonMaterial) continue;

    const original = originalMaterialValues.get(material);
    if (!enabled) {
      if (!original) continue;
      if (original.shadingToonyFactor !== undefined) {
        material.shadingToonyFactor = original.shadingToonyFactor;
      }
      if (original.shadingShiftFactor !== undefined) {
        material.shadingShiftFactor = original.shadingShiftFactor;
      }
      if (original.matcapFactor) material.matcapFactor.copy(original.matcapFactor);
      if (original.shadeColorFactor) {
        material.shadeColorFactor.copy(original.shadeColorFactor);
      }
      if (original.emissive) material.emissive.copy(original.emissive);
      if (original.parametricRimColorFactor) {
        material.parametricRimColorFactor.copy(original.parametricRimColorFactor);
      }
      continue;
    }

    const name = material.name?.toUpperCase() ?? '';
    if (/EYE|BROW|EYELASH|EYELINE|LIP|MOUTH/.test(name)) continue;

    const category = /HAIR/.test(name)
      ? 'HAIR'
      : /CLOTH/.test(name)
        ? 'CLOTH'
        : /SKIN/.test(name)
          ? 'SKIN'
          : null;
    if (!category) continue;

    const values = original ?? {
      shadingToonyFactor: material.shadingToonyFactor,
      shadingShiftFactor: material.shadingShiftFactor,
      matcapFactor: material.matcapFactor.clone(),
      shadeColorFactor: material.shadeColorFactor?.clone(),
      emissive: material.emissive?.clone(),
      parametricRimColorFactor: material.parametricRimColorFactor?.clone(),
    };
    if (!original) originalMaterialValues.set(material, values);

    const tuning = materialTuning[category];

    if (typeof values.shadingToonyFactor === 'number') {
      material.shadingToonyFactor = Math.min(values.shadingToonyFactor, tuning.toony);
    }
    if (typeof values.shadingShiftFactor === 'number') {
      material.shadingShiftFactor = THREE.MathUtils.clamp(
        values.shadingShiftFactor,
        tuning.shiftMin,
        tuning.shiftMax,
      );
    }
    if (values.matcapFactor) {
      material.matcapFactor.copy(values.matcapFactor).multiplyScalar(tuning.matcap);
    }
    if (values.shadeColorFactor && category === 'SKIN') {
      const softWarmShade = new THREE.Color(0xeed4c2);
      material.shadeColorFactor.copy(values.shadeColorFactor).lerp(softWarmShade, 0.12);
    }
    if (values.emissive) {
      material.emissive.copy(values.emissive).multiplyScalar(tuning.emissive);
    }
    if (values.parametricRimColorFactor) {
      material.parametricRimColorFactor
        .copy(values.parametricRimColorFactor)
        .multiplyScalar(tuning.rim);
    }
  }
}
