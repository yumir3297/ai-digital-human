import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("independent admin app exposes the protected read-only research preview", () => {
  const router = fs.readFileSync(path.join(root, "apps/admin/router.js"), "utf8");
  const app = fs.readFileSync(path.join(root, "apps/admin/App.vue"), "utf8");
  const view = fs.readFileSync(path.join(root, "src/views/admin/EvolutionManage.vue"), "utf8");
  const model = fs.readFileSync(path.join(root, "../backend/app/schemas/dynamic_evolution.py"), "utf8");

  assert.match(router, /path: "\/admin\/evolution"[^\n]*component: EvolutionManage/);
  assert.match(router, /router\.beforeEach\([\s\S]*to\.path\.startsWith\("\/admin"\)/);
  assert.match(app, /path: "\/admin\/evolution", label: "检索研究预览"/);
  assert.match(view, /<h1>检索研究预览<\/h1>/);
  assert.doesNotMatch(view, /发布候选|重建索引/);
  assert.match(model, /optimized: dict\[str, Any\] \| None = None/);
  assert.match(view, /历史通过状态（未验证）/);
  assert.doesNotMatch(view, /rollbackEvolutionRelease|publishEvolutionCandidate/);
});
