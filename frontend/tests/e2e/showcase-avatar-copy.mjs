// Run against locally built licensed sites with synthetic API responses only.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { startStaticServer } from "../../scripts/offline-test-server.mjs";

const tourist = await startStaticServer({ distDir: "dist/tourist" });
const admin = await startStaticServer({ distDir: "dist/admin" });
const browser = await chromium.launch({ headless: true, executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", args: ["--disable-background-networking", "--no-proxy-server"] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, serviceWorkers: "block" });
const origins = new Set([tourist.origin, admin.origin]);
const writes = [];
const errors = [];
let guideName = "";
let avatarConfigs = [{ id: 1, model_path: "/models/hanfu.vrm", voice_type: "lively-female", is_active: true }];
await context.route("**/*", async (route) => {
  const req = route.request();
  const url = new URL(req.url());
  if (!origins.has(url.origin)) return route.abort();
  if (!url.pathname.startsWith("/api/")) return route.continue();
  if (req.method() !== "GET" && url.pathname !== "/api/auth/login") writes.push(`${req.method()} ${url.pathname}`);
  const display = { welcome_text: "合成欢迎语", tourist_settings: { guide_name: guideName, guide_subtitle: "数字人导游" } };
  const fixtures = {
    "/api/auth/login": { token: "synthetic-only" },
    "/api/admin/avatar-configs": avatarConfigs,
    "/api/admin/display-assets": display,
    "/api/visitor-config": { avatar: { model_key: "hanfu", voice_type: "lively-female" }, display },
    "/api/admin/overview": {}, "/api/admin/analytics": [], "/api/insights/qa-trend": { daily_trend: [] },
    "/api/guide/bootstrap": { available: false, enabled: false, demo_enabled: false, catalog: [] },
    "/api/quick-select/bootstrap": { attractions: [] }, "/api/weather/current": { available: false },
    "/api/itinerary/catalog": { routes: [], attractions: [] }, "/api/chat/welcome-audio": {},
  };
  return route.fulfill({ status: url.pathname in fixtures ? 200 : 404, json: fixtures[url.pathname] ?? {} });
});
const page = await context.newPage();
page.on("pageerror", (error) => errors.push(error.message));
try {
  await page.goto(`${tourist.origin}/tourist`);
  await page.waitForURL("**/tourist");
  await page.getByRole("heading", { name: "小灵", exact: true }).waitFor();
  await page.getByRole("img", { name: "原创二维数字人导游小灵" }).waitFor();
  guideName = "合成导游";
  await page.reload();
  await page.getByRole("heading", { name: guideName, exact: true }).waitFor();
  await page.getByRole("img", { name: `原创二维数字人导游${guideName}` }).waitFor();

  await page.goto(admin.origin);
  await page.locator("input[type=password]").fill("synthetic-only");
  await page.getByRole("button", { name: "登录管理后台" }).click();
  await page.waitForURL("**/admin/dashboard");
  await page.getByRole("link", { name: "数字人配置", exact: true }).click();
  const summary = page.locator(".licensed-summary");
  await summary.getByText("清岚", { exact: true }).waitFor();
  assert.equal(await summary.isVisible(), true);
  assert.equal(await summary.getByText("活泼女声", { exact: true }).isVisible(), true);
  assert.equal(await summary.getByText("服务端已保存角色").isVisible(), true);
  await page.getByRole("heading", { name: "分发版形象预览", exact: true }).waitFor();
  assert.equal(await page.getByRole("img", { name: /原创二维数字人导游/ }).count(), 1);
  assert.equal(await page.getByText("保存后应用到游客端回答语音", { exact: true }).count(), 0);
  assert.equal(await page.getByRole("button", { name: "保存数字人配置" }).count(), 0);
  avatarConfigs = [];
  await page.getByRole("button", { name: "刷新配置" }).click();
  await summary.getByText("未读取到启用角色").waitFor();
  await summary.getByText("未读取到启用音色").waitFor();
  await page.getByRole("link", { name: "页面与素材", exact: true }).click();
  await page.getByRole("heading", { name: "页面与素材", exact: true }).waitFor();
  assert.equal(await page.getByText("统一管理游客端视觉资源，支持风景背景与轮播配图的上传替换。").count(), 0);
  assert.equal(await page.locator('input[type="file"]').count(), 0);
  await page.getByRole("heading", { name: "游客端功能模块", exact: true }).waitFor();
  assert.equal(await page.getByRole("button", { name: "添加常用提问", exact: true }).count(), 0);
  assert.deepEqual(writes, []);
  assert.deepEqual(errors, []);
  console.log("PASS licensed synthetic visitor names, desktop summary, empty config and readonly assets");
} finally {
  await browser.close();
  await Promise.all([tourist, admin].map((site) => new Promise((resolve) => { site.server.close(resolve); site.server.closeAllConnections(); })));
}
