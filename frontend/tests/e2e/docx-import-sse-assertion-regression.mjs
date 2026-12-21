// Offline contract regression for the DOCX visitor-side SSE smoke assertion.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const smoke = await readFile(new URL('./docx-import-smoke.mjs', import.meta.url), 'utf8');
const ocrSmoke = await readFile(new URL('./ocr-import-smoke.mjs', import.meta.url), 'utf8');
for (const [name, source] of [['DOCX', smoke], ['OCR', ocrSmoke]]) {
  assert.ok(source.includes("assert.match(chat.headers()['content-type'] || ''"));
  assert.ok(source.includes('^text\\/event-stream\\b/i'));
  assert.match(source, /event: done/);
  assert.match(source, /event: error/);
  assert.match(source, /includes\(entry\.draft_revision_id\)/);
  console.log(`PASS: ${name} visitor assertion checks SSE type, done, error and draft visibility`);
}
const assertionSource = smoke.slice(smoke.indexOf('  assert.ok(chat.ok());'), smoke.indexOf("  console.log('PASS: DOCX browser upload"));
const visitorCheck = new Function('assert', 'chat', 'entry', 'savedDraftId', `return (async () => { ${assertionSource} })()`);

function response(status, contentType, body) {
  return { ok: () => status >= 200 && status < 300, status: () => status,
    headers: () => ({ 'content-type': contentType }), text: async () => body };
}
const done = 'event: status\ndata: {}\n\nevent: text\ndata: {"text":"回答"}\n\nevent: done\ndata: {}\n\n';
const drafts = { draft_revision_id: 'private-draft', savedDraftId: 'saved-private-draft' };
const passes = async (res) => visitorCheck(assert, res, drafts, drafts.savedDraftId);
await passes(response(200, 'text/event-stream; charset=utf-8', done));
for (const [name, res] of [
  ['200 HTML', response(200, 'text/html', '<html>ok</html>')],
  ['in-stream error', response(200, 'text/event-stream', 'event: status\ndata: {}\n\nevent: error\ndata: {"message":"failed"}\n\n')],
  ['truncated / no done', response(200, 'text/event-stream', 'event: text\ndata: {"text":"partial"}\n\n')],
]) {
  await assert.rejects(passes(res), undefined, `${name} must not pass`);
}
await assert.rejects(passes(response(200, 'text/event-stream', done + 'data: private-draft\n\n')), /unpublished revision/);
await assert.rejects(passes(response(200, 'text/event-stream', done + 'data: saved-private-draft\n\n')));
console.log('PASS: completed SSE accepted; HTML, error, truncated/no-done and leaked draft IDs rejected');
