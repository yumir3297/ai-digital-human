import test from "node:test";
import assert from "node:assert/strict";
import { mkdir, writeFile, rm, readFile, stat } from "node:fs/promises";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { makeAppConfig, frontendRoot } from "../vite.shared.js";

const repo = resolve(new URL("../..", import.meta.url).pathname);
const script = resolve(repo, "scripts/package_frontend_release.py");
const py = (args) => spawnSync("python3", [script, ...args], { encoding: "utf8" });

test("Vite module inventory normalizes paths and omits unrendered modules", () => {
  const config = makeAppConfig({ app: "tourist", port: 5173 });
  const plugin = config.build.rollupOptions.output.plugins[0];
  let emitted;
  const frontBase = frontendRoot.replace(/\/$/, "");
  plugin.generateBundle.call({
    emitFile(asset) { emitted = asset; },
  }, {}, {
    "assets/app.js": {
      type: "chunk",
      fileName: "assets/app.js",
      modules: {
        [`${frontBase}/apps/tourist/src/main.js`]: { renderedLength: 10 },
        [`${frontBase}/node_modules/leaflet/src/Leaflet.js`]: { renderedLength: 20 },
        "\0vite/preload-helper.js": { renderedLength: 30 },
        [`\0${frontBase}/node_modules/leaflet/dist/leaflet-src.js?commonjs-es-import`]: { renderedLength: 25 },
        "/outside/absolute/machine/secret.js": { renderedLength: 40 },
        [`${frontBase}/node_modules/vue/dist/vue.js`]: { renderedLength: 0 },
      },
    },
  });
  assert.equal(emitted.fileName, ".vite/module-inventory.json");
  const inventory = JSON.parse(String(emitted.source));
  const modules = inventory.chunks[0].modules;
  assert.deepEqual(modules, [
    "<external>/secret.js",
    "<frontend>/apps/tourist/src/main.js",
    "node_modules/leaflet/src/Leaflet.js",
    "virtual:node_modules/leaflet/dist/leaflet-src.js?commonjs-es-import",
    "virtual:vite/preload-helper.js",
  ]);
  assert.equal(JSON.stringify(inventory).includes(frontBase), false);
  assert.equal(JSON.stringify(inventory).includes("/Users/"), false);
  assert.equal(JSON.stringify(inventory).includes("\\u0000"), false);
});

test("showcase packaging requires licensed manifest and rejects internal or residual assets", async () => {
  const root = resolve(repo, "scripts/tests/fixtures/tourist/showcase-package-test");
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

test("external release is disabled and creates no artifact or dist change", async () => {
  const root = resolve(repo, "scripts/tests/fixtures/tourist/external-gate");
  const mapDir = resolve(root, "assets");
  await rm(root, { recursive: true, force: true });
  await mkdir(resolve(root, ".vite"), { recursive: true });
  await mkdir(mapDir, { recursive: true });
  await writeFile(resolve(root, "index.html"), "<script src=\"/assets/app.js\"></script>");
  await writeFile(resolve(root, ".vite/manifest.json"), JSON.stringify({ entry: { file: "assets/app.js" } }));
  await writeFile(resolve(root, ".vite/module-inventory.json"), JSON.stringify({ format: 1, chunks: [
    { file: "assets/app.js", modules: ["/repo/frontend/node_modules/leaflet/src/Leaflet.js"] },
  ] }));
  await writeFile(resolve(mapDir, "app.js"), "ok");
  const inventoryBefore = await readFile(resolve(root, ".vite/module-inventory.json"), "utf8");
  const appBefore = await readFile(resolve(mapDir, "app.js"), "utf8");
  const output = resolve(repo, "scripts/tests/fixtures/tourist/external-gate-output");
  try {
    const result = py(["--app", "tourist", "--release-id", "notice-test", "--dist", root,
      "--output", output, "--source-sha", "abcdef0", "--purpose", "external"]);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /external distribution is not enabled/);
    assert.equal(await readFile(resolve(root, ".vite/module-inventory.json"), "utf8"), inventoryBefore);
    assert.equal(await readFile(resolve(mapDir, "app.js"), "utf8"), appBefore);
    assert.equal((await stat(resolve(root, "assets/app.js"))).isFile(), true);
    await assert.rejects(stat(output));
  } finally {
    await rm(root, { recursive: true, force: true });
    await rm(output, { recursive: true, force: true });
  }
});

test("hand-edited external release manifest is refused by publisher validation", async () => {
  const root = resolve(repo, "scripts/tests/fixtures/tourist/forged-external");
  await rm(root, { recursive: true, force: true });
  try {
    await mkdir(resolve(root, ".vite"), { recursive: true });
    await writeFile(resolve(root, "index.html"), "ok");
    await writeFile(resolve(root, ".vite/manifest.json"), "{}");
    const release = { app: "tourist", release_id: "forged", build_mode: "licensed-showcase", purpose: "external", showcase_verified: true, production_dependencies: [], third_party_notices: [{ name: "fake", materials: [{ path: "ghost", sha256: "" }] }], provenance: { chunks: { "missing.js": "0".repeat(64) } }, files: { "index.html": "" } };
    await writeFile(resolve(root, "release.json"), JSON.stringify(release));
    const probe = spawnSync("python3", ["-c", `import importlib.util,sys; s=importlib.util.spec_from_file_location('r',sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); m._manifest(__import__('pathlib').Path(sys.argv[2]))`, resolve(repo, "deploy/scripts/static_release.py"), root], { encoding: "utf8" });
    assert.notEqual(probe.status, 0);
    assert.match(probe.stderr, /external distribution is not enabled/);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
