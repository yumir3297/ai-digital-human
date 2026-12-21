// Copy into the private archive's frontend/ (for its own installed dependencies).
import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import path from 'node:path';
import { chromium } from 'playwright-core';
import { startStaticServer } from './scripts/offline-test-server.mjs';

const root = process.argv[2];
const serve = app => startStaticServer({ distDir: path.join(root, 'release-verification', app, 'current') });
const tourist = await serve('tourist');
const admin = await serve('admin');
const browser = await chromium.launch({
  headless: true, chromiumSandbox: process.env.V6_NATIVE_SANDBOX !== '0',
  executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  args: ['--disable-background-networking', '--no-proxy-server', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'],
});
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, serviceWorkers: 'block' });
const origins = new Set([tourist.origin, admin.origin]);
const events = [];
const errors = [];
const mutations = [];
const checks = {};
const site = url => new URL(url).origin === tourist.origin ? 'tourist' : 'admin';
const customAsset = '/ui-assets/showcase-v6-synthetic-background.svg';
const oldWelcome = '合成验收：这是已有运营欢迎语';
const oldBrand = '合成验收：这是已有品牌';
const answer = '这里是仅由本机合成接口返回的景区说明。';
const display = {
  tourist_background: { asset_url: customAsset, file_name: 'showcase-v6-synthetic-background.svg' },
  welcome_text: oldWelcome,
  tourist_settings: { brand_name: oldBrand, edge_blur: 27 },
};
let answerRelease;
const pendingAnswer = new Promise(resolve => { answerRelease = resolve; });
const wav = Buffer.alloc(44 + 24000 * 2 * 2);
wav.write('RIFF'); wav.writeUInt32LE(wav.length - 8, 4); wav.write('WAVEfmt ', 8);
wav.writeUInt32LE(16, 16); wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22);
wav.writeUInt32LE(24000, 24); wav.writeUInt32LE(48000, 28);
wav.writeUInt16LE(2, 32); wav.writeUInt16LE(16, 34);
wav.write('data', 36); wav.writeUInt32LE(wav.length - 44, 40);

context.on('response', r => {
  const u = new URL(r.url());
  if (origins.has(u.origin)) events.push({ site: site(u), path: u.pathname, method: r.request().method(), status: r.status(), type: r.request().resourceType() });
});
context.on('requestfailed', r => {
  const u = new URL(r.url());
  if (origins.has(u.origin)) events.push({ site: site(u), path: u.pathname, method: r.method(), failure: r.failure()?.errorText });
});
await context.route('**/*', async route => {
  const req = route.request();
  const u = new URL(req.url());
  const p = u.pathname;
  const json = (body, status = 200) => route.fulfill({ status, json: body });
  if (!origins.has(u.origin)) {
    events.push({ blockedOrigin: u.origin, path: p, method: req.method() });
    return route.abort();
  }
  if (p === '/health') return json({ status: 'ok' });
  if (p === customAsset) return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>' });
  if (p.startsWith('/api/')) {
    if (p === '/api/auth/login') {
      assert.equal(req.postDataJSON().password, 'synthetic-browser-v6');
      return json({ token: 'synthetic-v6-browser-only' });
    }
    if (site(u) === 'admin') assert.equal(req.headers().authorization, 'Bearer synthetic-v6-browser-only');
    if (p === '/api/admin/overview') return json({ knowledge_count: 1, faq_count: 0, chunk_count: 0, route_count: 0 });
    if (p === '/api/admin/analytics') return json([]);
    if (p === '/api/insights/qa-trend') return json({ daily_trend: [] });
    if (p === '/api/admin/display-assets') return json(display);
    if (p === '/api/admin/display-assets/tourist-settings') {
      mutations.push({ path: p, body: req.postDataJSON() });
      return json({ tourist_settings: req.postDataJSON() });
    }
    if (p === '/api/visitor-config') return json({ avatar: {model_key: 'hanfu', voice_type: 'lively-female'}, display });
    if (p === '/api/guide/bootstrap') return json({ available: false, enabled: false, demo_enabled: false, catalog: [] });
    if (p === '/api/quick-select/bootstrap') return json({ attractions: [] });
    if (p === '/api/weather/current') return json({ available: false, weather: null, alert: null, air: null });
    if (p === '/api/itinerary/catalog') return json({ routes: [], attractions: [] });
    if (p === '/api/chat/welcome-audio') return json({});
    if (p === '/api/chat/stream') {
      await pendingAnswer;
      const sse = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
      return route.fulfill({ contentType: 'text/event-stream', body: sse('text', { text: answer, is_complete: true })
        + sse('audio', { base64: wav.toString('base64'), duration_ms: 2000, provider: 'v6_synthetic', text: answer })
        + sse('done', { completion: 'complete', chat_log_id: 1 }) });
    }
    if (p === '/api/asr/transcribe') return json({ text: '合成麦克风测试', confidence: 0.6, needs_confirmation: true });
    if (req.method() === 'GET') return json({ detail: 'unmodeled V6 fixture GET' }, 404);
    throw new Error(`Unexpected API write: ${req.method()} ${p}`);
  }
  return route.continue();
});

const page = await context.newPage();
const config = await context.newPage();
for (const p of [page, config]) {
  p.setDefaultTimeout(10000);
  p.on('pageerror', e => errors.push(e.message));
}
const shot = (p, name) => p.screenshot({ path: path.join(root, `showcase-v6-${name}.png`) });
const initAvatar = '.avatar-display';
try {
  checks.chromium = browser.version();
  const configResponse = page.waitForResponse(r => r.url().endsWith('/api/visitor-config') && r.ok());
  await page.goto(tourist.origin);
  await page.waitForURL('**/tourist');
  await configResponse;
  await page.locator(`${initAvatar}.state-idle svg`).waitFor();
  await page.getByRole('link', { name: `${oldBrand}首页` }).waitFor();
  const background = await page.locator('.scenic-bg-img').evaluate(el => getComputedStyle(el).backgroundImage);
  assert.equal(new URL(background.slice(5, -2)).pathname, '/licensed-landscape.svg');
  assert.equal(await page.locator('.avatar-stage canvas').count(), 0);
  checks.touristDefault = { background: '/licensed-landscape.svg', title: await page.locator('.scene-heading h1').innerText(), state: 'idle' };
  await shot(page, 'tourist');

  await page.getByRole('button', { name: '语音提问' }).click();
  await page.locator(`${initAvatar}.state-listening`).waitFor();
  await page.getByText('正在聆听', { exact: true }).waitFor();
  await page.reload(); // End fake capture without involving voice transcription in the text test.
  await page.getByRole('button', { name: '键盘输入' }).click();
  await page.locator('#tourist-query').fill('请介绍合成测试景区');
  await page.locator('#tourist-query').press('Enter');
  await page.locator(`${initAvatar}.state-thinking .eye-pupil`).first().waitFor();
  answerRelease();
  const speakingPath = page.locator(`${initAvatar}.state-speaking .avatar-mouth.speaking .mouth`);
  await speakingPath.waitFor();
  checks.speakingPathAnimation = await speakingPath.evaluate(el => getComputedStyle(el).animationName);
  const stop = page.getByRole('button', { name: '停止讲解' });
  if (await stop.isVisible()) await stop.click();
  await page.getByRole('button', { name: '语音提问' }).waitFor();
  const stateAfterAudio = await page.locator(initAvatar).getAttribute('class');
  if (!await page.locator('#guide-transcript').isVisible()) await page.getByRole('button', { name: '文字记录' }).click();
  await page.getByRole('tabpanel', { name: '对话记录' }).getByText(answer, { exact: true }).waitFor();
  await page.getByRole('button', { name: '收起文字记录' }).click();
  checks.touristStates = ['idle', 'listening (fake mic)', 'thinking (delayed SSE)', 'speaking (silent PCM fixture)', stateAfterAudio];

  await page.getByRole('button', { name: '实时地图' }).click();
  const map = page.locator('.map-canvas.leaflet-container');
  await map.locator('.leaflet-overlay-pane svg path').first().waitFor();
  const markerCount = await map.locator('.map-pin').count();
  assert.ok(markerCount > 0);
  await map.locator('.leaflet-control-zoom-in').click();
  await page.getByRole('button', { name: '景区颜色' }).click();
  assert.equal(await page.getByRole('button', { name: '景区颜色' }).getAttribute('aria-pressed'), 'true');
  assert.equal(await page.locator('.leaflet-tile').count(), 0);
  assert.equal(await page.getByRole('group', { name: '底图切换' }).count(), 0);
  checks.onlineMap = { markerCount, tileCount: 0, zoomAndColor: true };
  await shot(page, 'map');
  await page.getByRole('button', { name: '收起导览工具' }).click();
  await page.getByRole('button', { name: '景点探索' }).click();
  await page.locator('.guide-tool-content').waitFor();
  await page.getByRole('button', { name: '收起导览工具' }).click();

  await config.goto(admin.origin);
  await config.waitForURL('**/admin/login?**');
  await config.locator('input[type=password]').fill('synthetic-browser-v6');
  await config.getByRole('button', { name: '登录管理后台' }).click();
  await config.waitForURL('**/admin/dashboard');
  await config.getByRole('link', { name: '数字人配置' }).click();
  await config.waitForURL('**/admin/avatar');
  await config.locator(`${initAvatar}.state-idle svg`).first().waitFor();
  assert.equal(await config.locator('.preview-canvas-wrapper canvas,.model-card').count(), 0);
  assert.equal(await config.getByRole('button', { name: '试听真实音色' }).count(), 0);
  const avatarLabels = await config.locator('.stat-value').allInnerTexts();
  const save = config.getByRole('button', { name: '保存数字人配置' });
  const reset = config.getByRole('button', { name: '恢复默认' });
  assert.equal(await save.isEnabled(), true);
  assert.equal(await reset.isEnabled(), true);
  const html = await config.locator('.avatar-admin-layout').innerText();
  await save.click();
  await reset.click();
  assert.equal(await config.locator('.avatar-admin-layout').innerText(), html);
  assert.equal(events.filter(e => /avatar-configs|avatar-voice-preview/.test(e.path || '')).length, 0);
  checks.adminAvatar = { count2D: await config.locator(initAvatar).count(), avatarLabels, saveAndResetEnabledButNoOp: true };
  await shot(config, 'admin-avatar');

  await config.getByRole('link', { name: '页面与素材' }).click();
  await config.waitForURL('**/admin/assets');
  await config.getByText('分发展示版本使用内置原创 SVG 背景；后台自定义背景不发送、不预览。').waitFor();
  assert.equal(await config.locator('input[type=file],img[alt="游客端背景预览"]').count(), 0);
  await config.getByRole('button', { name: '刷新配置' }).click();
  assert.equal(events.filter(e => e.path === '/api/admin/display-assets').length, 0);
  const shown = { welcome: await config.locator('.welcome-display').innerText(), brand: await config.locator('.settings-field input').first().inputValue() };
  assert.notEqual(shown.welcome, oldWelcome);
  assert.notEqual(shown.brand, oldBrand);
  const [settingsResponse] = await Promise.all([
    config.waitForResponse(r => r.url().endsWith('/api/admin/display-assets/tourist-settings') && r.ok()),
    config.getByRole('button', { name: '保存游客端设置' }).click(),
  ]);
  assert.equal(settingsResponse.request().method(), 'PUT');
  assert.equal(mutations[0].body.brand_name, shown.brand);
  assert.equal(mutations[0].body.edge_blur, 20);
  checks.adminDisplay = { shown, fixture: { brand: oldBrand, welcome: oldWelcome, edgeBlur: 27 }, saved: { brand: mutations[0].body.brand_name, edgeBlur: mutations[0].body.edge_blur }, noCustomInputs: true, readExistingAfterRefresh: false };
  await shot(config, 'admin-display');

  const off = await context.newPage();
  await off.goto(tourist.origin + '/offline.html');
  await off.locator('#open-map').click();
  await off.locator('#map-dialog').waitFor();
  checks.offlinePageWithSWBlocked = await off.locator('#map-dialog').innerText();
  await shot(off, 'offline-map');
  assert.deepEqual(errors, []);
  assert.equal(events.filter(e => e.path === customAsset || e.blockedOrigin || /\/models\/|\/motions\/|\/assets\/slides\/|\.(vrm|glb|vrma|webp|mp3|ttf|png)(?:$|\?)/i.test(e.path || '')).length, 0);
  assert.equal(events.filter(e => e.status >= 400 && !e.path.startsWith('/api/')).length, 0);
  checks.pass = true;
} finally {
  await writeFile(path.join(root, 'browser.json'), JSON.stringify({checks, errors, events}, null, 2) + '\n');
  console.log(JSON.stringify({checks, errors}));
  answerRelease();
  await browser.close();
  await Promise.all([tourist, admin].map(h => new Promise(resolve => { h.server.close(resolve); h.server.closeAllConnections(); })));
}
