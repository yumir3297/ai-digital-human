import http from "./adminHttp.js";

export async function fetchAdminOverview() {
  const { data } = await http.get("/admin/overview");
  return data;
}

export async function fetchAdminAnalytics() {
  const { data } = await http.get("/admin/analytics");
  return data;
}

export async function fetchBlindSpots(status = "open", limit = 50, { spotId, normalizedQuery } = {}) {
  const { data } = await http.get("/admin/blind-spots", {
    params: { status, limit, spot_id: spotId, normalized_query: normalizedQuery },
  });
  return data;
}

export async function resolveBlindSpotWithFAQ(id, payload) {
  const { data } = await http.post(`/admin/blind-spots/${id}/resolve-with-faq`, payload);
  return data;
}

export async function verifyBlindSpot(id, confirmation) {
  const { data } = await http.post(`/admin/blind-spots/${id}/verify`, confirmation);
  return data;
}

export async function syncOfficialData() {
  const { data } = await http.post("/admin/sync-processed-data", null, { timeout: 30000 });
  return data;
}

export async function refreshFaq() {
  const { data } = await http.post("/admin/refresh-faq", null, { timeout: 30000 });
  return data;
}

export async function rebuildVectorIndex() {
  const { data } = await http.post("/admin/build-rag-index", null, { timeout: 120000 });
  return data;
}

export async function fetchAvatarConfigs() {
  const { data } = await http.get("/admin/avatar-configs");
  return data;
}

export async function saveAvatarConfig(configId) {
  const { data } = await http.put(`/admin/avatar-configs/${configId}/activate`);
  return data;
}

export async function updateAvatarConfig(configId, voiceType) {
  const { data } = await http.put(`/admin/avatar-configs/${configId}`, { voice_type: voiceType });
  return data;
}

export async function previewAvatarVoice(voiceType, text) {
  const { data } = await http.post("/admin/avatar-voice-preview", {
    voice_type: voiceType,
    text,
  }, { timeout: 45000 });
  return data;
}

export async function fetchDisplayAssets() {
  const { data } = await http.get("/admin/display-assets");
  return data;
}

export async function uploadTouristBackground(imageFile) {
  const formData = new FormData();
  formData.append("image", imageFile);
  const { data } = await http.post("/admin/display-assets/tourist-background", formData, {
    headers: { "Content-Type": "multipart/form-data" },
    timeout: 60000,
  });
  return data;
}

export async function clearTouristBackground() {
  const { data } = await http.delete("/admin/display-assets/tourist-background");
  return data;
}

export async function updateWelcomeText(text) {
  const { data } = await http.put("/admin/display-assets/welcome-text", { text });
  return data;
}

export async function updateTouristDisplaySettings(settings) {
  const { data } = await http.put("/admin/display-assets/tourist-settings", settings);
  return data.tourist_settings;
}

export async function fetchEvolutionOverview() {
  const { data } = await http.get("/evolution/overview");
  return data;
}

export async function fetchEvolutionSamples(params = {}) {
  const { data } = await http.get("/evolution/samples", { params });
  return data;
}

export async function fetchEvolutionCandidates(params = {}) {
  const { data } = await http.get("/evolution/candidates", { params });
  return data;
}

export async function fetchEvolutionReleases(params = {}) {
  const { data } = await http.get("/evolution/releases", { params });
  return data;
}

export async function generateEvolutionCandidates(limit = 20) {
  const { data } = await http.post("/evolution/candidates/generate", { limit });
  return data;
}

export async function evaluateEvolutionCandidate(candidateId) {
  const { data } = await http.post(`/evolution/candidates/${encodeURIComponent(candidateId)}/evaluate`);
  return data;
}

export async function reviewEvolutionCandidate(candidateId, payload) {
  const { data } = await http.post(`/evolution/candidates/${encodeURIComponent(candidateId)}/review`, payload);
  return data;
}

export async function publishEvolutionCandidate(candidateId) {
  const { data } = await http.post(`/evolution/candidates/${encodeURIComponent(candidateId)}/publish`);
  return data;
}

export async function rollbackEvolutionRelease(releaseId) {
  const { data } = await http.post(`/evolution/releases/${encodeURIComponent(releaseId)}/rollback`);
  return data;
}

export async function rebuildEvolutionIndex(profile = "current") {
  const { data } = await http.post("/evolution/index/rebuild", { profile }, { timeout: 120000 });
  return data;
}
