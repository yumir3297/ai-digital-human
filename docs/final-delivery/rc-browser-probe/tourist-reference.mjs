import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { chromium } from 'playwright-core';

const { ADMIN_URL, TOURIST_URL, CHROME, RC_EVIDENCE_DIR } = process.env;
assert.equal(process.env.DEMO_SYNTHETIC_CONFIRM, '1');
assert.equal(TOURIST_URL, 'http://guide.localhost:15144');
assert.equal(ADMIN_URL, 'http://admin.localhost:18144');
assert.ok(CHROME && RC_EVIDENCE_DIR);
assert.ok(process.env.ADMIN_PASSWORD === 'synthetic', 'P4 synthetic administrator required');

const title = '合成导入景点';
const query = `${title}是什么？`;
const spot = 'synthetic-docx-gateway';
const result = { phase: 'launch', checks: {}, blockedRequests: 0 };
const browser = await chromium.launch({
  headless: true,
  executablePath: CHROME,
  args: ['--disable-background-networking', '--no-proxy-server', '--host-resolver-rules=MAP guide.localhost 127.0.0.1, MAP admin.localhost 127.0.0.1'],
});

// Observe the same reader the app uses. Do not clone, inject, delay, reissue,
// or substitute the response. Only frame types, timings and minimal source
// identifiers persist in evidence; the app receives the original read result.
function installReadObserver(expectedQuery) {
  const originalFetch = window.fetch;
  window.rcStream = null;
  window.fetch = async function (input, options) {
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    if (url.origin !== location.origin || url.pathname !== '/api/chat/stream' || options?.method !== 'POST') {
      return Reflect.apply(originalFetch, this, arguments);
    }
    let query;
    try { query = JSON.parse(options.body).query; } catch { /* not this request */ }
    if (query !== expectedQuery) return Reflect.apply(originalFetch, this, arguments);
    if (window.rcStream) {
      window.rcStream.duplicateRequests++;
      return Reflect.apply(originalFetch, this, arguments);
    }
    const start = performance.now();
    const elapsed = () => Math.round((performance.now() - start) * 100) / 100;
    const trace = window.rcStream = { duplicateRequests: 0, frames: [], reads: [] };
    const response = await Reflect.apply(originalFetch, this, arguments);
    trace.status = response.status;
    trace.contentType = response.headers.get('content-type')?.split(';')[0].trim().toLowerCase();
    trace.headersMs = elapsed();
    if (!response.body) return response;

    const getReader = response.body.getReader.bind(response.body);
    response.body.getReader = (...readerArgs) => {
      const reader = getReader(...readerArgs);
      const read = reader.read.bind(reader);
      const decoder = new TextDecoder();
      let buffer = '';
      reader.read = async (...readArgs) => {
        const item = await read(...readArgs);
        const ms = elapsed();
        if (item.done) {
          trace.eofMs = ms;
          trace.unframedTail = Boolean((buffer + decoder.decode()).trim());
          return item;
        }
        trace.reads.push({ ms, bytes: item.value.byteLength });
        buffer += decoder.decode(item.value, { stream: true });
        // Normalize complete lines only after finding a delimiter, so CRLF
        // split between browser reads does not make an extra newline.
        for (let match; (match = /(?:\r\n|\n)(?:\r\n|\n)/.exec(buffer));) {
          const block = buffer.slice(0, match.index);
          buffer = buffer.slice(match.index + match[0].length);
          const lines = block.split(/\r?\n/);
          const data = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5).replace(/^ /, ''));
          if (!data.length) continue; // protocol comments and keepalives
          const type = lines.find(line => line.startsWith('event:'))?.slice(6).trim() || 'message';
          const frame = { type, ms, read: trace.reads.length };
          trace.frames.push(frame);
          try {
            const payload = JSON.parse(data.join('\n'));
            if (type === 'done') {
              frame.completion = payload.completion;
              frame.degraded = payload.degraded === true;
            } else if (type === 'text' || type === 'text_chunk') {
              const value = type === 'text_chunk' ? payload.token : payload.text;
              frame.characters = typeof value === 'string' ? value.trim().length : 0;
            } else if (type === 'sources') {
              frame.docs = payload.docs.map(({ title, entry_id, revision_id, evidence_id }) => ({ title, entry_id, revision_id, evidence_id }));
            }
          } catch {
            frame.invalidPayload = true;
          }
        }
        return item;
      };
      return reader;
    };
    return response;
  };
}

async function openContext() {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, serviceWorkers: 'block' });
  await context.route('**/*', route => {
    const { origin } = new URL(route.request().url());
    if ([ADMIN_URL, TOURIST_URL].includes(origin)) return route.continue();
    result.blockedRequests++;
    return route.abort();
  });
  return context;
}

async function askAndObserve(page, run) {
  await page.getByRole('button', { name: '键盘输入' }).click();
  await page.getByRole('textbox', { name: '向数字人导游提问' }).fill(query);
  await page.getByRole('button', { name: '发送问题' }).click();
  try {
    await page.waitForFunction(() => window.rcStream?.eofMs !== undefined, null, { timeout: 30_000 });
  } finally {
    run.sse = await page.evaluate(() => window.rcStream);
  }
  const trace = run.sse;
  assert.equal(trace.status, 200);
  assert.equal(trace.contentType, 'text/event-stream');
  assert.equal(trace.duplicateRequests, 0);
  assert.equal(trace.unframedTail, false);
  assert.ok(trace.frames.every(frame => !frame.invalidPayload && frame.type !== 'error'));
  const first = trace.frames[0];
  const terminal = trace.frames.at(-1);
  assert.equal(first?.type, 'status');
  assert.ok(trace.frames.some(frame => frame.type === 'text' && frame.characters > 0));
  assert.equal(trace.frames.filter(frame => frame.type === 'done').length, 1);
  assert.equal(terminal.type, 'done');
  assert.equal(terminal.completion, 'complete');
  const docs = trace.frames.filter(frame => frame.type === 'sources').flatMap(frame => frame.docs);
  const source = docs.find(doc => doc.title === title && doc.revision_id === result.publishedRevision);
  assert.ok(source, 'actual UI request did not cite the synthetic published revision');
  const text = trace.frames.find(frame => (frame.type === 'text' || frame.type === 'text_chunk') && frame.characters > 0);
  run.interval = {
    firstBusinessFrame: first.type,
    firstBusinessFrameMs: first.ms,
    firstTextFrame: text.type,
    firstTextMs: text.ms,
    terminalMs: terminal.ms,
    firstFrameToDoneMs: Math.round((terminal.ms - first.ms) * 100) / 100,
    firstTextToDoneMs: Math.round((terminal.ms - text.ms) * 100) / 100,
    firstFrameAndDoneDifferentReads: first.read !== terminal.read,
    firstTextAndDoneDifferentReads: text.read !== terminal.read,
    observation: text.read !== terminal.read ? 'answer-before-terminal-in-distinct-browser-reads' : 'answer-and-terminal-coalesced-in-browser-read',
  };
  return source;
}

try {
  result.chromium = browser.version();
  result.phase = 'tourist desktop entry';
  const context = await openContext();
  const page = await context.newPage();
  await page.addInitScript(installReadObserver, query);
  const shot = (name) => page.screenshot({ path: join(RC_EVIDENCE_DIR, `${name}.png`) });
  await page.goto(TOURIST_URL);
  await page.waitForURL('**/tourist');
  await page.getByRole('img', { name: /^原创二维数字人导游/ }).waitFor();
  assert.equal(await page.locator('.avatar-stage canvas').count(), 0);
  await shot('judge-tourist-desktop');
  result.checks.entryAnd2D = true;

  result.phase = 'synthetic published catalog';
  const bootstrap = await page.evaluate(async (spotCode) => {
    const response = await fetch('/api/guide/bootstrap');
    if (!response.ok) throw new Error(`Catalog HTTP ${response.status}`);
    const { enabled, demo_enabled, catalog } = await response.json();
    return { enabled, demo_enabled, published: catalog?.find(item => item.spot_code === spotCode) };
  }, spot);
  assert.equal(bootstrap.enabled, true);
  assert.equal(bootstrap.demo_enabled, false);
  const { published } = bootstrap;
  assert.equal(published?.title, title);
  assert.ok(published.published_revision_id);
  result.publishedRevision = published.published_revision_id;

  result.phase = 'click question and consume actual SSE';
  const source = await askAndObserve(page, result);
  result.checks.clickAndCompleteStream = true;

  result.phase = 'visible answer and answer-specific references';
  const transcript = page.getByRole('dialog', { name: '文字记录' });
  if (!await transcript.isVisible()) await page.getByRole('button', { name: '文字记录', exact: true }).click();
  await transcript.getByRole('tab', { name: '对话', exact: true }).click();
  const chat = transcript.getByRole('tabpanel', { name: '对话记录' });
  await chat.getByText(query, { exact: true }).waitFor();
  const answer = chat.locator('article.assistant').filter({ has: page.getByRole('button', { name: /^查看本条参考资料/ }) });
  await answer.locator('.msg-bubble').waitFor();
  assert.ok((await answer.locator('.msg-bubble').innerText()).trim());
  await shot('judge-tourist-answer');
  const references = transcript.getByRole('tabpanel', { name: '参考资料' });
  const expectedReference = references.locator('li.source-item').filter({ hasText: title });
  await answer.getByRole('button', { name: /^查看本条参考资料/ }).click();
  await expectedReference.getByRole('heading', { name: new RegExp(title) }).waitFor();
  await expectedReference.getByText(/synthetic\.docx/, { exact: false }).first().waitFor();
  await shot('judge-tourist-reference');
  const id = /^证据(\d+)$/.exec(source.evidence_id)?.[1];
  assert.ok(id, 'target source has no numbered evidence identifier');
  await transcript.getByRole('tab', { name: '对话', exact: true }).click();
  const inlineCitation = answer.locator(`cite.citation[data-evidence-id="${id}"]`);
  if (await inlineCitation.count()) {
    await inlineCitation.click();
    await expectedReference.waitFor();
    assert.match(await expectedReference.getAttribute('class'), /\bhighlight\b/);
    result.inlineCitation = 'clicked-and-highlighted';
  } else {
    result.inlineCitation = 'not-rendered-for-this-answer';
  }
  await transcript.getByRole('button', { name: '收起文字记录' }).click();
  result.checks.visibleAnswerSpecificReference = true;

  result.phase = 'judge explore, map and mobile viewport';
  await page.getByRole('button', { name: '讲解辅助', exact: true }).click();
  await page.getByRole('button', { name: '情境导览', exact: true }).click();
  const cass = page.getByRole('region', { name: '情境自适应导览' });
  await cass.getByRole('option', { name: title, exact: true }).waitFor({ state: 'attached' });
  assert.equal(await cass.getByRole('button', { name: '演示预警抢占' }).count(), 0);
  await page.getByRole('button', { name: '讲解辅助', exact: true }).click();
  result.checks.simulatedWarningDefaultDisabled = true;
  await page.getByRole('button', { name: '景点探索' }).click();
  await page.locator('.guide-tool-content').waitFor();
  await page.getByRole('button', { name: '收起导览工具' }).click();
  await page.getByRole('button', { name: '实时地图' }).click();
  const map = page.locator('.map-canvas.leaflet-container');
  await map.locator('.leaflet-overlay-pane svg path').first().waitFor();
  assert.ok(await map.locator('.map-pin').count());
  assert.equal(await map.locator('.leaflet-tile').count(), 0);
  await page.setViewportSize({ width: 390, height: 844 });
  const mapDialog = page.getByRole('dialog', { name: /地图/ });
  const bounds = await mapDialog.boundingBox();
  assert.ok(bounds && bounds.width >= 388 && bounds.height >= 842, 'map not full-screen at the mobile viewport');
  await shot('judge-tourist-map-mobile');
  result.checks.exploreAndSchematicMap = { viewport: '390×844', nativeMobileDevice: false };

  result.phase = 'judge offline landing: notices only, SW disabled';
  const offline = await context.newPage();
  await offline.goto(`${TOURIST_URL}/offline.html`);
  await offline.locator('#open-map').click();
  await offline.locator('#map-dialog').getByText(/未包含经核验的景区实景地图/).waitFor();
  await offline.screenshot({ path: join(RC_EVIDENCE_DIR, 'judge-offline-map-notice.png') });
  await offline.locator('[data-close-map]').click();
  await offline.locator('#open-help').click();
  await offline.locator('#contacts').getByText('景区联系电话尚未配置，请向附近工作人员求助。', { exact: true }).waitFor();
  assert.equal(await offline.locator('#contacts .contact-card').count(), 0);
  assert.equal(await offline.locator('#contacts a[href^="tel:"]').count(), 0);
  result.checks.offlineLandingNotices = true;

  result.phase = 'judge admin readonly settings';
  const admin = await context.newPage();
  await admin.goto(ADMIN_URL);
  await admin.locator('input[type=password]').fill(process.env.ADMIN_PASSWORD);
  await admin.getByRole('button', { name: '登录管理后台' }).click();
  await admin.waitForURL('**/admin/dashboard');
  let settingsWrites = 0;
  admin.on('request', request => {
    const { pathname } = new URL(request.url());
    if (/^\/api\/admin\/(avatar-configs|display-assets)/.test(pathname) && request.method() !== 'GET') settingsWrites++;
  });
  await admin.getByRole('link', { name: '数字人配置' }).click();
  await admin.getByText(/只读查看服务端角色和音色/).waitFor();
  await admin.getByRole('img', { name: /^原创二维数字人导游/ }).first().waitFor();
  assert.equal(await admin.getByRole('button', { name: '保存数字人配置' }).count(), 0);
  await admin.screenshot({ path: join(RC_EVIDENCE_DIR, 'judge-admin-avatar.png') });
  await admin.getByRole('link', { name: '页面与素材' }).click();
  await admin.getByText(/后台自定义背景不发送、不预览/).waitFor();
  assert.equal(await admin.locator('input[type=file]').count(), 0);
  assert.equal(await admin.getByRole('button', { name: '保存游客端设置' }).count(), 0);
  assert.equal(settingsWrites, 0);
  result.checks.adminReadonlySettings = true;

  result.phase = 'two additional normal SSE runs';
  result.repeatRuns = [];
  for (let number = 2; number <= 3; number++) {
    const run = { number };
    result.repeatRuns.push(run);
    const fresh = await openContext();
    try {
      const guest = await fresh.newPage();
      await guest.addInitScript(installReadObserver, query);
      await guest.goto(TOURIST_URL);
      await guest.waitForURL('**/tourist');
      await askAndObserve(guest, run);
    } finally {
      await fresh.close();
    }
  }
  assert.equal(result.blockedRequests, 0);
  result.phase = 'passed';
  console.log('RC TOURIST REFERENCE PASS', JSON.stringify({ intervals: [result.interval, ...result.repeatRuns.map(run => run.interval)], inlineCitation: result.inlineCitation }));
} finally {
  await browser.close();
  await writeFile(join(RC_EVIDENCE_DIR, 'rc-tourist-reference.json'), `${JSON.stringify(result, null, 2)}\n`);
}
