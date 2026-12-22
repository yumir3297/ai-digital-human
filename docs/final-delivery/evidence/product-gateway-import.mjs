import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { chromium } from 'playwright-core';

const { ADMIN_URL, TOURIST_URL, CHROME, DEMO_DOCX_PATH, DEMO_SCAN_PATH } = process.env;
assert.equal(process.env.DEMO_SYNTHETIC_CONFIRM, '1');
assert.equal(ADMIN_URL, 'http://admin.localhost:18144');
assert.equal(TOURIST_URL, 'http://guide.localhost:15144');
assert.ok(CHROME && DEMO_DOCX_PATH && DEMO_SCAN_PATH);

const browser = await chromium.launch({
  headless: true,
  executablePath: CHROME,
  args: ['--host-resolver-rules=MAP guide.localhost 127.0.0.1, MAP admin.localhost 127.0.0.1'],
});

async function api(page, path, { token, data, status = 200 } = {}) {
  const response = await page.evaluate(async ({ path, token, data }) => {
    const headers = {};
    if (token) headers.Authorization = `Bearer ${token}`;
    if (data) headers['Content-Type'] = 'application/json';
    const result = await fetch(path, { method: data ? 'POST' : 'GET', headers, body: data && JSON.stringify(data) });
    return { status: result.status, type: result.headers.get('content-type'), body: await result.text() };
  }, { path, token, data });
  assert.equal(response.status, status, `${path}: ${response.body}`);
  return response;
}

async function sources(tourist, title, session) {
  const response = await api(tourist, '/api/chat/stream', {
    data: { query: `${title}是什么？`, session_id: session, text_only: true },
  });
  assert.match(response.type, /^text\/event-stream(?:;|$)/i);
  const body = response.body.replace(/\r\n/g, '\n').trimEnd();
  assert.doesNotMatch(body, /^event: error$/m);
  assert.equal([...body.matchAll(/^event: done$/gm)].length, 1);
  const terminal = body.split('\n\n').at(-1);
  assert.match(terminal, /^event: done\n/);
  assert.equal(JSON.parse(terminal.split('\ndata: ')[1]).completion, 'complete');
  const docs = [...body.matchAll(/^event: sources\ndata: (.+)$/gm)]
    .flatMap((event) => JSON.parse(event[1]).docs);
  return { body, docs };
}

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, serviceWorkers: 'block' });
  const blocked = [];
  await context.route('**/*', (route) => {
    const url = new URL(route.request().url());
    if ([ADMIN_URL, TOURIST_URL].includes(url.origin)) return route.continue();
    blocked.push(url.origin);
    return route.abort();
  });
  const admin = await context.newPage();
  await admin.goto(ADMIN_URL);
  await admin.locator('input[type=password]').fill('synthetic');
  await admin.getByRole('button', { name: '登录管理后台' }).click();
  await admin.waitForURL('**/admin/dashboard');
  const login = await api(admin, '/api/auth/login', { data: { password: 'synthetic' } });
  const token = JSON.parse(login.body).token;
  assert.ok(token);
  await admin.getByText('知识管理', { exact: true }).first().click();

  const tourist = await context.newPage();
  await tourist.goto(`${TOURIST_URL}/tourist`);
  const getCatalog = async () => JSON.parse((await api(tourist, '/api/guide/bootstrap')).body).catalog;
  const getEntries = async () => JSON.parse((await api(admin, '/api/knowledge/', { token })).body);
  const rows = admin.locator('.el-table__body-wrapper tr');
  const panel = admin.locator('.import-panel');
  await panel.getByText(/当前服务器每批最多/).waitFor();

  async function assertDraftHidden(entry, query, session) {
    const matchesEntry = (item) => String(item.entry_id) === String(entry.id) || item.title === entry.title;
    const result = await sources(tourist, query, session);
    assert.ok(!result.body.includes(entry.draft_revision_id));
    assert.ok(!result.docs.some(matchesEntry));
    const catalog = await getCatalog();
    assert.ok(!catalog.some((item) => matchesEntry(item) || item.published_revision_id === entry.draft_revision_id));
  }

  async function upload(path) {
    await panel.locator('input[type=file]').setInputFiles(path);
    const pending = admin.waitForResponse((response) => response.url().endsWith('/api/knowledge-imports/') && response.request().method() === 'POST');
    await panel.getByRole('button', { name: '上传并解析' }).click();
    const response = await pending;
    assert.equal(response.status(), 202, await response.text());
    const { id } = await response.json();
    await panel.locator('.job-card').getByText('drafts_created', { exact: true }).waitFor({ timeout: 90_000 });
    const { jobs } = JSON.parse((await api(admin, `/api/knowledge-imports/${id}`, { token })).body);
    assert.equal(jobs.length, 1);
    assert.equal(jobs[0].state, 'succeeded');
    assert.equal(jobs[0].knowledge_entry_ids.length, 1);
    const entry = (await getEntries()).find((item) => item.id === jobs[0].knowledge_entry_ids[0]);
    assert.ok(entry?.draft_revision_id && entry.source_document_version_id);
    assert.equal(entry.published_revision_id, null);
    return entry;
  }

  const docx = await upload(DEMO_DOCX_PATH);
  assert.equal(docx.title, '合成导入景点');
  assert.match(docx.content, /示例字段 \| 演示内容/);
  assert.match(docx.source, /synthetic\.docx/);
  await assertDraftHidden(docx, docx.title, 'gateway-docx-initial');
  const row = rows.filter({ hasText: docx.title }).first();
  await row.getByRole('button', { name: '编辑', exact: true }).click();
  const dialog = admin.getByRole('dialog', { name: '编辑知识条目' });
  await dialog.locator('.el-select').click();
  await admin.getByRole('option', { name: '景点信息', exact: true }).click();
  const spot = 'synthetic-docx-gateway';
  await dialog.getByPlaceholder('填写稳定的景点编号（可选）').fill(spot);
  const saving = admin.waitForResponse((response) => response.url().endsWith(`/api/knowledge/${docx.id}`) && response.request().method() === 'PUT');
  await dialog.getByRole('button', { name: '提交', exact: true }).click();
  const saved = await saving;
  assert.ok(saved.ok(), await saved.text());
  const draft = await saved.json();
  assert.notEqual(draft.draft_revision_id, docx.draft_revision_id);
  assert.equal(draft.published_revision_id, null);
  assert.equal(draft.source_document_version_id, docx.source_document_version_id);
  assert.ok(!(await getCatalog()).some((item) => item.spot_code === spot));
  await assertDraftHidden(draft, docx.title, 'gateway-docx-before');

  const publishing = admin.waitForResponse((response) => response.url().endsWith('/api/knowledge-publications/') && response.request().method() === 'POST');
  await row.getByRole('button', { name: '发布', exact: true }).click();
  const accepted = await publishing;
  assert.equal(accepted.status(), 202, await accepted.text());
  const { id: publicationId } = await accepted.json();
  let publication;
  for (let attempt = 0; attempt < 90; attempt += 1) {
    publication = JSON.parse((await api(admin, `/api/knowledge-publications/${publicationId}`, { token })).body);
    if (['succeeded', 'failed'].includes(publication.state)) break;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  assert.equal(publication?.state, 'succeeded', JSON.stringify(publication));
  const published = (await getEntries()).find((item) => item.id === docx.id);
  assert.equal(published.published_revision_id, draft.draft_revision_id);
  assert.equal((await getCatalog()).find((item) => item.spot_code === spot)?.published_revision_id, draft.draft_revision_id);
  await tourist.reload();
  await tourist.getByRole('button', { name: '讲解辅助' }).click();
  await tourist.getByRole('button', { name: '情境导览' }).click();
  await tourist.getByRole('option', { name: docx.title, exact: true }).waitFor({ state: 'attached' });
  const after = await sources(tourist, docx.title, 'gateway-docx-after');
  assert.ok(after.docs.some((item) => String(item.entry_id) === String(docx.id) && item.revision_id === draft.draft_revision_id));
  assert.ok(!after.body.includes(docx.draft_revision_id));
  console.log('DOCX PASS', JSON.stringify({ entry: docx.id, sourceVersion: docx.source_document_version_id, revision: draft.draft_revision_id, publication: publicationId }));

  const scan = await upload(DEMO_SCAN_PATH);
  assert.match(scan.content.replace(/\s/g, ''), /蓝石园开放时间为上午八点/);
  assert.equal(JSON.parse(scan.metadata_json).extraction_method, 'ocr_mixed');
  await admin.getByText('含 OCR 识别内容，可能有错漏，请对照原文件核对。').first().waitFor();
  const downloading = admin.waitForEvent('download');
  await rows.filter({ hasText: scan.title }).first().getByRole('button', { name: '下载原件' }).click();
  const download = await downloading;
  assert.deepEqual(await readFile(await download.path()), await readFile(DEMO_SCAN_PATH));
  const original = `/api/knowledge/${scan.id}/source?revision_id=${encodeURIComponent(scan.draft_revision_id)}`;
  await api(tourist, original, { status: 404 });
  await api(admin, original, { status: 401 });
  await assertDraftHidden(scan, scan.title, 'gateway-ocr-title');
  await assertDraftHidden(scan, '蓝石园开放时间为上午八点', 'gateway-ocr-text');
  assert.deepEqual(blocked, []);
  console.log('OCR PASS', JSON.stringify({ entry: scan.id, sourceVersion: scan.source_document_version_id, draft: scan.draft_revision_id, published: null, downloadedBytesMatch: true }));
  console.log('NETWORK_BLOCKED_COUNT', blocked.length);
} finally {
  await browser.close();
}
