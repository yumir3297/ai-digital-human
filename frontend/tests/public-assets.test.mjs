import test from "node:test";
import assert from "node:assert/strict";
import { access, copyFile, mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");

async function fileExists(path) {
  try { await access(path); return true; } catch { return false; }
}

test("licensed public staging is strict by default; internal mode retains legacy assets", async () => {
  const fixtureRoot = await mkdtemp(resolve(tmpdir(), "guide-public-assets-"));
  try {
    await mkdir(resolve(fixtureRoot, "scripts"));
    await mkdir(resolve(fixtureRoot, "node_modules/leaflet"), { recursive: true });
    await copyFile(resolve(root, "node_modules/leaflet/LICENSE"), resolve(fixtureRoot, "node_modules/leaflet/LICENSE"));
    await copyFile(resolve(root, "scripts/prepare-public.mjs"), resolve(fixtureRoot, "scripts/prepare-public.mjs"));
    const publicRoot = resolve(fixtureRoot, "public");
    for (const directory of ["assets/slides", "models", "motions", "offline"]) {
      await mkdir(resolve(publicRoot, directory), { recursive: true });
    }
    for (const file of ["models/hanfu.vrm", "motions/双手挥手欢迎.glb", "assets/bg-scenic.png",
      "assets/slides/灵山大佛.png", "favicon.svg", "recorder-worklet.js", "map-tester.html", "motion-tester.html"]) {
      await writeFile(resolve(publicRoot, file), "synthetic staging fixture");
    }
    const run = (target, mode = "licensed") => {
      const result = spawnSync(process.execPath, ["scripts/prepare-public.mjs", target], { cwd: fixtureRoot, encoding: "utf8", env: { ...process.env, PUBLIC_BUILD_MODE: mode } });
      assert.equal(result.status, 0, result.stderr || result.stdout);
    };
    run("tourist");
    const touristStage = resolve(fixtureRoot, ".public-tourist");
    for (const file of ["models/hanfu.vrm", "motions/双手挥手欢迎.glb", "assets/bg-scenic.png", "assets/slides/灵山大佛.png"]) {
      assert.ok(!(await fileExists(resolve(touristStage, file))), `restricted tourist asset leaked: ${file}`);
    }
    for (const file of ["recorder-worklet.js", "favicon.svg", "licensed-landscape.svg", "offline/map/placeholder-scenic-map.svg"]) assert.ok(await fileExists(resolve(touristStage, file)), `missing safe asset ${file}`);
    assert.ok(await fileExists(resolve(touristStage, "licenses/Leaflet-BSD-2-Clause.txt")));
    for (const file of ["motion-tester.html", "map-tester.html"]) assert.ok(!(await fileExists(resolve(touristStage, file))), `tester leaked: ${file}`);
    run("admin");
    const adminStage = resolve(fixtureRoot, ".public-admin");
    for (const file of ["models/hanfu.vrm", "motions/双手挥手欢迎.glb", "assets/bg-scenic.png"]) {
      assert.ok(!(await fileExists(resolve(adminStage, file))), `restricted admin asset leaked: ${file}`);
    }
    for (const file of ["motion-tester.html", "map-tester.html", "recorder-worklet.js"]) {
      assert.ok(!(await fileExists(resolve(adminStage, file))), `admin leaked ${file}`);
    }
    run("tourist", "internal");
    assert.ok(await fileExists(resolve(fixtureRoot, ".public-tourist/models/hanfu.vrm")));
  } finally {
    await rm(fixtureRoot, { recursive: true, force: true });
  }
});
