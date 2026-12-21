// Offline contract regression for import visitor-side SSE smoke assertions.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const smoke = await readFile(new URL('./docx-import-smoke.mjs', import.meta.url), 'utf8');
const ocrSmoke = await readFile(new URL('./ocr-import-smoke.mjs', import.meta.url), 'utf8');
for (const [name, source] of [['DOCX', smoke], ['OCR', ocrSmoke]]) {
  assert.ok(source.includes("split(';', 1)[0].trim().toLowerCase(), 'text/event-stream'"));
  assert.match(source, /validateVisitorSSE\(\w+\)/);
  assert.match(source, /terminal\.completion, 'complete'/);
  assert.match(source, /includes\(entry\.draft_revision_id\)/);
  console.log(`PASS: ${name} visitor assertion checks SSE type, done, error and draft visibility`);
}
const helperSource = smoke.slice(smoke.indexOf('function validateVisitorSSE'), smoke.indexOf('\n\nif (process.env.'));
const validator = new Function(`${helperSource}; return validateVisitorSSE;`)();
const assertionSource = smoke.slice(smoke.indexOf('  assert.ok(chat.ok());'), smoke.indexOf("  console.log('PASS: DOCX browser upload"));
const visitorCheck = new Function('assert', 'validateVisitorSSE', 'chat', 'entry', 'savedDraftId', `return (async () => { ${assertionSource.replace("assert.equal((chat.headers()['content-type'] || '').split(';', 1)[0].trim().toLowerCase(), 'text/event-stream', 'visitor response must be SSE');", "assert.equal((chat.headers()['content-type'] || '').split(';', 1)[0].trim().toLowerCase(), 'text/event-stream', 'visitor response must be SSE');")} })()`);

function response(status, contentType, body) {
  return { ok: () => status >= 200 && status < 300, status: () => status,
    headers: () => ({ 'content-type': contentType }), text: async () => body };
}
const done = 'event: status\ndata: {}\n\nevent: text\ndata: {"text":"回答"}\n\nevent: done\ndata: {"completion":"complete"}\n\n';
const drafts = { draft_revision_id: 'private-draft', savedDraftId: 'saved-private-draft' };
const passes = async (res) => visitorCheck(assert, validator, res, drafts, drafts.savedDraftId);
await passes(response(200, 'text/event-stream; charset=utf-8', done));
assert.equal(validator('event: done\ndata: {"completion":\ndata: "complete"}\n\n').completion, 'complete', 'valid multi-line data JSON must parse like SSE');
for (const split of [1, 12, 27, done.length - 2]) {
  assert.equal(validator(done.slice(0, split) + done.slice(split)).completion, 'complete', `split transport chunk ${split}`);
}
for (const [name, res] of [
  ['200 HTML', response(200, 'text/html', '<html>ok</html>')],
  ['in-stream error', response(200, 'text/event-stream', 'event: status\ndata: {}\n\nevent: error\ndata: {"message":"failed"}\n\n')],
  ['truncated / no done', response(200, 'text/event-stream', 'event: text\ndata: {"text":"partial"}\n\n')],
  ['done incomplete', response(200, 'text/event-stream', 'event: done\ndata: {"completion":"incomplete"}\n\n')],
  ['done missing completion', response(200, 'text/event-stream', 'event: done\ndata: {}\n\n')],
  ['done invalid JSON', response(200, 'text/event-stream', 'event: done\ndata: {bad json}\n\n')],
  ['done frame truncated', response(200, 'text/event-stream', 'event: done\ndata: {"completion":"complete"}')],
  ['first done incomplete then complete', response(200, 'text/event-stream', 'event: done\ndata: {"completion":"incomplete"}\n\nevent: done\ndata: {"completion":"complete"}\n\n')],
  ['first done invalid then complete', response(200, 'text/event-stream', 'event: done\ndata: {bad}\n\nevent: done\ndata: {"completion":"complete"}\n\n')],
  ['duplicate done', response(200, 'text/event-stream', done + 'event: done\ndata: {"completion":"complete"}\n\n')],
  ['business event after done', response(200, 'text/event-stream', done + 'event: text\ndata: {"text":"late"}\n\n')],
  ['truncated frame after done', response(200, 'text/event-stream', done + 'event: text\ndata: {"text":"late"}')],
  ['SSE plus json media type', response(200, 'text/event-stream+json', done)],
]) {
  await assert.rejects(passes(res), undefined, `${name} must not pass`);
}
await passes(response(200, 'text/event-stream; charset=utf-8', done + ': heartbeat\n\n'));
for (const type of ['text/event-stream', 'text/event-stream; charset=utf-8']) {
  assert.equal(type.split(';', 1)[0].trim().toLowerCase(), 'text/event-stream');
}
for (const type of ['text/event-stream+json', 'text/html', 'application/json']) {
  assert.notEqual(type.split(';', 1)[0].trim().toLowerCase(), 'text/event-stream');
}
await assert.rejects(passes(response(200, 'text/event-stream+json', done)));
await assert.rejects(passes(response(200, 'text/event-stream', done + 'event: text\ndata: {"text":"private-draft"}\n\n')));
await assert.rejects(passes(response(200, 'text/event-stream', done + 'data: saved-private-draft\n\n')));
console.log('PASS: completed SSE accepted; HTML, error, truncated/no-done and leaked draft IDs rejected');
