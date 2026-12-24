import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
import { mkdir, realpath } from 'node:fs/promises';
import { dirname, isAbsolute, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

function localOrigin(value) {
  const url = new URL(value);
  assert.ok(url.protocol === 'http:' && url.hostname === '127.0.0.1' && url.port);
  assert.ok(!url.username && !url.password && url.pathname === '/' && !url.search && !url.hash);
  return url.origin;
}

const adminUrl = localOrigin(process.env.DEMO_ADMIN_URL);
const touristUrl = localOrigin(process.env.DEMO_TOURIST_URL);
assert.notEqual(adminUrl, touristUrl);
const password = process.env.DEMO_ADMIN_PASSWORD;
assert.ok(process.env.DEMO_SYNTHETIC_CONFIRM === '1' && password, 'Use a fresh isolated demo and supply its temporary password.');

let captureDir;
if (process.env.DEMO_KNOWLEDGE_CAPTURE_DIR) {
  const requested = process.env.DEMO_KNOWLEDGE_CAPTURE_DIR;
  const repository = await realpath(fileURLToPath(new URL('../../../', import.meta.url)));
  const parent = await realpath(dirname(requested));
  const location = relative(repository, parent);
  assert.ok(isAbsolute(requested) && (location.startsWith('../') || location === '..'), 'Provide a new external screenshot directory with an existing parent.');
  await mkdir(requested, { mode: 0o700 });
  captureDir = requested;
}

const query = '佛光广场夜间灯会何时开始？';
const faqQuery = '演示夜游纸票在哪里领取？';
const source = '本机合成活动公告（仅用于复验）';
const faqSource = '本机合成咨询台手册（仅用于复验）';
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH } : {}) });
const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1440, height: 900 } });
const admin = await context.newPage();
admin.setDefaultTimeout(12_000);
const request = async (path, options = {}) => {
  const result = await admin.request.fetch(`${adminUrl}${path}`, { ...options, maxRedirects: 0 });
  assert.ok(result.ok(), `${path}: HTTP ${result.status()}`);
  return result.json();
};
const capture = async (name) => {
  if (!captureDir) return;
  assert.ok(!new URL(admin.url()).pathname.endsWith('/login'));
  await admin.screenshot({ path: join(captureDir, `${name}.png`), animations: 'disabled' });
};

await context.route('**/*', (route) => {
  const url = new URL(route.request().url());
  return [adminUrl, touristUrl].includes(url.origin) ? route.continue() : route.abort();
});

function event(body, name) {
  const block = body.split(/\r?\n\r?\n/).find(part => part.startsWith(`event: ${name}\n`) || part.startsWith(`event: ${name}\r\n`));
  return block ? JSON.parse(block.split(/\r?\n/).find(line => line.startsWith('data: ')).slice(6)) : null;
}

async function ask(question, { citation, feedback } = {}) {
  const visitor = await browser.newContext({ serviceWorkers: 'block' });
  await visitor.route('**/*', route => new URL(route.request().url()).origin === touristUrl ? route.continue() : route.abort());
  const page = await visitor.newPage();
  try {
    await page.goto(`${touristUrl}/tourist`, { waitUntil: 'domcontentloaded' });
    await page.getByRole('button', { name: '键盘输入' }).click();
    const input = page.locator('#tourist-query');
    await input.fill(question);
    const [response] = await Promise.all([
      page.waitForResponse(r => new URL(r.url()).pathname === '/api/chat/stream' && r.request().method() === 'POST'),
      input.press('Enter'),
    ]);
    assert.ok(response.ok());
    const body = await response.text();
    const done = event(body, 'done');
    assert.ok(done?.chat_log_id > 0 && done.completion === 'complete', 'Saved terminal chat event required.');
    const assistant = page.locator('.msg-item.assistant').last();
    await assistant.locator('.answer-feedback').waitFor();
    if (feedback) {
      const [saved] = await Promise.all([
        page.waitForResponse(r => new URL(r.url()).pathname === '/api/insights/feedback' && r.request().method() === 'POST'),
        assistant.getByRole('button', { name: '有帮助', exact: true }).click(),
      ]);
      assert.ok(saved.ok());
    }
    if (citation) {
      await assistant.getByRole('button', { name: /查看本条参考资料/ }).click();
      await page.locator('#source-log').getByText(citation, { exact: false }).first().waitFor();
    }
    return { ...done, text: await assistant.locator('.msg-bubble').innerText() };
  } finally {
    await visitor.close();
  }
}

async function submitDraft(content, initial = false) {
  const dialog = admin.getByRole('dialog', { name: initial ? '新增知识条目' : '编辑知识条目' });
  if (initial) {
    await dialog.getByRole('combobox').press('Enter');
    await admin.getByRole('option', { name: '实用贴士' }).click();
    await dialog.getByPlaceholder('默认：管理员手动录入').fill(source);
  }
  await dialog.getByPlaceholder('请输入知识内容').fill(content);
  await dialog.getByRole('button', { name: '提交', exact: true }).click();
  await dialog.waitFor({ state: 'hidden' });
}

async function confirmBox(title) {
  const box = admin.getByRole('dialog', { name: title });
  await box.getByRole('button', { name: /^(确定|确认|OK)$/i }).click();
}

try {
  const login = await request('/api/auth/login', { method: 'POST', data: { password } });
  const headers = { Authorization: `Bearer ${login.token}` };
  const health = await request('/api/insights/operations/health', { headers });
  assert.deepEqual([health.status, health.demo_mode], ['ok', true]);
  const detail = result => request(`/api/insights/operations/questions/${result.chat_log_id}`, { headers });
  const entries = () => request('/api/knowledge/', { headers });
  const spotState = async id => (await request(`/api/admin/blind-spots?spot_id=${id}`, { headers }))[0];
  const recheck = async (id, expected, { answer, source: expectedSource, screenshot } = {}) => {
    const local = await context.newPage();
    try {
      await local.goto(`${adminUrl}/admin/blind-spots?spotId=${id}`);
      const [preview] = await Promise.all([
        local.waitForResponse(r => new URL(r.url()).pathname === `/api/admin/blind-spots/${id}/verify` && r.request().method() === 'POST'),
        local.getByRole('button', { name: '核对游客复问', exact: true }).click(),
      ]);
      assert.ok(preview.ok(), `Verification preview: HTTP ${preview.status()}`);
      const candidate = await preview.json();
      if (expectedSource) assert.equal(candidate.result, 'passed');
      const dialog = local.getByRole('dialog', { name: '游客复验结果' });
      await dialog.getByText(expected, { exact: false }).waitFor();
      if (answer) await dialog.getByText(answer, { exact: false }).waitFor();
      if (expectedSource) await dialog.getByRole('list', { name: '回答实际采用的当前出处' }).getByText(expectedSource).waitFor();
      const confirm = dialog.getByRole('button', { name: '确认回答准确并通过复验' });
      if (expectedSource) {
        assert.equal((await spotState(id)).status, 'open');
        await confirm.click();
        await dialog.getByText('复验通过：已确认游客回答及当前出处。').waitFor();
      } else {
        assert.equal(await confirm.count(), 0);
      }
      if (screenshot && captureDir) await local.screenshot({ path: join(captureDir, `${screenshot}.png`), animations: 'disabled' });
      return spotState(id);
    } finally {
      await local.close();
    }
  };
  const initial = await ask(query, { feedback: true });
  const first = await detail(initial);
  assert.equal(first.hit_level, 'rag_insufficient');
  assert.equal(first.origin, 'live');
  assert.equal(first.feedback?.rating, 'positive');
  assert.ok(first.blind_spot_id);
  assert.deepEqual(first.sources, []);

  await admin.goto(`${adminUrl}/admin/login`);
  await admin.locator('#admin-password').fill(password);
  await admin.getByRole('button', { name: '登录管理后台' }).click();
  await admin.waitForURL('**/admin/dashboard');
  await admin.getByText('独立演示环境', { exact: true }).waitFor();
  await admin.getByRole('button', { name: '今日', exact: true }).click();
  await admin.getByRole('link', { name: '查看问答分析' }).click();
  await admin.getByRole('button', { name: new RegExp(query.replace('？', '')) }).first().waitFor();
  const row = admin.getByRole('button', { name: /佛光广场夜间灯会何时开始.*详情/ }).first();
  await row.click();
  await admin.getByText(`问答详情 #${initial.chat_log_id}`).waitFor();
  await admin.getByRole('button', { name: '查看盲区并补录知识' }).click();
  await admin.getByRole('button', { name: '补录知识', exact: true }).click();
  await submitDraft('演练资料：佛光广场夜间灯会在19:30开始。活动为虚构。', true);

  const readEntry = async () => {
    const entry = (await entries()).find(item => item.title === first.normalized_query);
    assert.ok(entry);
    return entry;
  };
  const knowledgeRow = () => admin.getByRole('row').filter({ hasText: first.normalized_query });
  async function publishDraft(entry) {
    await knowledgeRow().getByRole('button', { name: '发布', exact: true }).click();
    const [queued] = await Promise.all([
      admin.waitForResponse(r => new URL(r.url()).pathname === '/api/knowledge-publications/' && r.request().method() === 'POST'),
      confirmBox('审核后发布'),
    ]);
    assert.ok(queued.ok(), `Publication submission: HTTP ${queued.status()}`);
    const job = await queued.json();
    if (job.state !== 'succeeded') {
      const terminal = await admin.waitForResponse(async r => {
        if (new URL(r.url()).pathname !== `/api/knowledge-publications/${job.id}` || !r.ok()) return false;
        return ['succeeded', 'failed'].includes((await r.json()).state);
      }, { timeout: 40_000 });
      assert.equal((await terminal.json()).state, 'succeeded');
    }
    await admin.getByText('发布完成', { exact: true }).waitFor({ timeout: 40_000 });
    const published = await readEntry();
    assert.equal(published.published_revision_id, entry.draft_revision_id);
    return published.published_revision_id;
  }
  assert.equal((await ask(query)).hit_level, 'rag_insufficient');
  const v1 = await publishDraft(await readEntry());
  assert.equal((await spotState(first.blind_spot_id)).verification_version, v1);
  await recheck(first.blind_spot_id, '尚无发布后的非缓存游客复问', { screenshot: '01-before-replay' });
  const published = await ask(query, { citation: source });
  assert.ok(!published.hit_level.startsWith('faq_'));
  assert.match(published.text, /19:30/);
  assert.ok((await detail(published)).sources.some(item => item.revision_id === v1));
  assert.equal((await recheck(first.blind_spot_id, '出处核验通过', { answer: '19:30', source, screenshot: '02-document-pass' })).verification_log_id, published.chat_log_id);

  await knowledgeRow().getByRole('button', { name: '编辑', exact: true }).click();
  await submitDraft('演练资料：佛光广场夜间灯会改在20:00开始。活动为虚构。');
  const stillV1 = await ask(query);
  assert.match(stillV1.text, /19:30/);
  assert.doesNotMatch(stillV1.text, /20:00/);
  const v2 = await publishDraft(await readEntry());
  assert.notEqual(v2, v1);
  const reset = await spotState(first.blind_spot_id);
  assert.deepEqual([reset.verification_version, reset.verification_log_id, reset.status], [v2, null, 'open']);
  await recheck(first.blind_spot_id, '尚无发布后的非缓存游客复问', { screenshot: '03-version-reset' });
  const replacement = await ask(query, { citation: source });
  assert.match(replacement.text, /20:00/);
  assert.ok((await detail(replacement)).sources.some(item => item.revision_id === v2));
  assert.equal((await recheck(first.blind_spot_id, '出处核验通过', { answer: '20:00', source, screenshot: '04-replacement-pass' })).verification_log_id, replacement.chat_log_id);
  await knowledgeRow().getByRole('button', { name: '下架', exact: true }).click();
  await confirmBox('确认下架');
  await knowledgeRow().getByText('已下架', { exact: true }).waitFor();
  assert.equal((await ask(query)).hit_level, 'rag_insufficient');
  const withdrawn = await spotState(first.blind_spot_id);
  assert.deepEqual([withdrawn.verification_version, withdrawn.verification_log_id, withdrawn.status], [null, null, 'open']);
  assert.ok((await detail(published)).sources.some(item => item.revision_id === v1));
  await admin.getByRole('button', { name: '返回来源' }).click();
  await admin.waitForURL(url => url.pathname === '/admin/analytics' && url.searchParams.get('range') === 'today' && url.searchParams.get('logId') === String(initial.chat_log_id));
  await admin.goto(`${adminUrl}/admin/blind-spots?spotId=${first.blind_spot_id}`);
  await admin.getByRole('tabpanel', { name: '待处理' }).getByText('已撤回 · 待重新补录', { exact: true }).waitFor();
  await capture('05-withdrawal');

  const missingFaq = await ask(faqQuery);
  assert.equal(missingFaq.hit_level, 'rag_insufficient');
  const faqSpot = (await detail(missingFaq)).blind_spot_id;
  assert.ok(faqSpot);
  await admin.goto(`${adminUrl}/admin/blind-spots?spotId=${faqSpot}`);
  await admin.getByRole('button', { name: '补充 FAQ', exact: true }).click();
  const faqDialog = admin.getByRole('dialog', { name: '补充 FAQ' });
  await faqDialog.getByPlaceholder('请输入标准答案').fill('合成演练：请在东侧服务台领取纸票。');
  const sourceInput = faqDialog.getByPlaceholder('输入来源后回车添加');
  await sourceInput.fill(faqSource);
  await sourceInput.press('Enter');
  await faqDialog.getByRole('button', { name: '核对后保存 FAQ' }).click();
  await faqDialog.waitFor({ state: 'hidden' });
  await admin.getByRole('tabpanel', { name: '待处理' }).getByText('已发布 · 待复验', { exact: true }).waitFor();
  // Exercise a completed real tourist request that bypasses FAQ under scoped
  // image context. The browser changes the request only; the server must still
  // produce and persist the answer and refuse it as evidence for this FAQ.
  const failedVisitor = await browser.newContext({ serviceWorkers: 'block' });
  try {
    const failed = await failedVisitor.request.post(`${touristUrl}/api/chat/stream`, { data: {
      query: faqQuery, session_id: 'knowledge-browser-unverified-image', text_only: true,
      vision_context: { scene_summary: '只用于隔离演示的未确认照片' },
    } });
    assert.ok(failed.ok());
    const failedDone = event(await failed.text(), 'done');
    assert.ok(failedDone?.chat_log_id > 0 && !failedDone.hit_level.startsWith('faq_'));
    assert.equal((await recheck(faqSpot, '复验未通过', { screenshot: '06-faq-failure' })).verification_log_id, failedDone.chat_log_id);
  } finally {
    await failedVisitor.close();
  }
  const faq = await ask(faqQuery, { citation: faqSource });
  assert.equal(faq.hit_level, 'faq_exact');
  assert.match(faq.text, /东侧服务台/);
  assert.equal((await recheck(faqSpot, '出处核验通过', { answer: '东侧服务台', source: faqSource, screenshot: '07-faq-pass' })).verification_log_id, faq.chat_log_id);
  const research = await request('/api/evolution/overview', { headers });
  assert.equal(research.sample_count, 0);
  console.log(`PASS: browser blind spot ${first.blind_spot_id} → review → ${v1} → ${v2} → withdrawal; FAQ ${faqSpot}; feedback excluded from research.`);
} finally {
  await browser.close();
}
