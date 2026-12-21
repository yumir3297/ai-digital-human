import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, mkdir, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";

const repo = resolve(new URL("../..", import.meta.url).pathname);
const script = resolve(repo, "scripts/package_frontend_release.py");
const py = (args) => spawnSync("python3", [script, ...args], { encoding: "utf8" });

test("showcase packaging requires licensed manifest and rejects internal or residual assets", async () => {
  const root = await mkdtemp(resolve(tmpdir(), "showcase-package-test-"));
  const dist = resolve(root, "dist");
  const output = resolve(root, "release");
  try {
    await mkdir(dist, { recursive: true });
    await writeFile(resolve(dist, "index.html"), "<main>ok</main>");
    let result = py(["--app", "tourist", "--release-id", "test", "--dist", dist, "--output", output, "--source-sha", "abcdef0"]);
    assert.notEqual(result.status, 0);
    await mkdir(resolve(dist, ".vite"), { recursive: true });
    await writeFile(resolve(dist, ".vite/manifest.json"), "{}");
    await writeFile(resolve(dist, "leak.js"), 'const old="/models/a.vrm"');
    result = py(["--app", "tourist", "--release-id", "test", "--dist", dist, "--output", output, "--source-sha", "abcdef0"]);
    assert.notEqual(result.status, 0);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
