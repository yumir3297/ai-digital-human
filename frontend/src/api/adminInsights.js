import http from "./adminHttp.js";

export function fetchOperations(range = "week", view) {
  return http.get("/insights/operations", { params: view ? { range, view } : { range } }).then((r) => r.data);
}

export function fetchOperationQuestions(params = {}) {
  return http.get("/insights/operations/questions", { params }).then((r) => r.data);
}

export function fetchOperationQuestion(id) {
  return http.get(`/insights/operations/questions/${encodeURIComponent(id)}`).then((r) => r.data);
}

export function fetchOperationsHealth() {
  return http.get("/insights/operations/health").then((r) => r.data);
}

export function fetchKnowledgeIndexStatus() {
  return http.get("/admin/knowledge-index-status").then((r) => r.data);
}

export function fetchSpotAttention() {
  return http.get("/insights/spot-attention").then((r) => r.data);
}

export function fetchVisitorGroups() {
  return http.get("/insights/visitor-groups").then((r) => r.data);
}

export function fetchQATrend() {
  return http.get("/insights/qa-trend").then((r) => r.data);
}

export function fetchBlindSpotTop() {
  return http.get("/insights/blind-spot-top").then((r) => r.data);
}

export function fetchEmotionSummary() {
  return http.get("/insights/emotion-summary").then((r) => r.data);
}

export function fetchExperienceReport(range = "week") {
  return http.get("/insights/experience-report", { params: { range } }).then((r) => r.data);
}
