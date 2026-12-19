export function createChatReplayController({
  requestReplay,
  audioPlayer,
  getSessionId,
  getVoice,
  getRate,
  onMode,
  onProgress,
  onEnded,
} = {}) {
  let requestGeneration = 0;
  let activeEntry = null;

  function cancel() {
    requestGeneration += 1;
    const entry = activeEntry;
    activeEntry = null;
    if (!entry) return false;
    if (entry.message) {
      entry.message.replayLoading = false;
      entry.message.replayPlaying = false;
    }
    if (
      entry.playbackId != null
      && audioPlayer?.isCurrentPlaybackSession?.(entry.playbackId)
    ) {
      audioPlayer.stop?.(entry.playbackId, "cancelled");
    }
    return true;
  }

  async function replay(message) {
    if (
      !message?.chatLogId
      || !message.content
      || message.completion !== "complete"
      || typeof requestReplay !== "function"
      || !audioPlayer
    ) return false;

    const previous = activeEntry;
    activeEntry = null;
    const generation = ++requestGeneration;
    if (previous?.message) {
      previous.message.replayLoading = false;
      previous.message.replayPlaying = false;
    }

    const entry = { generation, message, playbackId: null };
    activeEntry = entry;
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      if (generation !== requestGeneration) return;
      message.replayPlaying = false;
      message.replayLoading = false;
      if (activeEntry === entry) activeEntry = null;
      onEnded?.(message);
    };
    message.replayError = "";
    message.replayLoading = true;
    message.replayPlaying = false;

    let playback;
    try {
      playback = audioPlayer.claimPlayback("chat-replay", finish);
      entry.playbackId = playback.id;
      // Start the browser's audio-context resume while the click's user
      // activation is still available; the network request may take time.
      audioPlayer.unlock?.();
      const audio = await requestReplay({
        chat_log_id: message.chatLogId,
        session_id: getSessionId(),
        tts_voice: getVoice() || null,
      });
      if (
        generation !== requestGeneration
        || activeEntry !== entry
        || !audioPlayer.isCurrentPlaybackSession(playback.id)
      ) return false;

      message.replayLoading = true;
      message.replayPlaying = false;
      const durationMs = Math.max(Number(audio?.duration_ms) || 0, message.content.length * 180, 800);
      const onPlaybackActiveChange = (active) => {
        if (generation !== requestGeneration || activeEntry !== entry) return;
        if (active) {
          message.replayLoading = false;
          message.replayPlaying = true;
        } else {
          message.replayPlaying = false;
        }
      };
      const enqueued = await audioPlayer.enqueue(
        audio?.base64_audio || "",
        durationMs,
        finish,
        message.content,
        onProgress ? (...args) => onProgress(message, ...args) : undefined,
        {
          sessionId: playback.id,
          rate: getRate(),
          volume: 0.8,
          // If the returned audio cannot be decoded by the current browser,
          // the shared player can still speak the saved answer locally.
          allowBrowserSpeech: true,
          onMode: (mode) => onMode?.(message, mode),
          onPlaybackActiveChange,
        },
      );
      if (enqueued === false && generation === requestGeneration && activeEntry === entry) {
        message.replayLoading = false;
        message.replayPlaying = false;
        activeEntry = null;
        return false;
      }
      return generation === requestGeneration;
    } catch (error) {
      if (generation === requestGeneration && activeEntry === entry) {
        message.replayError = error?.response?.data?.detail || error?.message || "重播失败，请稍后重试。";
        finish();
      }
      return false;
    } finally {
      if (generation === requestGeneration && activeEntry === entry && !message.replayPlaying) {
        message.replayLoading = false;
        activeEntry = null;
      }
    }
  }

  return { replay, cancel };
}
