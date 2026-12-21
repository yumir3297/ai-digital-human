// Same-origin local upgrade test: actual internal and licensed offline artifacts, no production or old profiles.
import assert from 'node:assert/strict';
import { readFile, symlink, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { chromium } from 'playwright-core';
import { startStaticServer } from './scripts/offline-test-server.mjs';

const root = process.argv[2];
const served = path.join(root, 'sw-live');
const next = path.join(root, 'sw-next');
const old = path.join(root, 'src/frontend/dist/tourist');
const licensed = path.join(root, 'release-verification/tourist/current');
const mp = 'offline-precache-manifest.json';
const buildId = async p => JSON.parse(await readFile(path.join(p, mp), 'utf8')).buildId;
const oldId = await buildId(old);
const newId = await buildId(licensed);
assert.notEqual(oldId, newId);
await symlink(old, served);
await symlink(licensed, next);
const staticServer = await startStaticServer({ distDir: served });
const browser = await chromium.launch({
  headless: true, chromiumSandbox: process.env.V6_NATIVE_SANDBOX !== '0',
  executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  args: ['--disable-background-networking', '--no-proxy-server'],
});
const context = await browser.newContext({ serviceWorkers: 'allow' });
const events = [];
const checks = {};
const metaPath = '/offline/map/map-meta.json';
context.on('response', response => {
  const url = new URL(response.url());
  events.push({ origin: url.origin === staticServer.origin ? 'local' : url.origin, path: url.pathname, status: response.status(), fromSW: response.fromServiceWorker() });
});

try {
  const page = await context.newPage();
  await page.goto(staticServer.origin + '/offline.html');
  await page.waitForFunction(async id => Boolean(navigator.serviceWorker.controller) && (await caches.keys()).includes(id), `a5-offline-${oldId}`);
  await page.locator('#open-map').click();
  await page.locator('#map-image').waitFor();
  const before = await page.evaluate(async p => (await (await fetch(p)).json()).status, metaPath);
  assert.equal(before, 'unverified');
  await rename(next, served);
  await page.evaluate(async () => (await navigator.serviceWorker.getRegistration()).update());
  await page.waitForFunction(async id => Boolean((await navigator.serviceWorker.getRegistration())?.waiting) && (await caches.keys()).includes(id), `a5-offline-${newId}`);
  const waiting = await page.evaluate(async p => ({ keys: (await caches.keys()).sort(), status: (await (await fetch(p)).json()).status }), metaPath);
  assert.equal(waiting.status, 'unverified');
  assert.deepEqual(waiting.keys, [`a5-offline-${oldId}`, `a5-offline-${newId}`].sort());
  checks.oldClientAfterSwitch = { before, waiting };
  await page.close();
  const fresh = await context.newPage();
  await fresh.goto(staticServer.origin + '/offline.html');
  await fresh.waitForFunction(async id => Boolean(navigator.serviceWorker.controller) && (await caches.keys()).join() === id, `a5-offline-${newId}`);
  await context.setOffline(true);
  await fresh.reload();
  await fresh.locator('#open-map').click();
  await fresh.getByText(/此竞赛分发版本未包含经核验的景区实景地图/).waitFor();
  const after = await fresh.evaluate(async p => ({ keys: await caches.keys(), meta: await (await fetch(p)).json() }), metaPath);
  assert.deepEqual(after.keys, [`a5-offline-${newId}`]);
  assert.deepEqual(after.meta.tiles, []);
  assert.equal(await fresh.locator('#map-image').isVisible(), false);
  checks.closedOldClientThenOffline = after;
  assert.equal(events.filter(e => e.origin !== 'local').length, 0);
} finally {
  await writeFile(path.join(root, 'sw-results.json'), JSON.stringify({ oldId, newId, checks, events }, null, 2) + '\n');
  console.log(JSON.stringify({ oldId, newId, checks }));
  await browser.close();
  await new Promise(resolve => staticServer.server.close(resolve));
}
