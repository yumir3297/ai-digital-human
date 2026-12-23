import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';

// Requires the isolated demo stack on dedicated ports, never the shared rehearsal ports.
const adminUrl = process.env.DEMO_ADMIN_URL || 'http://127.0.0.1:5174';
const touristUrl = process.env.DEMO_TOURIST_URL || 'http://127.0.0.1:5173';
const password = process.env.DEMO_ADMIN_PASSWORD;
if (process.env.DEMO_SYNTHETIC_CONFIRM !== '1' || !password) throw new Error('Set DEMO_SYNTHETIC_CONFIRM=1 and DEMO_ADMIN_PASSWORD for an isolated synthetic database.');
for (const url of [adminUrl, touristUrl]) if (new URL(url).port && ['18183', '15183', '15184'].includes(new URL(url).port)) throw new Error(`Refusing shared rehearsal port ${new URL(url).port}`);

const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH } : {}) });
const run = Math.random().toString(36).slice(2, 9);
const fixedQuery = '佛光广场夜间灯会何时开始？';
const faqQuery = `灵山大佛通高是多少米？`;
const faqId = `faq-acceptance-${run}`;
const title = `夜间灯会开放时间${run}`;
const admin = await browser.newPage();
const tourist = await browser.newPage();

async function request(page, base, path, options = {}) { return page.request.fetch(`${base}${path}`, options); }
async function waitForPublication(id, headers) {
  let result;
  for (let i = 0; i < 120; i += 1) {
    const response = await request(admin, adminUrl, `/api/knowledge-publications/${id}`, { headers });
    assert.ok(response.ok(), await response.text());
    result = await response.json();
    if (['succeeded', 'failed'].includes(result.state)) break;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  assert.equal(result?.state, 'succeeded', JSON.stringify(result));
}
async function publish(entry, key, headers) {
  const response = await request(admin, adminUrl, '/api/knowledge-publications/', { method: 'POST', headers, data: { idempotency_key: key, items: [{ entry_id: entry.id, revision_id: entry.draft_revision_id, expected_version: entry.lock_version }] } });
  assert.equal(response.status(), 202, await response.text());
  await waitForPublication((await response.json()).id, headers);
}

try {
  assert.ok((await request(tourist, touristUrl, '/api/guide/bootstrap')).ok(), 'tourist API preflight failed');
  const login = await request(admin, adminUrl, '/api/auth/login', { method: 'POST', data: { password } });
  assert.ok(login.ok(), await login.text());
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };

  // Real tourist UI first asks the fixed blind-spot question before any synthetic row is inserted.
  await tourist.goto(`${touristUrl}/tourist`, { waitUntil: 'domcontentloaded' });
  await tourist.getByRole('button', { name: '键盘输入' }).click();
  await tourist.locator('#tourist-query').fill(fixedQuery);
  await tourist.locator('#tourist-query').press('Enter');
  await tourist.locator('.msg-item.assistant').last().waitFor({ state: 'visible', timeout: 30_000 });
  let spotsResponse = await request(admin, adminUrl, `/api/admin/blind-spots?status=open&limit=50&normalized_query=${encodeURIComponent(fixedQuery)}`, { headers });
  assert.ok(spotsResponse.ok(), await spotsResponse.text());
  let spots = await spotsResponse.json();
  assert.ok(spots.some((spot) => spot.normalized_query === fixedQuery && spot.hit_count >= 1), 'first real tourist question did not create its blind spot');
  const spot = spots.find((item) => item.normalized_query === fixedQuery);

  const draftResponse = await request(admin, adminUrl, '/api/knowledge/', { method: 'POST', headers, data: { title, category: '景点信息', aliases: [fixedQuery], content: '合成验收版本一：夜间灯会于19:30开始。', source: '隔离演练合成资料' } });
  assert.equal(draftResponse.status(), 201, await draftResponse.text());
  let draft = await draftResponse.json();
  let answer = await tourist.evaluate(async (q) => { const r = await fetch('/api/chat/stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query: q, session_id: `accept-${Date.now()}`, text_only: true }) }); return { status: r.status, body: await r.text() }; }, fixedQuery);
  assert.equal(answer.status, 200);
  assert.doesNotMatch(answer.body, /19:30/, 'draft leaked to tourist before publication');

  await publish(draft, `blind-spot-v1-${run}`, headers);
  answer = await tourist.evaluate(async (q) => { const r = await fetch('/api/chat/stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query: q, session_id: `accept-${Date.now()}`, text_only: true }) }); return { status: r.status, body: await r.text() }; }, fixedQuery);
  assert.match(answer.body, /19:30/, 'published version was not cited/used in tourist Q&A');

  const updateResponse = await request(admin, adminUrl, `/api/knowledge/${draft.id}`, { method: 'PUT', headers, data: { content: '合成验收版本二：夜间灯会于20:00开始。', expected_version: draft.lock_version } });
  assert.ok(updateResponse.ok(), await updateResponse.text());
  draft = await updateResponse.json();
  answer = await tourist.evaluate(async (q) => { const r = await fetch('/api/chat/stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query: q, session_id: `accept-${Date.now()}`, text_only: true }) }); return await r.text(); }, fixedQuery);
  assert.match(answer, /19:30/, 'unpublished replacement became visible');
  assert.doesNotMatch(answer, /20:00/);
  await publish(draft, `blind-spot-v2-${run}`, headers);
  answer = await tourist.evaluate(async (q) => { const r = await fetch('/api/chat/stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query: q, session_id: `accept-${Date.now()}`, text_only: true }) }); return await r.text(); }, fixedQuery);
  assert.match(answer, /20:00/, 'replacement publication did not become visible');

  const withdrawnResponse = await request(admin, adminUrl, `/api/knowledge/${draft.id}`, { method: 'DELETE', headers });
  assert.ok(withdrawnResponse.ok(), await withdrawnResponse.text());
  answer = await tourist.evaluate(async (q) => { const r = await fetch('/api/chat/stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query: q, session_id: `accept-${Date.now()}`, text_only: true }) }); return await r.text(); }, fixedQuery);
  assert.doesNotMatch(answer, /19:30|20:00/, 'withdrawn knowledge remained available through cache or retrieval');

  // FAQ is an independent baseline: resolve a separate spot and verify subsequent real tourist hit.
  spotsResponse = await request(admin, adminUrl, `/api/admin/blind-spots?status=open&limit=50&normalized_query=${encodeURIComponent(faqQuery)}`, { headers });
  assert.ok(spotsResponse.ok(), await spotsResponse.text());
  spots = await spotsResponse.json();
  let faqSpot = spots.find((item) => item.normalized_query === faqQuery);
  if (!faqSpot) {
    await tourist.locator('#tourist-query').fill(faqQuery);
    await tourist.locator('#tourist-query').press('Enter');
    await tourist.locator('.msg-item.assistant').last().waitFor({ state: 'visible', timeout: 30_000 });
    spotsResponse = await request(admin, adminUrl, `/api/admin/blind-spots?status=open&limit=50&normalized_query=${encodeURIComponent(faqQuery)}`, { headers });
    spots = await spotsResponse.json();
    faqSpot = spots.find((item) => item.normalized_query === faqQuery);
  }
  assert.ok(faqSpot, 'FAQ baseline question did not produce an independent blind spot');
  const faqResult = await request(admin, adminUrl, `/api/admin/blind-spots/${faqSpot.id}/resolve-with-faq`, { method: 'POST', headers, data: { faq_id: faqId, category: '景点信息', aliases: [faqQuery], answer: '合成核验基线：灵山大佛通高为88米。', sources: ['隔离验收合成 FAQ 来源'] } });
  assert.ok(faqResult.ok(), await faqResult.text());
  await tourist.locator('#tourist-query').fill(faqQuery);
  await tourist.locator('#tourist-query').press('Enter');
  await tourist.locator('.msg-item.assistant').last().waitFor({ state: 'visible', timeout: 30_000 });
  const faqText = await tourist.locator('.msg-item.assistant').last().innerText();
  assert.match(faqText, /88米/);
  console.log(`PASS: real first question -> blind spot ${spot.id}; draft hidden; publish/replace/withdraw; separate FAQ hit (${faqSpot.id}); run=${run}`);
} finally {
  await browser.close();
}
