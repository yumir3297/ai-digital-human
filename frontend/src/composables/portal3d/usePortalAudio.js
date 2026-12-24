/**
 * Original Web Audio API Oriental Pentatonic Entrance & Ambience Synthesizer.
 *
 * Crafted specifically for "灵山入境":
 * - Silk-stringed Guzheng / Guqin plucked tones (D Gong pentatonic: D, E, F#, A, B)
 * - Distant bronze temple chime / singing bowl resonance
 * - Soft low-passed Jiangnan mountain-breeze fifths pad with misty delay hall
 * - Zero external audio assets (100% licensed-build compliant, 0 KB network cost)
 * - Graceful browser autoplay unlock on first pointer/key interaction + clean fade-out disposal
 */

// D Major Pentatonic (宫商角徵羽: D, E, F#, A, B) across serene registers
const SCALE_HZ = Object.freeze({
  D3: 146.83,
  A3: 220.0,
  B3: 246.94,
  D4: 293.66,
  E4: 329.63,
  Fs4: 369.99,
  A4: 440.0,
  B4: 493.88,
  D5: 587.33,
  E5: 659.25,
  Fs5: 739.99,
  A5: 880.0,
});

// Poetic ascending guzheng entrance motif played gently upon opening
const ENTRANCE_PHRASE = [
  { note: "D4", delay: 0.08, gain: 0.22, dur: 2.8 },
  { note: "E4", delay: 0.55, gain: 0.2, dur: 2.6 },
  { note: "Fs4", delay: 1.05, gain: 0.23, dur: 2.9 },
  { note: "A4", delay: 1.62, gain: 0.26, dur: 3.4 },
  { note: "B4", delay: 2.18, gain: 0.2, dur: 3.1 },
  { note: "D5", delay: 2.72, gain: 0.27, dur: 4.2 },
  { note: "A4", delay: 3.45, gain: 0.18, dur: 3.8 },
];

// Meditative looping mountain-pavilion motif phrases
const AMBIENT_POOL = ["D4", "E4", "Fs4", "A4", "B4", "D5", "E5", "Fs5"];
const BASS_POOL = ["D3", "A3", "B3"];

export function createPortalAudioEngine({ reducedMotion = false, onStateChange } = {}) {
  let ctx = null;
  let masterGain = null;
  let wetInput = null;
  let padGain = null;
  let padOscs = [];
  let phraseTimers = [];
  let ambientTimer = null;
  let bellTimer = null;

  let enabled = !reducedMotion; // user preference: graceful music on unless reduced-motion or muted
  let playing = false;
  let waitingGesture = false;
  let disposed = false;
  let playedEntrance = false;
  let phraseCursor = 0;

  function emitState() {
    onStateChange?.({
      enabled,
      playing,
      waitingGesture,
    });
  }

  function clearTimers() {
    for (const id of phraseTimers) window.clearTimeout(id);
    phraseTimers = [];
    if (ambientTimer !== null) {
      window.clearTimeout(ambientTimer);
      ambientTimer = null;
    }
    if (bellTimer !== null) {
      window.clearTimeout(bellTimer);
      bellTimer = null;
    }
  }

  function ensureContext() {
    if (ctx) return ctx;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;

    ctx = new AudioCtx();

    masterGain = ctx.createGain();
    masterGain.gain.setValueAtTime(0.0001, ctx.currentTime);
    masterGain.connect(ctx.destination);

    // Misty Jiangnan pavilion stereo-like dual feedback delay reverb
    wetInput = ctx.createGain();
    wetInput.gain.value = 0.72;

    const delayA = ctx.createDelay(1.5);
    delayA.delayTime.value = 0.38;
    const delayB = ctx.createDelay(1.5);
    delayB.delayTime.value = 0.61;

    const dampA = ctx.createBiquadFilter();
    dampA.type = "lowpass";
    dampA.frequency.value = 1650;

    const dampB = ctx.createBiquadFilter();
    dampB.type = "lowpass";
    dampB.frequency.value = 1350;

    const fbA = ctx.createGain();
    fbA.gain.value = 0.38;
    const fbB = ctx.createGain();
    fbB.gain.value = 0.34;

    const wetOut = ctx.createGain();
    wetOut.gain.value = 0.42;

    wetInput.connect(delayA);
    delayA.connect(dampA);
    dampA.connect(fbA);
    fbA.connect(delayB);
    delayB.connect(dampB);
    dampB.connect(fbB);
    fbB.connect(delayA);

    dampA.connect(wetOut);
    dampB.connect(wetOut);
    wetOut.connect(masterGain);

    // Warm ultra-soft breathing drone pad (D3 + A3 open fifth)
    padGain = ctx.createGain();
    padGain.gain.value = 0.042;
    const padFilter = ctx.createBiquadFilter();
    padFilter.type = "lowpass";
    padFilter.frequency.value = 460;
    padGain.connect(padFilter);
    padFilter.connect(masterGain);

    padOscs = [SCALE_HZ.D3, SCALE_HZ.A3].map((freq, idx) => {
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.value = freq;
      const g = ctx.createGain();
      g.gain.value = idx === 0 ? 0.62 : 0.38;
      osc.connect(g);
      g.connect(padGain);
      osc.start();
      return osc;
    });

    return ctx;
  }

  /**
   * Plucks a silk-stringed Guzheng-inspired note using dual detuned harmonics
   * shaped through a decaying low-pass filter (bright silk attack -> warm wooden body).
   */
  function pluckGuzheng(freq, { gain = 0.2, duration = 3.0 } = {}) {
    if (!ctx || !masterGain || !playing || disposed) return;
    const now = ctx.currentTime;

    const bodyFilter = ctx.createBiquadFilter();
    bodyFilter.type = "lowpass";
    bodyFilter.Q.value = 1.4;
    bodyFilter.frequency.setValueAtTime(Math.min(freq * 6.5, 4200), now);
    bodyFilter.frequency.exponentialRampToValueAtTime(Math.max(freq * 1.45, 320), now + duration * 0.72);

    const env = ctx.createGain();
    env.gain.setValueAtTime(0.0001, now);
    env.gain.linearRampToValueAtTime(gain, now + 0.018);
    env.gain.exponentialRampToValueAtTime(gain * 0.32, now + 0.45);
    env.gain.exponentialRampToValueAtTime(0.0001, now + duration);

    const osc1 = ctx.createOscillator();
    osc1.type = "triangle";
    osc1.frequency.setValueAtTime(freq, now);

    const osc2 = ctx.createOscillator();
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(freq * 2.002, now); // gentle silk overtone
    const overtoneGain = ctx.createGain();
    overtoneGain.gain.setValueAtTime(0.28, now);
    overtoneGain.gain.exponentialRampToValueAtTime(0.02, now + 0.55);

    osc1.connect(bodyFilter);
    osc2.connect(overtoneGain);
    overtoneGain.connect(bodyFilter);
    bodyFilter.connect(env);
    env.connect(masterGain);
    env.connect(wetInput);

    osc1.start(now);
    osc2.start(now);
    osc1.stop(now + duration + 0.06);
    osc2.stop(now + duration + 0.06);
  }

  /**
   * Plays a soft distant Jiangnan temple bronze bell chime (祥符禅寺晨钟意象).
   */
  function strikeTempleBell(freq = SCALE_HZ.D4 * 0.5) {
    if (!ctx || !masterGain || !playing || disposed) return;
    const now = ctx.currentTime;
    const dur = 6.2;

    const partials = [
      { ratio: 1.0, amp: 0.09, decay: dur },
      { ratio: 2.01, amp: 0.045, decay: dur * 0.72 },
      { ratio: 2.98, amp: 0.02, decay: dur * 0.45 },
    ];

    for (const p of partials) {
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq * p.ratio, now);

      const g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, now);
      g.gain.linearRampToValueAtTime(p.amp, now + 0.04);
      g.gain.exponentialRampToValueAtTime(0.0001, now + p.decay);

      osc.connect(g);
      g.connect(masterGain);
      g.connect(wetInput);

      osc.start(now);
      osc.stop(now + p.decay + 0.08);
    }
  }

  function scheduleAmbientLoop() {
    if (!playing || disposed) return;
    const intervalMs = 1550 + Math.floor(Math.random() * 1450);
    ambientTimer = window.setTimeout(() => {
      if (!playing || disposed) return;
      // Gentle stepwise pentatonic wandering with occasional warm bass anchor
      const step = Math.random() > 0.45 ? 1 : -1;
      phraseCursor = (phraseCursor + step + AMBIENT_POOL.length) % AMBIENT_POOL.length;
      const noteName = AMBIENT_POOL[phraseCursor];
      pluckGuzheng(SCALE_HZ[noteName], {
        gain: 0.14 + Math.random() * 0.07,
        duration: 2.8 + Math.random() * 1.4,
      });

      if (Math.random() > 0.68) {
        const bassNote = BASS_POOL[Math.floor(Math.random() * BASS_POOL.length)];
        pluckGuzheng(SCALE_HZ[bassNote], { gain: 0.13, duration: 4.0 });
      }
      scheduleAmbientLoop();
    }, intervalMs);
  }

  function scheduleBellLoop() {
    if (!playing || disposed) return;
    bellTimer = window.setTimeout(() => {
      if (!playing || disposed) return;
      strikeTempleBell(Math.random() > 0.5 ? SCALE_HZ.D3 : SCALE_HZ.A3 * 0.5);
      scheduleBellLoop();
    }, 10500 + Math.floor(Math.random() * 4500));
  }

  function startPlayback() {
    if (!ctx || !masterGain || disposed) return;
    playing = true;
    waitingGesture = false;
    const now = ctx.currentTime;
    masterGain.gain.cancelScheduledValues(now);
    masterGain.gain.setValueAtTime(Math.max(masterGain.gain.value, 0.0001), now);
    masterGain.gain.linearRampToValueAtTime(0.46, now + 0.9);
    emitState();

    clearTimers();
    if (!playedEntrance) {
      playedEntrance = true;
      strikeTempleBell(SCALE_HZ.D3);
      for (const item of ENTRANCE_PHRASE) {
        const id = window.setTimeout(() => {
          if (!playing || disposed) return;
          pluckGuzheng(SCALE_HZ[item.note], { gain: item.gain, duration: item.dur });
        }, Math.round(item.delay * 1000));
        phraseTimers.push(id);
      }
      ambientTimer = window.setTimeout(() => {
        scheduleAmbientLoop();
      }, 4200);
    } else {
      scheduleAmbientLoop();
    }
    scheduleBellLoop();
  }

  async function tryUnlockAndPlay() {
    if (!enabled || disposed || playing) return false;
    const audioCtx = ensureContext();
    if (!audioCtx) return false;

    try {
      if (audioCtx.state === "suspended") {
        await audioCtx.resume();
      }
      if (audioCtx.state === "running" && enabled && !disposed) {
        startPlayback();
        return true;
      }
    } catch {
      // Browser autoplay policy blocked before user gesture.
    }
    waitingGesture = true;
    emitState();
    return false;
  }

  function pause({ fadeMs = 240 } = {}) {
    clearTimers();
    playing = false;
    if (ctx && masterGain && ctx.state === "running") {
      const now = ctx.currentTime;
      masterGain.gain.cancelScheduledValues(now);
      masterGain.gain.setValueAtTime(Math.max(masterGain.gain.value, 0.0001), now);
      masterGain.gain.linearRampToValueAtTime(0.0001, now + fadeMs / 1000);
    }
    emitState();
  }

  async function toggle() {
    if (enabled && (playing || !waitingGesture)) {
      enabled = false;
      waitingGesture = false;
      pause({ fadeMs: 220 });
      return false;
    }
    enabled = true;
    waitingGesture = false;
    return tryUnlockAndPlay();
  }

  function handleVisibilityChange() {
    if (document.hidden) {
      if (playing) pause({ fadeMs: 180 });
    } else if (enabled && !disposed) {
      void tryUnlockAndPlay();
    }
  }

  function handleFirstGesture(event) {
    // Avoid racing with an explicit click on the music toggle button itself
    if (event?.target?.closest?.(".music-toggle")) return;
    if (enabled && !playing && !disposed) {
      void tryUnlockAndPlay();
    }
  }

  function attachListeners() {
    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("pointerdown", handleFirstGesture, { passive: true });
    window.addEventListener("keydown", handleFirstGesture, { passive: true });
  }

  function detachListeners() {
    document.removeEventListener("visibilitychange", handleVisibilityChange);
    window.removeEventListener("pointerdown", handleFirstGesture);
    window.removeEventListener("keydown", handleFirstGesture);
  }

  function start() {
    if (disposed) return;
    attachListeners();
    if (enabled) {
      void tryUnlockAndPlay();
    } else {
      emitState();
    }
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    detachListeners();
    clearTimers();
    playing = false;
    waitingGesture = false;
    if (ctx && masterGain) {
      try {
        const now = ctx.currentTime;
        masterGain.gain.cancelScheduledValues(now);
        masterGain.gain.linearRampToValueAtTime(0.0001, now + 0.14);
      } catch {
        // Ignore fade errors on already-closed context.
      }
      const closingCtx = ctx;
      ctx = null;
      window.setTimeout(() => {
        for (const osc of padOscs) {
          try { osc.stop(); } catch {}
        }
        padOscs = [];
        closingCtx.close().catch(() => {});
      }, 180);
    }
  }

  return {
    start,
    toggle,
    pause,
    tryUnlockAndPlay,
    dispose,
    getState: () => ({ enabled, playing, waitingGesture }),
  };
}
