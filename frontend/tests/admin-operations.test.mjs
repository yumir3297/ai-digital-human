import assert from 'node:assert/strict';
import test from 'node:test';
import { createServer } from 'vite';
import { readFile } from 'node:fs/promises';

test('operations API uses authenticated client and exact contract parameters', async () => {
  const server = await createServer({ configFile: false, logLevel: 'silent', server: { middlewareMode: true }, appType: 'custom' });
  try {
    const api = await server.ssrLoadModule('/src/api/adminInsights.js');
    const { default: http } = await server.ssrLoadModule('/src/api/adminHttp.js');
    const requests = [];
    http.defaults.adapter = async config => { requests.push(config); return { data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config }; };
    await api.fetchOperations('today');
    await api.fetchOperationQuestions({ range: 'month', path: 'rag', rating: 'negative', limit: 25, before_id: 7 });
    await api.fetchOperationQuestion(42);
    await api.fetchOperationsHealth();
    await api.fetchKnowledgeIndexStatus();
    await api.fetchOperations('week', 'overview');
    await api.fetchExperienceReport('month');
    assert.deepEqual(requests.map(x => x.url), ['/insights/operations', '/insights/operations/questions', '/insights/operations/questions/42', '/insights/operations/health', '/admin/knowledge-index-status', '/insights/operations', '/insights/experience-report']);
    assert.deepEqual(requests[0].params, { range: 'today' });
    assert.deepEqual(requests[1].params, { range: 'month', path: 'rag', rating: 'negative', limit: 25, before_id: 7 });
    assert.deepEqual(requests[5].params, { range: 'week', view: 'overview' });
    assert.deepEqual(requests[6].params, { range: 'month' });
    assert.equal(http.interceptors.request.handlers.length > 0, true);
  } finally { await server.close(); }
});

test('shared operations view keeps query state and fences independent requests', async () => {
  const view = await readFile(new URL('../src/components/admin/OperationsInsights.vue', import.meta.url), 'utf8');
  for (const text of ['seq !== summarySeq', 'seq !== listSeq', 'seq === detailSeq', 'route.name', 'spotId:', 'range: range.value', 'logId:', 'feedback_coverage', 'evidence_id', 'revision_id', '上海自然日']) assert.ok(view.includes(text), text);
  for (const [name, role] of [['Dashboard', 'overview'], ['AnalyticsReport', 'questions'], ['ExperienceReport', 'feedback']]) {
    const page = await readFile(new URL(`../src/views/admin/${name}.vue`, import.meta.url), 'utf8');
    assert.ok(page.includes(`<OperationsInsights view="${role}" />`));
  }
});
