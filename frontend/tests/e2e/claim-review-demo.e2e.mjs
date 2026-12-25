// Replay the isolated Python demo's captured SSE through the real tourist UI.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { startStaticServer } from "../../scripts/offline-test-server.mjs";

const [inputPath, outputDir] = process.argv.slice(2);
assert.ok(inputPath && outputDir, "provide the demo JSON and a private output directory");
const run = JSON.parse(readFileSync(inputPath, "utf8"));
assert.equal(run.kind, "independent_synthetic_display_only");
const fixtureCases = ["reviewed-v1", "rejected-condition", "unreviewed-v2", "reviewed-v3"];
assert.deepEqual(Object.keys(run.cases), fixtureCases);

const distDir = fileURLToPath(new URL("../../dist/tourist", import.meta.url));
const { server, origin } = await startStaticServer({ distDir });
let browser;
const rows = [];
try {
  const executablePath = process.env.PLAYWRIGHT_EXECUTABLE_PATH;
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  for (const caseId of fixtureCases) {
    const scenario = run.cases[caseId];
    for (const arm of ["ordinary_rag", "review_demo"]) {
      const data = scenario[arm];
      const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 850 } });
      try {
        const page = await context.newPage();
        let chatRequests = 0;
        await context.route("**/*", async (route) => {
          const url = new URL(route.request().url());
          if (url.origin !== origin) return route.abort();
          if (url.pathname === "/api/chat/stream") {
            assert.equal(route.request().postDataJSON().query, scenario.query);
            chatRequests += 1;
            const body = data.sse_events.map(({ type, data: value }) =>
              `event: ${type}\ndata: ${JSON.stringify(value)}\n\n`).join("");
            return route.fulfill({ status: 200, contentType: "text/event-stream", body });
          }
          return route.continue();
        });
        await page.goto(`${origin}/tourist`);
        await page.getByRole("button", { name: "键盘输入" }).click();
        await page.locator("#tourist-query").fill(scenario.query);
        await page.getByRole("button", { name: "发送问题" }).click();
        const dialog = page.getByRole("dialog", { name: "文字记录" });
        if (!(await dialog.isVisible())) await page.getByRole("button", { name: "文字记录", exact: true }).click();
        const latest = dialog.locator("article.assistant.latest");
        await latest.getByText("这条讲解有帮助吗？").waitFor({ timeout: 10000 });
        assert.equal(chatRequests, 1);
        const citations = latest.locator("cite.citation");
        const count = await citations.count();
        assert.equal(count, data.citation_markers.length, `${caseId}/${arm}: inline citations`);
        const sourceButton = latest.getByRole("button", { name: /查看本条参考资料/ });
        assert.equal(await sourceButton.count(), Number(data.sse_sources.length > 0));
        await page.screenshot({ path: path.join(outputDir, `${caseId}-${arm}.png`) });
        const panel = dialog.getByRole("tabpanel", { name: "参考资料" });
        if (count) {
          await citations.first().click();
          await panel.getByText(data.sse_snippets[0], { exact: true }).waitFor();
          await page.screenshot({ path: path.join(outputDir, `${caseId}-${arm}-source.png`) });
        } else {
          assert.match(await latest.innerText(), /现有资料里还没有明确记载/);
          await dialog.getByRole("tab", { name: "参考资料" }).click();
          await panel.getByText("提问后这里会显示参考资料").waitFor();
        }
        rows.push({
          case_id: caseId, arm, retrieval: data.retrieval.length,
          sse_sources: data.sse_sources.length, generation_input: data.generation_input.length,
          generation_calls: data.generation_calls, text_markers: data.citation_markers.length,
          browser_citations: count, hit_level: data.hit_level,
        });
        console.log(`PASS ${caseId}/${arm}: browser citations=${count}`);
      } finally {
        await context.close();
      }
    }
  }
  writeFileSync(path.join(outputDir, "claim-review-demo-aggregate.json"), JSON.stringify({
    kind: run.kind, browser: browser.version(), transport: "captured SSE replay", rows,
  }, null, 2) + "\n");
} finally {
  await browser?.close();
  await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
}
