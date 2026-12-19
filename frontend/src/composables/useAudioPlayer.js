import { ref } from "vue";
import { createAdaptiveAudioBuffer } from "../utils/adaptiveAudioBuffer.js";

let sharedAudioPlayer = null;

function normalizePlaybackRate(value) {
  const rate = Number(value) || 1;
  return Math.min(Math.max(rate, 0.8), 1.5);
}

function normalizeVolume(value) {
  const volume = Number(value);
  if (!Number.isFinite(volume)) return 0.8;
  return Math.min(Math.max(volume, 0), 1);
}

export function useAudioPlayer() {
  if (sharedAudioPlayer) return sharedAudioPlayer;

  const isPlaying = ref(false);
  const playbackActive = ref(false);
  const queue = ref([]);
  const mouthEnergy = ref(0);
  const mouthAnalysisActive = ref(false);
  const isPCMStreaming = ref(false);
  const activePlayback = ref(null);

  let audioContext = null;
  let currentSource = null;
  let currentUtterance = null;
  let currentUtteranceFinish = null;
  let stopGeneration = 0;
  let playbackSessionSequence = 0;
  let playbackSession = null;
  let analyserNode = null;
  let analysisSinkNode = null;
  let analyserData = null;
  let mouthRaf = null;
  let lastMouth = 0;
  let bufferContextCleanup = null;
  let pcmContextCleanup = null;
  let pcmStateTimer = null;
  let pcmOptions = null;
  const boundContexts = new WeakSet();
  const contextStateListeners = new Set();

  const checkSupported = typeof window !== "undefined" && typeof window.AudioContext !== "undefined";
  const isSupported = ref(checkSupported);
  const speechSynthSupported = typeof window !== "undefined" && typeof window.speechSynthesis !== "undefined";

  function notifyContextStateChange() {
    for (const listener of [...contextStateListeners]) {
      try { listener(); } catch {}
    }
  }

  function bindContextState(ctx) {
    if (!ctx || boundContexts.has(ctx)) return;
    boundContexts.add(ctx);
    if (typeof ctx.addEventListener === "function") {
      ctx.addEventListener("statechange", notifyContextStateChange);
    } else {
      ctx.onstatechange = notifyContextStateChange;
    }
  }

  function addContextStateListener(listener) {
    contextStateListeners.add(listener);
    return () => contextStateListeners.delete(listener);
  }

  function setPlaybackActive(active, playbackOptions) {
    const next = active === true;
    if (playbackActive.value === next) return;
    playbackActive.value = next;
    if (typeof playbackOptions?.onPlaybackActiveChange === "function") {
      try { playbackOptions.onPlaybackActiveChange(next); } catch {}
    }
  }

  function ensureContext() {
    if (!audioContext && checkSupported) {
      try { audioContext = new AudioContext(); } catch { isSupported.value = false; }
    }
    if (audioContext) bindContextState(audioContext);
    return audioContext;
  }

  async function unlock() {
    const ctx = ensureContext();
    if (!ctx) return false;
    if (ctx.state === "suspended") {
      try { await ctx.resume(); } catch { return false; }
    }
    return ctx.state === "running";
  }

  function ensureAnalyser() {
    const ctx = ensureContext();
    if (!ctx) return null;
    if (!analyserNode) {
      analyserNode = ctx.createAnalyser();
      analyserNode.fftSize = 512;
      analyserNode.smoothingTimeConstant = 0.2;
      analysisSinkNode = ctx.createGain();
      analysisSinkNode.gain.value = 0;
      analyserNode.connect(analysisSinkNode);
      analysisSinkNode.connect(ctx.destination);
      analyserData = new Uint8Array(analyserNode.fftSize);
    }
    return analyserNode;
  }

  function startMouthLoop() {
    stopMouthLoop();
    mouthAnalysisActive.value = true;
    const tick = () => {
      if (!analyserNode || !analyserData) { mouthRaf = requestAnimationFrame(tick); return; }
      analyserNode.getByteTimeDomainData(analyserData);
      let sum = 0;
      for (let i = 0; i < analyserData.length; i++) {
        const v = (analyserData[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / analyserData.length);
      const normalized = Math.min(Math.max((rms - 0.012) / (0.22 - 0.012), 0), 1);
      const raw = normalized > 0 ? Math.pow(normalized, 0.72) : 0;
      const attack = 0.48, decay = 0.14;
      if (raw > lastMouth) lastMouth += (raw - lastMouth) * attack;
      else lastMouth += (raw - lastMouth) * decay;
      if (raw === 0 && lastMouth < 0.018) lastMouth = 0;
      mouthEnergy.value = lastMouth;
      mouthRaf = requestAnimationFrame(tick);
    };
    mouthRaf = requestAnimationFrame(tick);
  }

  function stopMouthLoop() {
    if (mouthRaf) { cancelAnimationFrame(mouthRaf); mouthRaf = null; }
    lastMouth = 0;
    mouthEnergy.value = 0;
    mouthAnalysisActive.value = false;
  }

  async function base64ToAudioBuffer(base64String) {
    const ctx = ensureContext();
    if (!ctx || !base64String) return null;
    try {
      if (ctx.state === "suspended") await ctx.resume();
      const normalized = base64String.includes(",") ? base64String.slice(base64String.indexOf(",") + 1) : base64String;
      const binary = atob(normalized);
      if (!binary.length) return null;
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      return await ctx.decodeAudioData(bytes.buffer.slice(0));
    } catch { return null; }
  }

  async function playAudioBuffer(audioBuffer, onProgress, playbackOptions = {}) {
    const ctx = ensureContext();
    if (!ctx || audioBuffer === null) return 0;
    const generation = stopGeneration;
    return new Promise((resolve) => {
      const source = ctx.createBufferSource();
      currentSource = source;
      source.buffer = audioBuffer;
      const playbackRate = normalizePlaybackRate(playbackOptions.rate);
      const volume = normalizeVolume(playbackOptions.volume);
      const gainNode = ctx.createGain();
      source.playbackRate.value = playbackRate;
      gainNode.gain.value = volume;
      source.connect(gainNode);
      gainNode.connect(ctx.destination);

      const analyser = ensureAnalyser();
      if (analyser) source.connect(analyser);

      startMouthLoop();

      const startTime = ctx.currentTime;
      const contentDurationMs = audioBuffer.duration * 1000;
      const playbackDurationMs = (audioBuffer.duration / playbackRate) * 1000;
      let progressTimer = null;
      let started = false;
      let ended = false;
      let scheduledNotified = false;
      let lastElapsedMs = 0;
      let lastProgress = 0;
      let removeContextListener = null;
      const cleanup = () => {
        removeContextListener?.();
        removeContextListener = null;
        if (bufferContextCleanup === cleanup) bufferContextCleanup = null;
      };
      const reportActive = () => {
        if (generation !== stopGeneration || !started || ended) return;
        const audible = ctx.state === "running";
        if (audible) {
          setPlaybackActive(true, playbackOptions);
          if (!scheduledNotified) {
            scheduledNotified = true;
            playbackOptions.onScheduled?.();
          }
        } else {
          setPlaybackActive(false, playbackOptions);
        }
      };
      removeContextListener = addContextStateListener(reportActive);
      bufferContextCleanup = cleanup;
      if (onProgress) {
        progressTimer = setInterval(() => {
          if (generation !== stopGeneration || !started || ended) return;
          if (ctx.state !== "running") return;
          const rawElapsed = Math.max((ctx.currentTime - startTime) * 1000 * playbackRate, 0);
          const elapsed = Math.min(contentDurationMs, Math.max(lastElapsedMs, rawElapsed));
          lastElapsedMs = elapsed;
          const progress = contentDurationMs > 0
            ? Math.max(lastProgress, Math.min(elapsed / contentDurationMs, 1))
            : 1;
          lastProgress = progress;
          onProgress(progress, elapsed, contentDurationMs);
        }, 30);
      }
      source.onended = () => {
        if (currentSource === source) currentSource = null;
        source.disconnect();
        gainNode.disconnect();
        ended = true;
        cleanup();
        if (generation === stopGeneration) {
          setPlaybackActive(false, playbackOptions);
          stopMouthLoop();
        }
        if (progressTimer) {
          clearInterval(progressTimer);
          progressTimer = null;
          if (generation === stopGeneration) {
            lastProgress = 1;
            lastElapsedMs = contentDurationMs;
            onProgress?.(1, contentDurationMs, contentDurationMs);
          }
        }
        resolve(playbackDurationMs);
      };
      source.start(0);
      started = true;
      reportActive();
    });
  }

  function getChineseVoice() {
    const voices = window.speechSynthesis.getVoices();
    return voices.find((v) => v.lang.toLowerCase().startsWith("zh")) || null;
  }

  async function waitForChineseVoice(timeoutMs = 600) {
    const existing = getChineseVoice();
    if (existing) return existing;
    return new Promise((resolve) => {
      let settled = false;
      const finish = () => { if (settled) return; settled = true; window.speechSynthesis.removeEventListener("voiceschanged", handleVoicesChanged); resolve(getChineseVoice()); };
      const handleVoicesChanged = () => finish();
      window.speechSynthesis.addEventListener("voiceschanged", handleVoicesChanged);
      window.setTimeout(finish, timeoutMs);
    });
  }

  function generateFrontendVisemeTimeline(text, totalDurationMs) {
    const chars = [...text];
    if (!chars.length || !totalDurationMs) return [];
    const charDuration = totalDurationMs / chars.length;
    const timeline = [];
    for (let i = 0; i < chars.length; i++) {
      const start = i * charDuration;
      const end = (i + 1) * charDuration;
      const ch = chars[i];
      const isPunct = /[，。！？、；：""''（）《》【】\s,\.!\?;:'"()\[\]{}]/.test(ch);
      const isOpen = /[啊哦呃衣乌鱼阿喔鹅依呜吁āáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜ]/.test(ch);
      if (isPunct) {
        timeline.push({ start, end, value: 0.02, form: 0.05 });
      } else if (isOpen) {
        timeline.push({ start, end, value: 0.75, form: 0.4 });
      } else {
        timeline.push({ start, end, value: 0.25, form: 0.12 });
      }
    }
    return timeline;
  }

  async function playSpeechSynthesis(text, durationMs, onProgress, playbackOptions = {}) {
    if (!speechSynthSupported) return 0;
    const generation = stopGeneration;
    return new Promise((resolve) => {
      if (currentUtterance) window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = "zh-CN";
      utterance.rate = normalizePlaybackRate(playbackOptions.rate);
      utterance.pitch = 1.1;
      utterance.volume = normalizeVolume(playbackOptions.volume);
      const startedAt = Date.now();
      const playbackRate = normalizePlaybackRate(playbackOptions.rate);
      const contentDuration = Math.max(durationMs || text.length * 180, 800);
      const visemeTimeline = generateFrontendVisemeTimeline(text, contentDuration);
      let progressTimer = null;
      let settled = false;
      let speechPlaying = false;
      let speechStartedAt = 0;
      let speechAccumulatedMs = 0;
      let lastProgress = 0;
      let lastElapsedMs = 0;
      const playedWallMs = () => speechAccumulatedMs
        + (speechPlaying ? Math.max(Date.now() - speechStartedAt, 0) : 0);
      const stopProgressTimer = () => {
        if (progressTimer) { clearInterval(progressTimer); progressTimer = null; }
      };
      const reportProgress = (p, forcedElapsedMs) => {
        if (generation !== stopGeneration || settled) return;
        const boundedProgress = Math.min(Math.max(Number(p) || 0, 0), 1);
        const rawElapsed = forcedElapsedMs != null
          ? forcedElapsedMs
          : Math.min(playedWallMs() * playbackRate, contentDuration);
        const elapsedContentMs = Math.min(contentDuration, Math.max(lastElapsedMs, rawElapsed));
        const progress = Math.max(lastProgress, boundedProgress);
        lastElapsedMs = elapsedContentMs;
        lastProgress = progress;
        onProgress?.(progress, elapsedContentMs, contentDuration, visemeTimeline);
      };
      const startProgressTimer = () => {
        if (progressTimer || settled) return;
        progressTimer = setInterval(() => reportProgress(Math.min(playedWallMs() * playbackRate / contentDuration, 1)), 50);
      };
      const finish = (d) => {
        if (settled) return;
        stopProgressTimer();
        if (generation === stopGeneration) {
          speechPlaying = false;
          setPlaybackActive(false, playbackOptions);
          stopMouthLoop();
          reportProgress(1, contentDuration);
        }
        settled = true;
        if (currentUtterance === utterance) currentUtterance = null;
        if (currentUtteranceFinish === finish) currentUtteranceFinish = null;
        resolve(d);
      };
      utterance.onstart = () => {
        if (generation !== stopGeneration || settled) return;
        speechAccumulatedMs = 0;
        speechStartedAt = Date.now();
        speechPlaying = true;
        if (window.speechSynthesis?.paused === true) {
          speechPlaying = false;
          speechAccumulatedMs = 0;
          setPlaybackActive(false, playbackOptions);
        } else {
          setPlaybackActive(true, playbackOptions);
          startProgressTimer();
        }
        reportProgress(0, 0);
      };
      utterance.onpause = () => {
        if (generation !== stopGeneration || settled) return;
        if (speechPlaying) {
          speechAccumulatedMs += Math.max(Date.now() - speechStartedAt, 0);
          speechPlaying = false;
        }
        stopProgressTimer();
        setPlaybackActive(false, playbackOptions);
      };
      utterance.onresume = () => {
        if (generation !== stopGeneration || settled) return;
        if (speechPlaying || window.speechSynthesis?.paused === true) return;
        speechStartedAt = Date.now();
        speechPlaying = true;
        setPlaybackActive(true, playbackOptions);
        startProgressTimer();
      };
      utterance.onboundary = (e) => { if (generation === stopGeneration && !settled && text.length > 0 && Number.isFinite(e.charIndex)) reportProgress(e.charIndex / text.length); };
      utterance.onend = () => finish(Date.now() - startedAt);
      utterance.onerror = () => finish(0);
      waitForChineseVoice().then((zhVoice) => { if (generation !== stopGeneration) { finish(0); return; } if (zhVoice) utterance.voice = zhVoice; currentUtterance = utterance; currentUtteranceFinish = finish; window.speechSynthesis.speak(utterance); });
    });
  }

  function claimPlayback(owner, onStopped) {
    if (playbackSession) stop(playbackSession.id, "replaced");
    else if (isPlaying.value || isPCMStreaming.value) stop();
    const session = { id: ++playbackSessionSequence, owner, onStopped };
    playbackSession = session;
    activePlayback.value = { id: session.id, owner: session.owner };
    return { id: session.id, owner: session.owner };
  }

  function isCurrentPlaybackSession(sessionId) {
    return sessionId == null || playbackSession?.id === sessionId;
  }

  async function enqueue(base64, durationMs = 800, onEnded, text = "", onProgress, playbackOptions = {}) {
    if (!isCurrentPlaybackSession(playbackOptions.sessionId)) return false;
    queue.value.push({ base64, durationMs, onEnded, text, onProgress, playbackOptions });
    if (!isPlaying.value) await flush();
    return true;
  }

  async function flush() {
    if (isPlaying.value) return;
    isPlaying.value = true;
    const generation = stopGeneration;
    while (queue.value.length > 0) {
      if (generation !== stopGeneration) break;
      const current = queue.value.shift();
      if (!isCurrentPlaybackSession(current.playbackOptions?.sessionId)) continue;
      const audioBuffer = await base64ToAudioBuffer(current.base64);
      if (generation !== stopGeneration) break;
      let mode = "silent";
      let playedDuration = 0;
      if (audioBuffer) {
        mode = "audio";
        current.playbackOptions?.onMode?.("audio");
        playedDuration = await playAudioBuffer(audioBuffer, current.onProgress, current.playbackOptions);
      } else if (
        current.text
        && speechSynthSupported
        && current.playbackOptions?.allowBrowserSpeech === true
      ) {
        mode = "browser";
        current.playbackOptions?.onMode?.("browser");
        playedDuration = await playSpeechSynthesis(current.text, current.durationMs, current.onProgress, current.playbackOptions);
      } else {
        current.playbackOptions?.onMode?.("silent");
        current.onProgress?.(0, 0, current.durationMs);
        // Invalid or missing audio must not imitate playback or delay the answer.
        current.onProgress?.(1, current.durationMs, current.durationMs);
      }
      if (generation === stopGeneration) {
        try { current.playbackOptions?.onOutcome?.({ outcome: playedDuration > 0 ? "completed" : "unavailable", mode }); } catch { /* outcome observers must not strand playback */ }
        if (current.onEnded) current.onEnded();
      }
    }
    if (generation === stopGeneration) {
      isPlaying.value = false;
      setPlaybackActive(false);
      stopMouthLoop();
    }
  }

  function stop(sessionId = null, reason = "stopped") {
    if (sessionId != null && playbackSession?.id !== sessionId) return false;
    const stoppedSession = playbackSession;
    playbackSession = null;
    activePlayback.value = null;
    stopGeneration += 1;
    setPlaybackActive(false);
    stopMouthLoop();
    bufferContextCleanup?.();
    bufferContextCleanup = null;
    if (currentSource) { try { currentSource.stop(); } catch {} currentSource = null; }
    if (currentUtterance) {
      const finishUtterance = currentUtteranceFinish;
      window.speechSynthesis.cancel();
      finishUtterance?.(0);
      currentUtterance = null;
      currentUtteranceFinish = null;
    }
    queue.value = [];
    // 同时停止 PCM 流
    resetPCMStream(true);
    isPlaying.value = false;
    try { stoppedSession?.onStopped?.(reason); } catch {}
    return true;
  }

  // ── PCM 流式播放 ──
  let pcmStream = null;
  let pcmAccumulatedMs = 0;
  let pcmOnProgress = null;
  let pcmOnAudioEnded = null;
  let pcmOnScheduled = null;
  let pcmOnStarted = null;
  let pcmStartedNotified = false;
  let pcmProgressTimer = null;
  let pcmEndTimer = null;
  let pcmTimeline = [];
  let pcmPlaybackRate = 1;
  let pcmVolume = 0.8;
  let pcmRunId = 0;
  let pcmBufferPolicy = null;
  let pcmOnBufferEvent = null;
  let pcmOnUnavailable = null;
  let pcmResumeTimer = null;

  function resetPCMStream(stopSources = false) {
    pcmRunId += 1;
    pcmBufferPolicy = null;
    pcmOnBufferEvent = null;
    pcmOnUnavailable = null;
    if (pcmResumeTimer) { clearTimeout(pcmResumeTimer); pcmResumeTimer = null; }
    if (stopSources && pcmStream?.sources) {
      pcmStream.sources.forEach((source) => { try { source.stop(); } catch {} });
    }
    pcmContextCleanup?.();
    pcmContextCleanup = null;
    if (pcmStateTimer) { clearTimeout(pcmStateTimer); pcmStateTimer = null; }
    pcmStream = null;
    pcmAccumulatedMs = 0;
    pcmOnProgress = null;
    pcmOnAudioEnded = null;
    pcmOnScheduled = null;
    pcmOnStarted = null;
    pcmStartedNotified = false;
    pcmTimeline = [];
    pcmPlaybackRate = 1;
    pcmVolume = 0.8;
    pcmOptions = null;
    isPCMStreaming.value = false;
    setPlaybackActive(false);
    if (pcmProgressTimer) { clearInterval(pcmProgressTimer); pcmProgressTimer = null; }
    if (pcmEndTimer) { clearTimeout(pcmEndTimer); pcmEndTimer = null; }
  }

  function base64PCMToAudioBuffer(base64String, sampleRate = 24000, channels = 1, bits = 16) {
    const ctx = ensureContext();
    if (!ctx || !base64String) return null;
    try {
      const normalized = base64String.includes(",") ? base64String.slice(base64String.indexOf(",") + 1) : base64String;
      const binary = atob(normalized);
      if (!binary.length) return null;
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      const dataView = new DataView(bytes.buffer);
      const bytesPerSample = bits / 8;
      const frameCount = Math.floor(bytes.length / (bytesPerSample * channels));
      if (frameCount <= 0) return null;
      const audioBuffer = ctx.createBuffer(channels, frameCount, sampleRate);

      if (bits === 16) {
        for (let channel = 0; channel < channels; channel++) {
          const channelData = audioBuffer.getChannelData(channel);
          for (let frame = 0; frame < frameCount; frame++) {
            const offset = (frame * channels + channel) * 2;
            channelData[frame] = dataView.getInt16(offset, true) / 32768.0;
          }
        }
      } else if (bits === 8) {
        for (let channel = 0; channel < channels; channel++) {
          const channelData = audioBuffer.getChannelData(channel);
          for (let frame = 0; frame < frameCount; frame++) {
            const offset = frame * channels + channel;
            channelData[frame] = (bytes[offset] - 128) / 128.0;
          }
        }
      } else {
        return null;
      }

      return audioBuffer;
    } catch { return null; }
  }

  function startPCMStream(onProgress, onAudioEnded, onScheduled, options = {}) {
    if (
      onScheduled !== null
      && typeof onScheduled === "object"
      && Object.keys(options).length === 0
    ) {
      options = onScheduled;
      onScheduled = null;
    }
    if (!isCurrentPlaybackSession(options.sessionId)) return false;
    resetPCMStream(true);
    const ctx = ensureContext();
    if (!ctx || ctx.state === "closed") return false;
    pcmBufferPolicy = options.adaptive ? createAdaptiveAudioBuffer() : null;
    pcmPlaybackRate = normalizePlaybackRate(options.rate);
    pcmVolume = normalizeVolume(options.volume);
    pcmOnBufferEvent = options.onBufferEvent || null;
    pcmOnUnavailable = options.onUnavailable || null;
    pcmOnProgress = onProgress;
    pcmOnAudioEnded = onAudioEnded;
    pcmOnScheduled = onScheduled;
    pcmOnStarted = options.onStarted || null;
    pcmStartedNotified = false;
    pcmAccumulatedMs = 0;
    pcmOptions = options;
    // Opening the PCM stream is only a request to play. isPlaying becomes true
    // once a decoded chunk is actually scheduled on a running context.
    isPCMStreaming.value = true;
    const runId = pcmRunId;
    pcmContextCleanup = addContextStateListener(() => {
      if (runId !== pcmRunId || !isPCMStreaming.value || !pcmStream) return;
      syncPCMPlaybackState(runId);
    });
    return true;
  }

  function pcmElapsedMs(stream, currentTime) {
    if (!stream) return 0;
    let elapsed = 0;
    for (const segment of stream.segments) {
      if (currentTime <= segment.startTime) break;
      const playedUntil = Math.min(currentTime, segment.endTime);
      elapsed += Math.max(playedUntil - segment.startTime, 0) * 1000 * pcmPlaybackRate;
      if (currentTime < segment.endTime) break;
    }
    return Math.min(Math.max(elapsed, 0), pcmAccumulatedMs);
  }

  function schedulePCMStateSync(runId) {
    if (runId !== pcmRunId || !pcmStream) return;
    if (pcmStateTimer) { clearTimeout(pcmStateTimer); pcmStateTimer = null; }
    const ctx = ensureContext();
    if (!ctx) return;
    const currentTime = ctx.currentTime;
    let nextBoundary = null;
    for (const segment of pcmStream.segments) {
      if (segment.ended) continue;
      let boundary = null;
      if (currentTime < segment.startTime) boundary = segment.startTime;
      else if (currentTime < segment.endTime) boundary = segment.endTime;
      if (boundary != null && (nextBoundary == null || boundary < nextBoundary)) nextBoundary = boundary;
    }
    if (nextBoundary == null) return;
    const delayMs = Math.max((nextBoundary - currentTime) * 1000, 0) + 1;
    pcmStateTimer = setTimeout(() => {
      pcmStateTimer = null;
      if (runId !== pcmRunId || !pcmStream) return;
      syncPCMPlaybackState(runId);
    }, delayMs);
  }

  function syncPCMPlaybackState(runId) {
    if (runId !== pcmRunId || !isPCMStreaming.value || !pcmStream) return;
    const ctx = ensureContext();
    if (!ctx) return;
    const currentTime = ctx.currentTime;
    const running = ctx.state === "running";
    const audible = running && pcmStream.segments.some(
      (segment) => !segment.ended && currentTime >= segment.startTime && currentTime < segment.endTime,
    );
    if (audible) {
      isPlaying.value = true;
      if (!mouthAnalysisActive.value) startMouthLoop();
      setPlaybackActive(true, pcmOptions);
      if (!pcmStartedNotified) {
        pcmStartedNotified = true;
        pcmOnScheduled?.();
        pcmOnStarted?.();
      }
    } else {
      setPlaybackActive(false, pcmOptions);
    }
    schedulePCMStateSync(runId);
  }

  function finishPCMStream(runId) {
    if (runId !== pcmRunId || !isPCMStreaming.value) return;
    if (pcmEndTimer) { clearTimeout(pcmEndTimer); pcmEndTimer = null; }
    stopMouthLoop();
    if (pcmProgressTimer) { clearInterval(pcmProgressTimer); pcmProgressTimer = null; }
    isPlaying.value = false;
    const onAudioEnded = pcmOnAudioEnded;
    setPlaybackActive(false, pcmOptions);
    resetPCMStream(false);
    onAudioEnded?.();
  }

  function handlePCMSourceEnded(runId) {
    if (runId !== pcmRunId || !pcmStream) return;
    if (pcmStream.endRequested && pcmStream.sources.size === 0) {
      finishPCMStream(runId);
    }
  }

  function feedPCMChunk(base64String, sampleRate = 24000, channels = 1, bits = 16, sessionId = null) {
    if (!isCurrentPlaybackSession(sessionId)) return false;
    const ctx = ensureContext();
    if (!ctx || !base64String) return false;
    const runId = pcmRunId;
    if (ctx.state === "suspended" && !pcmResumeTimer) {
      const failResume = () => {
        if (runId !== pcmRunId) return;
        if (pcmResumeTimer) { clearTimeout(pcmResumeTimer); pcmResumeTimer = null; }
        const onUnavailable = pcmOnUnavailable;
        resetPCMStream(true);
        isPlaying.value = false;
        stopMouthLoop();
        onUnavailable?.();
      };
      pcmResumeTimer = setTimeout(failResume, 3000);
      Promise.resolve().then(() => ctx.resume()).then(() => {
        if (runId !== pcmRunId) return;
        if (ctx.state !== "running") { failResume(); return; }
        if (pcmResumeTimer) { clearTimeout(pcmResumeTimer); pcmResumeTimer = null; }
        if (pcmStream) syncPCMPlaybackState(runId);
      }).catch(failResume);
    }

    const audioBuffer = base64PCMToAudioBuffer(base64String, sampleRate, channels, bits);
    if (!audioBuffer) return false;

    if (pcmEndTimer) { clearTimeout(pcmEndTimer); pcmEndTimer = null; }

    const chunkDurationMs = (audioBuffer.length / sampleRate) * 1000;
    const chunkPlaybackDuration = audioBuffer.duration / pcmPlaybackRate;

    if (!pcmStream) {
      // 第一个块：从当前时间开始播放
      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.playbackRate.value = pcmPlaybackRate;
      const gainNode = ctx.createGain();
      gainNode.gain.value = pcmVolume;
      source.connect(gainNode);
      gainNode.connect(ctx.destination);
      const analyser = ensureAnalyser();
      if (analyser) source.connect(analyser);
      const startAt = ctx.currentTime;
      const endAt = startAt + chunkPlaybackDuration;
      source.start(startAt);

      pcmStream = {
        startTime: startAt,
        nextTime: endAt,
        lastSource: source,
        sources: new Set([source]),
        segments: [{ source, startTime: startAt, endTime: endAt, durationMs: chunkDurationMs, ended: false }],
        endRequested: false,
        lastElapsedMs: 0,
        lastProgress: 0,
      };

      // 进度上报
      if (pcmOnProgress) {
        pcmProgressTimer = setInterval(() => {
          if (runId !== pcmRunId || !pcmStream) return;
          syncPCMPlaybackState(runId);
          if (ctx.state !== "running") return;
          const rawElapsed = pcmElapsedMs(pcmStream, ctx.currentTime);
          const elapsedMs = Math.min(pcmAccumulatedMs, Math.max(pcmStream.lastElapsedMs, rawElapsed));
          pcmStream.lastElapsedMs = elapsedMs;
          const durationMs = Math.max(pcmAccumulatedMs, pcmTimeline.at(-1)?.end || 0, 1);
          const progress = Math.max(pcmStream.lastProgress, Math.min(elapsedMs / durationMs, 1));
          pcmStream.lastProgress = progress;
          pcmOnProgress(
            progress,
            elapsedMs,
            durationMs,
            pcmTimeline,
          );
        }, 30);
      }

      source.onended = () => {
        source.disconnect();
        gainNode.disconnect();
        if (runId !== pcmRunId || !pcmStream) return;
        pcmStream.sources.delete(source);
        const segment = pcmStream.segments.find((item) => item.source === source);
        if (segment) segment.ended = true;
        if (pcmStream.lastSource === source) pcmStream.lastSource = null;
        syncPCMPlaybackState(runId);
        handlePCMSourceEnded(runId);
      };
    } else {
      // 后续块：在前一块结束后播放；网络抖动导致错过原定时间时从当前时间重新排期。
      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.playbackRate.value = pcmPlaybackRate;
      const gainNode = ctx.createGain();
      gainNode.gain.value = pcmVolume;
      source.connect(gainNode);
      gainNode.connect(ctx.destination);
      const analyser = ensureAnalyser();
      if (analyser) source.connect(analyser);
      const scheduledTime = pcmBufferPolicy
        ? pcmBufferPolicy.schedule(ctx.currentTime, pcmStream.nextTime)
        : Math.max(pcmStream.nextTime, ctx.currentTime);
      const gapMs = Math.max(ctx.currentTime - pcmStream.nextTime, 0) * 1000;
      if (gapMs > 1) {
        pcmOnBufferEvent?.({ gapMs, extraBufferMs: Math.max(scheduledTime - Math.max(ctx.currentTime, pcmStream.nextTime), 0) * 1000 });
      }
      const endTime = scheduledTime + chunkPlaybackDuration;
      source.start(scheduledTime);
      pcmStream.nextTime = endTime;
      pcmStream.lastSource = source;
      pcmStream.sources.add(source);
      pcmStream.segments.push({ source, startTime: scheduledTime, endTime, durationMs: chunkDurationMs, ended: false });

      source.onended = () => {
        source.disconnect();
        gainNode.disconnect();
        if (runId !== pcmRunId || !pcmStream) return;
        pcmStream.sources.delete(source);
        const segment = pcmStream.segments.find((item) => item.source === source);
        if (segment) segment.ended = true;
        if (pcmStream.lastSource === source) {
          pcmStream.lastSource = null;
        }
        syncPCMPlaybackState(runId);
        handlePCMSourceEnded(runId);
      };
    }

    pcmAccumulatedMs += chunkDurationMs;
    syncPCMPlaybackState(runId);
    return true;
  }

  function updatePCMVisemeTimeline(timeline = [], sessionId = null) {
    if (!isCurrentPlaybackSession(sessionId) || !Array.isArray(timeline) || timeline.length === 0) return;
    const byRange = new Map(pcmTimeline.map((item) => [`${item.start}:${item.end}`, item]));
    timeline.forEach((item) => byRange.set(`${item.start}:${item.end}`, item));
    pcmTimeline = [...byRange.values()].sort((a, b) => a.start - b.start);
  }

  function endPCMStream(sessionId = null) {
    if (!isCurrentPlaybackSession(sessionId)) return;
    if (!isPCMStreaming.value) return;
    const runId = pcmRunId;
    const ctx = ensureContext();
    if (pcmEndTimer) { clearTimeout(pcmEndTimer); pcmEndTimer = null; }
    if (!pcmStream || pcmStream.sources.size === 0) {
      finishPCMStream(runId);
      return;
    }
    pcmStream.endRequested = true;
    // Primary completion is the final scheduled source's onended event. Some
    // engines can drop onended; fall back only after the audio clock has
    // actually reached the scheduled end, so a resume after suspension cannot
    // cut off a still-playing source (nor can a wall-clock timer outrun a
    // paused AudioContext).
    const safetyCheck = () => {
      if (runId !== pcmRunId || !pcmStream) return;
      pcmEndTimer = null;
      if (ctx?.state === "suspended") {
        // Wall-clock time can pass while AudioContext time is stopped. Keep
        // the scheduled sources available for explicit stop or resume.
        pcmEndTimer = setTimeout(safetyCheck, 250);
        return;
      }
      if (!pcmStream.sources.size || ctx?.state === "closed") {
        finishPCMStream(runId);
        return;
      }
      const currentTime = ctx?.currentTime ?? 0;
      const remainingMs = Math.max((pcmStream.nextTime - currentTime) * 1000, 0);
      if (remainingMs > 0) {
        // Still playing after resume/clock advance: wait for real onended,
        // with a new fallback just after the remaining audio duration. Always
        // add at least the safety margin so tiny remainders cannot busy-loop.
        pcmEndTimer = setTimeout(safetyCheck, Math.max(Math.ceil(remainingMs), 0) + 2000);
        return;
      }
      finishPCMStream(runId);
    };
    const remainingMs = pcmStream && ctx
      ? Math.max((pcmStream.nextTime - ctx.currentTime) * 1000, 0)
      : 0;
    pcmEndTimer = setTimeout(safetyCheck, Math.max(remainingMs + 2000, 2000));
  }

  sharedAudioPlayer = {
    queue, isPlaying, playbackActive, isSupported, mouthEnergy, mouthAnalysisActive, isPCMStreaming, activePlayback,
    claimPlayback, isCurrentPlaybackSession, enqueue, flush, stop, unlock,
    // PCM 流式播放
    startPCMStream, feedPCMChunk, updatePCMVisemeTimeline, endPCMStream,
  };
  return sharedAudioPlayer;
}
