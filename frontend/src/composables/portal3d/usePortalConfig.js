import { computed, onBeforeUnmount, onMounted } from "vue";
import { useVisitorConfig } from "../useVisitorConfig.js";
import { useScenicBackground } from "../useScenicBackground.js";
import { useWeather } from "../useWeather.js";
import { PORTAL_LANDMARK_META, resolvePortalEntries } from "./portalEntries.js";

export { PORTAL_LANDMARK_META, resolvePortalEntries };

const PORTAL_VISIT_KEY = "lingshan-portal3d-visited-v1";
const PORTAL_LAST_ID_KEY = "lingshan-portal3d-last-landmark-v1";

export function readPortalSessionFlags() {
  try {
    return {
      hasVisited: window.sessionStorage.getItem(PORTAL_VISIT_KEY) === "1",
      lastLandmarkId: window.sessionStorage.getItem(PORTAL_LAST_ID_KEY) || "",
    };
  } catch {
    return { hasVisited: false, lastLandmarkId: "" };
  }
}

export function markPortalVisited(landmarkId = "") {
  try {
    window.sessionStorage.setItem(PORTAL_VISIT_KEY, "1");
    if (landmarkId) {
      window.sessionStorage.setItem(PORTAL_LAST_ID_KEY, landmarkId);
    }
  } catch {
    // Ignore storage restriction in private/embedded contexts.
  }
}

export function usePortalConfig() {
  const visitorConfig = useVisitorConfig({ isIdle: () => true });
  const { touristSettings, welcomeText } = useScenicBackground({
    display: visitorConfig.display,
    refresh: visitorConfig.refresh,
  });
  const {
    weather,
    scenicColor,
    displayText: weatherCaption,
    colorLabel: weatherColorLabel,
    startPolling: startWeather,
    stopPolling: stopWeather,
  } = useWeather();

  onMounted(() => {
    startWeather();
  });
  onBeforeUnmount(() => {
    stopWeather();
  });

  const resolved = computed(() => resolvePortalEntries(touristSettings.value));
  const brandName = computed(() => {
    const configured = touristSettings.value.brand_name?.trim();
    if (!configured || configured === "数字人导览") return "AI 数字人智能导览平台";
    return configured;
  });
  const brandTagline = computed(
    () => touristSettings.value.landing_tagline?.trim() || "灵山入境 · 一幅可以走进去的山水画",
  );

  return {
    touristSettings,
    welcomeText,
    brandName,
    brandTagline,
    primaryEntry: computed(() => resolved.value.primaryEntry),
    toolEntries: computed(() => resolved.value.toolEntries),
    allEntries: computed(() => resolved.value.allEntries),
    weather,
    scenicColor,
    weatherCaption,
    weatherColorLabel,
  };
}
