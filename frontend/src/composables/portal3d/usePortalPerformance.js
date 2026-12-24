/**
 * Adaptive quality tiering, DPR scaling, and lightweight FPS telemetry
 * so the 3D Lingshan portal targets 60 FPS on desktop and 30+ FPS on mobile.
 */
export function detectInitialQualityTier({ width = 1440, deviceMemory = 8, cores = 8 } = {}) {
  const narrow = width < 768;
  const lowHardware = (typeof deviceMemory === "number" && deviceMemory <= 4) || (typeof cores === "number" && cores <= 4);
  if (narrow && lowHardware) return "low";
  if (narrow || lowHardware) return "medium";
  return "high";
}

export function createPortalPerformanceMonitor({ initialTier = "high", onDprChange } = {}) {
  const maxDprByTier = {
    high: 1.75,
    medium: 1.35,
    low: 1.0,
  };

  let currentTier = initialTier;
  let currentDpr = Math.min(window.devicePixelRatio || 1, maxDprByTier[currentTier] || 1.5);
  let frameCount = 0;
  let sampleElapsed = 0;
  let slowWindows = 0;
  let lastFps = 60;
  let lastFrameMs = 16.6;

  function recordFrame(deltaSeconds, renderer) {
    frameCount += 1;
    sampleElapsed += deltaSeconds;

    if (sampleElapsed >= 0.75) {
      lastFps = Math.round(frameCount / sampleElapsed);
      lastFrameMs = Number(((sampleElapsed / frameCount) * 1000).toFixed(2));
      frameCount = 0;
      sampleElapsed = 0;

      // Auto-step DPR down gracefully if sustained frame rate dips below 26 FPS
      if (lastFps < 26) {
        slowWindows += 1;
        if (slowWindows >= 2 && currentDpr > 0.9) {
          currentDpr = Math.max(0.85, Number((currentDpr - 0.25).toFixed(2)));
          onDprChange?.(currentDpr);
          slowWindows = 0;
        }
      } else {
        slowWindows = 0;
      }

      if (typeof window !== "undefined") {
        const info = renderer?.info;
        window.__PORTAL3D_METRICS__ = {
          fps: lastFps,
          frameTimeMs: lastFrameMs,
          qualityTier: currentTier,
          pixelRatio: currentDpr,
          drawCalls: info?.render?.calls ?? 0,
          triangles: info?.render?.triangles ?? 0,
          geometries: info?.memory?.geometries ?? 0,
          textures: info?.memory?.textures ?? 0,
        };
      }
    }
  }

  return {
    getInitialDpr: () => currentDpr,
    getTier: () => currentTier,
    recordFrame,
    getSnapshot() {
      return {
        fps: lastFps,
        frameTimeMs: lastFrameMs,
        qualityTier: currentTier,
        pixelRatio: currentDpr,
      };
    },
  };
}
