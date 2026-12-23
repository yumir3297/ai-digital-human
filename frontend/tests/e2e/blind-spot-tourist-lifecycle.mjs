import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';

// Requires the isolated demo stack; refuse non-local origins before any credentials or data are sent.
const adminUrl = process.env.DEMO_ADMIN_URL || 'http://127.0.0.1:5174';
const touristUrl = process.env.DEMO_TOURIST_URL || 'http://127.0.0.1:5173';
const password = process.env.DEMO_ADMIN_PASSWORD;
if (process.env.DEMO_SYNTHETIC_CONFIRM !== '1' || !password) throw new Error('Set DEMO_SYNTHETIC_CONFIRM=1 and DEMO_ADMIN_PASSWORD for an isolated synthetic database.');
for (const [label, value] of [['DEMO_ADMIN_URL', adminUrl], ['DEMO_TOURIST_URL', touristUrl]]) {
  const url = new URL(value);
  if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || url.username || url.password) throw new Error(`${label} must be an http://127.0.0.1 origin without embedded credentials`);
  if (url.pathname !== '/' || url.search || url.hash) throw new Error(`${label} must be an origin only (no path, query, or fragment)`);
}

const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH } : {}) });
const run = Math.random().toString(36).slice(2, 9);
const fixedQuery = '佛光广场夜间灯会何时开始？';
const faqQuery = '佛光广场虚构夜游领取纸票的位置？';
const faqId = `faq-acceptance-${run}`;
const title = `夜间灯会开放时间${run}`;
const admin = await browser.newPage();
const tourist = await browser.newPage();

async function request(page, base, path, options = {}) { return page.request.fetch(`${base}${path}`, options); }
async function touristQuestion(query) {
  const previousCount = await tourist.locator('.msg-item.assistant').count();
  const streamResponse = tourist.waitForResponse((response) => response.url().includes('/api/chat/stream') && response.request().method() === 'POST', { timeout: 30_000 });
  await tourist.locator('#tourist-query').fill(query);
  await tourist.locator('#tourist-query').press('Enter');
  const response = await streamResponse;
  const assistant = tourist.locator('.msg-item.assistant').nth(previousCount);
  await assistant.waitFor({ state: 'visible', timeout: 30_000 });
  await assistant.locator('.answer-feedback').waitFor({ state: 'visible', timeout: 30_000 });
  await assistant.locator('.answer-replay').waitFor({ state: 'visible', timeout: 30_000 });
  assert.ok(response.ok(), `tourist chat stream returned ${response.status()}`);
  const sse = await response.text();
  const doneBlock = sse.split(/\r?\n\r?\n/).find((block) => /^event:\s*done\s*$/m.test(block));
  assert.ok(doneBlock, `tourist stream did not contain a done event: ${sse.slice(-800)}`);
  const doneData = doneBlock.split(/\r?\n/).find((line) => line.startsWith('data:'));
  assert.ok(doneData, 'SSE done event has no data');
  const done = JSON.parse(doneData.slice(5).trim());
  assert.ok(Number.isInteger(Number(done.chat_log_id)) && Number(done.chat_log_id) > 0, `SSE done event has invalid chat_log_id: ${doneData}`);
  const content = await assistant.locator('.msg-bubble').innerText();
  return { assistant, message: { chatLogId: Number(done.chat_log_id), content }, sse };
}
async function questionDetail(logId, headers) {
  assert.ok(Number.isInteger(logId) && logId > 0, `invalid SSE done chat_log_id: ${logId}`);
  const response = await request(admin, adminUrl, `/api/insights/operations/questions/${logId}`, { headers });
  assert.ok(response.ok(), await response.text());
  return response.json();
}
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
  const health = await request(admin, adminUrl, '/api/insights/operations/health', { headers });
  assert.ok(health.ok(), await health.text());
  const healthBody = await health.json();
  assert.equal(healthBody.status, 'ok');
  assert.equal(healthBody.demo_mode, true, 'refusing to write synthetic rows outside admin demo mode');

  // Real tourist UI first asks the fixed blind-spot question before any synthetic row is inserted.
  await tourist.goto(`${touristUrl}/tourist`, { waitUntil: 'domcontentloaded' });
  await tourist.getByRole('button', { name: '键盘输入' }).click();
  const { assistant: firstAssistant, message: firstMessage } = await touristQuestion(fixedQuery);
  const firstDetail = await questionDetail(firstMessage.chatLogId, headers);
  assert.equal(firstDetail.raw_query, fixedQuery);
  assert.ok(firstDetail.blind_spot_id, `operations detail for log ${firstMessage.chatLogId} has no blind_spot_id`);
  assert.doesNotMatch(firstMessage.content || await firstAssistant.innerText(), /19:30|20:00/);
  const spot = { id: firstDetail.blind_spot_id };

  const draftResponse = await request(admin, adminUrl, '/api/knowledge/', { method: 'POST', headers, data: { title, category: '景点信息', aliases: [fixedQuery], content: '合成验收版本一：夜间灯会于19:30开始。', source: '隔离演练合成资料' } });
  assert.equal(draftResponse.status(), 201, await draftResponse.text());
  let draft = await draftResponse.json();
  let { assistant, message } = await touristQuestion(fixedQuery);
  let answer = await assistant.innerText();
  const draftAnswerDetail = await questionDetail(message.chatLogId, headers);
  assert.ok(draftAnswerDetail.blind_spot_id, 'post-draft tourist question lost blind-spot association');
  assert.equal(draftAnswerDetail.hit_level, 'rag_insufficient', `expected no-evidence path before publication, got ${draftAnswerDetail.hit_level}`);
  assert.doesNotMatch(answer, /19:30/, 'draft leaked to tourist before publication');

  await publish(draft, `blind-spot-v1-${run}`, headers);
  ({ assistant, message } = await touristQuestion(fixedQuery));
  answer = await assistant.innerText();
  const publishedAnswerDetail = await questionDetail(message.chatLogId, headers);
  assert.notEqual(publishedAnswerDetail.hit_level, 'rag_insufficient', `published question remained on no-evidence path ${publishedAnswerDetail.hit_level}`);
  assert.match(answer, /19:30/, 'published version was not cited/used in tourist Q&A');

  const entriesResponse = await request(admin, adminUrl, '/api/knowledge/', { headers });
  assert.ok(entriesResponse.ok(), await entriesResponse.text());
  const entries = await entriesResponse.json();
  const publishedRead = entries.find((entry) => entry.id === draft.id);
  assert.ok(publishedRead?.published_revision_id, 'published knowledge read-back did not report a published revision');
  const publishedEntry = publishedRead;
  const updateResponse = await request(admin, adminUrl, `/api/knowledge/${draft.id}`, { method: 'PUT', headers, data: { content: '合成验收版本二：夜间灯会于20:00开始。', expected_version: publishedEntry.lock_version } });
  assert.ok(updateResponse.ok(), await updateResponse.text());
  draft = await updateResponse.json();
  ({ assistant, message } = await touristQuestion(fixedQuery));
  answer = await assistant.innerText();
  const replacementDraftDetail = await questionDetail(message.chatLogId, headers);
  assert.equal(replacementDraftDetail.hit_level, publishedAnswerDetail.hit_level, 'draft version changed the public retrieval path');
  assert.match(answer, /19:30/, 'unpublished replacement became visible');
  assert.doesNotMatch(answer, /20:00/);
  await publish(draft, `blind-spot-v2-${run}`, headers);
  ({ assistant, message } = await touristQuestion(fixedQuery));
  answer = await assistant.innerText();
  const replacementPublishedDetail = await questionDetail(message.chatLogId, headers);
  assert.notEqual(replacementPublishedDetail.hit_level, 'rag_insufficient', 'replacement revision was not retrievable after publish');
  assert.match(answer, /20:00/, 'replacement publication did not become visible');
  const replacementRowsResponse = await request(admin, adminUrl, '/api/knowledge/', { headers });
  assert.ok(replacementRowsResponse.ok(), await replacementRowsResponse.text());
  const replacementEntry = (await replacementRowsResponse.json()).find((entry) => entry.id === draft.id);
  assert.ok(replacementEntry?.published_revision_id, 'published replacement was not present in knowledge read-back');

  const withdrawnResponse = await request(admin, adminUrl, `/api/knowledge/${draft.id}`, { method: 'DELETE', headers });
  assert.ok(withdrawnResponse.ok(), await withdrawnResponse.text());
  ({ assistant, message } = await touristQuestion(fixedQuery));
  answer = await assistant.innerText();
  const withdrawnDetail = await questionDetail(message.chatLogId, headers);
  assert.equal(withdrawnDetail.hit_level, 'rag_insufficient', `withdrawn knowledge still has retrieval hit path ${withdrawnDetail.hit_level}`);
  assert.doesNotMatch(answer, /19:30|20:00/, 'withdrawn knowledge remained available through cache or retrieval');
  const afterWithdrawResponse = await request(admin, adminUrl, '/api/knowledge/', { headers });
  assert.ok(afterWithdrawResponse.ok(), await afterWithdrawResponse.text());
  const withdrawnEntry = (await afterWithdrawResponse.json()).find((entry) => entry.id === draft.id);
  assert.ok(withdrawnEntry?.withdrawn_at && !withdrawnEntry.published_revision_id, 'DELETE did not mark the entry withdrawn');

  // FAQ is an independent baseline: resolve a separate spot and verify subsequent real tourist hit.
  const { message: faqFirstMessage } = await touristQuestion(faqQuery);
  const faqFirstDetail = await questionDetail(faqFirstMessage.chatLogId, headers);
  assert.equal(faqFirstDetail.raw_query, faqQuery);
  assert.ok(faqFirstDetail.blind_spot_id, 'independent FAQ question did not first record a blind spot');
  assert.doesNotMatch(faqFirstMessage.content, /纸票|票券/, 'FAQ baseline was answered before its independent resolution');
  const faqResult = await request(admin, adminUrl, `/api/admin/blind-spots/${faqFirstDetail.blind_spot_id}/resolve-with-faq`, { method: 'POST', headers, data: { faq_id: faqId, category: '景点信息', aliases: [faqQuery], answer: '合成核验：佛光广场虚构夜游纸票领取处在东侧服务台。', sources: ['隔离验收合成 FAQ 来源'] } });
  assert.ok(faqResult.ok(), await faqResult.text());
  const { assistant: faqAssistant, message: faqHit } = await touristQuestion(faqQuery);
  const faqText = await faqAssistant.innerText();
  assert.match(faqText, /东侧服务台/);
  const faqHitDetail = await questionDetail(faqHit.chatLogId, headers);
  assert.equal(faqHitDetail.blind_spot_id, faqFirstDetail.blind_spot_id);
  assert.match(faqHitDetail.hit_level, /^faq_/);
  assert.match(faqHitDetail.answer || '', /东侧服务台/);
  const faqRowsResponse = await request(admin, adminUrl, '/api/admin/blind-spots?status=resolved&limit=200', { headers });
  assert.ok(faqRowsResponse.ok(), await faqRowsResponse.text());
  const faqRows = await faqRowsResponse.json();
  const resolvedFaqSpot = faqRows.find((item) => item.id === faqFirstDetail.blind_spot_id);
  assert.equal(resolvedFaqSpot?.resolved_faq_id, faqId, 'FAQ spot did not transition to resolved with the expected FAQ id');
  console.log(`PASS: real first question -> blind spot ${spot.id}; draft hidden; publish/replace/withdraw; independent FAQ hit (${faqFirstDetail.blind_spot_id}); run=${run}`);
} finally {
  await browser.close();
}
