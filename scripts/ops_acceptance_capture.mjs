// Run with frontend/node_modules available. Never save browser storage, network logs or secrets.
import { createRequire } from 'node:module';
import { mkdir, writeFile } from 'node:fs/promises';
import { realpathSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(path.join(root, 'frontend/package.json'));
const { chromium } = require('playwright-core');
const { DEMO_SYNTHETIC_CONFIRM, DEMO_ADMIN_PASSWORD, OPS_CAPTURE_BASE, OPS_CAPTURE_DIR, OPS_CAPTURE_PHASE, OPS_CAPTURE_SHA, PLAYWRIGHT_EXECUTABLE_PATH } = process.env;
const fail = message => { throw new Error(message); };
if (DEMO_SYNTHETIC_CONFIRM !== '1' || !DEMO_ADMIN_PASSWORD) fail('explicit synthetic confirmation and password required');
let base;
try { base = new URL(OPS_CAPTURE_BASE); } catch { fail('explicit loopback origin required'); }
if (base.protocol !== 'http:' || base.hostname !== '127.0.0.1' || !base.port || base.pathname !== '/' || base.search || base.hash || base.username || base.password) fail('explicit 127.0.0.1 HTTP origin required');
if (!['baseline', 'final'].includes(OPS_CAPTURE_PHASE) || !/^[a-f0-9]{40}$/.test(OPS_CAPTURE_SHA || '')) fail('phase baseline/final and full SHA required');
if (!OPS_CAPTURE_DIR || !path.isAbsolute(OPS_CAPTURE_DIR)) fail('new absolute output directory required');
const parent = realpathSync(path.dirname(OPS_CAPTURE_DIR));
const target = path.resolve(parent, path.basename(OPS_CAPTURE_DIR));
const checkout = realpathSync(root);
if (target === checkout || target.startsWith(checkout + path.sep)) fail('output must be outside source checkout');
await mkdir(OPS_CAPTURE_DIR, { mode: 0o700 });
const routes = ['dashboard', 'analytics', 'experience-report', 'blind-spots', 'knowledge', 'avatar', 'assets', 'evolution'];
const sizes = [[1366, 768], [1440, 900], [1920, 1080]];
const results = [];
const browser = await chromium.launch({ headless: true, ...(PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: PLAYWRIGHT_EXECUTABLE_PATH } : {}) });
try {
  const context = await browser.newContext({ serviceWorkers: 'block' });
  await context.route('**/*', async route => {
    let u;
    try { u = new URL(route.request().url()); } catch { return route.abort(); }
    if (u.protocol !== 'http:' || u.hostname !== '127.0.0.1' || u.origin !== base.origin) return route.abort();
    return route.continue();
  });
  const page = await context.newPage();
  const requestErrors = new Set();
  const pageErrors = [];
  page.on('response', response => {
    const url = new URL(response.url());
    if (url.origin === base.origin && url.pathname.startsWith('/api/') && response.status() >= 400) {
      requestErrors.add(`${response.status()} ${url.pathname}`);
    }
  });
  page.on('pageerror', error => { pageErrors.push(error.name); });
  await page.goto(`${base.origin}/admin/login`, { waitUntil: 'domcontentloaded' });
  await page.locator('input[type=password]').fill(DEMO_ADMIN_PASSWORD);
  const [login] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === '/api/auth/login'),
    page.getByRole('button', { name: '登录管理后台' }).click(),
  ]);
  if (!login.ok()) fail('isolated demo login failed');
  const { token } = await login.json();
  if (!token) fail('isolated demo token unavailable');
  const health = await context.request.get(`${base.origin}/api/insights/operations/health`, {
    headers: { Authorization: `Bearer ${token}` }, maxRedirects: 0,
  });
  if (!health.ok() || (await health.json()).demo_mode !== true) fail('target did not confirm isolated demo mode');
  await page.waitForURL('**/admin/dashboard');
  for (const [width, height] of sizes) {
    await page.setViewportSize({ width, height });
    for (const route of routes) {
      requestErrors.clear();
      pageErrors.length = 0;
      const entry = { route, width, height, capture: false, demoNoticeVisible: false, horizontalOverflow: null, error: null };
      try {
        await page.goto(`${base.origin}/admin/${route}`, { waitUntil: 'domcontentloaded' });
        await page.locator('.admin-main > *').first().waitFor({ state: 'visible', timeout: 20000 });
        await page.getByText('独立演示环境', { exact: false }).first().waitFor({ state: 'visible', timeout: 10000 });
        entry.demoNoticeVisible = true;
        await page.waitForLoadState('networkidle', { timeout: 10000 });
        await page.evaluate(() => document.fonts.ready.then(() => undefined));
        entry.horizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
        await page.screenshot({ path: path.join(OPS_CAPTURE_DIR, `${route}-${width}x${height}.png`), fullPage: false, animations: 'disabled' });
        entry.capture = true;
      } catch { entry.error = 'capture_or_required_state_failed'; }
      entry.apiErrors = [...requestErrors];
      entry.pageErrors = [...pageErrors];
      results.push(entry);
    }
  }
  await context.close();
} finally {
  await browser.close();
  await writeFile(path.join(OPS_CAPTURE_DIR, 'capture.json'), JSON.stringify({ phase: OPS_CAPTURE_PHASE, source_sha: OPS_CAPTURE_SHA, viewport_only: true, results }, null, 2) + '\n', { mode: 0o600 });
}
if (results.length !== 24 || results.some(r => !r.capture || !r.demoNoticeVisible || r.horizontalOverflow || r.apiErrors.length || r.pageErrors.length)) process.exitCode = 1;
