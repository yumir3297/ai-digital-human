/**
 * VRMA (.vrma) bone sampling for the shared Mixamo/VRMA playback pipeline.
 *
 * The official @pixiv/three-vrm-animation loader already organises tracks by
 * normalized VRM bone name; this module converts them into the
 * `{ bone, times, values }` samples that ThreeAvatar.vue replays together
 * with Mixamo clips.
 *
 * Kept as a standalone module so Node-based runtime tests can exercise the
 * exact same code path as the browser component, without a WebGL context.
 */

function getActionBone(parts, name) {
  return parts?.__vrm?.humanoid?.getNormalizedBoneNode(name) || null;
}

/**
 * Build bone samples from a parsed VRMAnimation.
 *
 * VRM 0.x normalized T-pose faces -Z while VRM 1.0 faces +Z; for VRM 0.x
 * models the x/z components (even indices) of every quaternion are negated,
 * matching the official createVRMAnimationHumanoidTracks recipe.
 *
 * Only humanoid rotation tracks are sampled. Expression and gaze (lookAt)
 * channels live outside the VRMA humanoid section and are never touched here;
 * whether lip-sync, blinking and gaze keep running during playback is
 * end-to-end unverified.
 */
export function createVrmaSamples(parts, vrma) {
  const isVrm0 = parts?.__vrm?.meta?.metaVersion === "0";
  const samples = [];
  vrma.humanoidTracks?.rotation?.forEach((track, boneName) => {
    const bone = getActionBone(parts, boneName);
    if (!bone) return;
    const values = isVrm0
      ? track.values.map((value, index) => (index % 2 === 0 ? -value : value))
      : track.values;
    samples.push({ bone, times: track.times, values });
  });
  return samples;
}

/**
 * Mood-only VRMA preset expression channels. These six names are the only
 * expression tracks the runtime may replay. Mouth aperture shapes (aa/ih/ee/
 * oh/ou), blink/blinkLeft/blinkRight and lookAt/lookUp/lookDown/lookLeft/
 * lookRight live in the same VRMA sections but are deliberately excluded so a
 * downloaded clip can never freeze live lip-sync, blinking or gaze.
 */
export const VRMA_EXPRESSION_CHANNELS = Object.freeze([
  "happy", "angry", "sad", "relaxed", "surprised", "neutral",
]);

/**
 * Extract preset expression tracks as `{ name, times, values }` samples.
 *
 * Only VRMA *preset* tracks whose name is in `allowedNames` survive: custom
 * tracks address per-model blend-shape clips and are ignored, and the lookAt
 * track is never sampled (the avatar keeps its own live gaze target).
 * Returns [] when the clip carries no usable expression animation.
 */
export function createVrmaExpressionSamples(vrma, allowedNames = VRMA_EXPRESSION_CHANNELS) {
  const allowed = new Set(allowedNames);
  const samples = [];
  vrma?.expressionTracks?.preset?.forEach((track, name) => {
    if (!allowed.has(name)) return;
    if (!track?.times?.length || !track?.values?.length) return;
    samples.push({ name, times: track.times, values: track.values });
  });
  return samples;
}

/**
 * Sample all expression samples at `timeSeconds` (linear interpolation,
 * clamped outside the track range). Returns `{ [name]: weight }`.
 */
export function sampleExpressionWeights(samples, timeSeconds) {
  const weights = {};
  samples.forEach(({ name, times, values }) => {
    const time = Math.max(0, Number(timeSeconds) || 0);
    const last = times.length - 1;
    if (time <= times[0]) {
      weights[name] = values[0];
      return;
    }
    if (time >= times[last]) {
      weights[name] = values[last];
      return;
    }
    let low = 0;
    let high = last;
    while (low < high - 1) {
      const middle = (low + high) >>> 1;
      if (times[middle] <= time) low = middle;
      else high = middle;
    }
    const span = times[high] - times[low];
    const local = span > 1e-6 ? (time - times[low]) / span : 0;
    weights[name] = values[low] + (values[high] - values[low]) * local;
  });
  return weights;
}
