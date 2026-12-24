import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

import { resolvePortalEntries } from "../src/composables/portal3d/portalEntries.js";
import { detectInitialQualityTier } from "../src/composables/portal3d/usePortalPerformance.js";
import { sampleTerrainHeight } from "../src/components/portal3d/scene/terrain.js";

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");

test("resolvePortalEntries respects backend module enabled flags, custom titles, and sort order", () => {
  const { primaryEntry, toolEntries, allEntries } = resolvePortalEntries({
    guide_name: "宁灵",
    modules: [
      { id: "quiz", title: "灵山典故", enabled: true, order: 5 },
      { id: "explore", title: "全景赏景", enabled: true, order: 20 },
      { id: "map", title: "实时地图", enabled: false, order: 10 },
      { id: "route", title: "智游路线", enabled: true, order: 15 },
    ],
  });

  assert.equal(primaryEntry.to.path, "/tourist");
  assert.match(primaryEntry.ctaTitle, /宁灵/);
  assert.deepEqual(
    toolEntries.map((item) => [item.id, item.title, item.to?.query?.tool || item.externalHref]),
    [
      ["quiz", "灵山典故", "quiz"],
      ["route", "智游路线", "route"],
      ["explore", "全景赏景", "explore"],
      ["offline", "山径跑酷", "/offline.html"],
    ],
  );
  assert.equal(allEntries.length, 5);
});

test("resolvePortalEntries falls back cleanly to all four default tourist tools plus offline game", () => {
  const { primaryEntry, toolEntries } = resolvePortalEntries(null);
  assert.equal(primaryEntry.to.path, "/tourist");
  assert.deepEqual(
    toolEntries.map((item) => item.id),
    ["explore", "map", "route", "quiz", "offline"],
  );
});

test("sampleTerrainHeight models water basins below zero and elevates mountain/terrace landmarks", () => {
  // Perfume Sea channel under Fivefold Bridges should be submerged below water level (0)
  assert.ok(sampleTerrainHeight(0, 20.5) < -0.3, "Perfume Sea channel should sit below water level");
  // Grand Buddha podium sits elevated above Nine Dragons plaza
  const buddhaY = sampleTerrainHeight(0, -19.5);
  const nineDragonsY = sampleTerrainHeight(0, 10.5);
  assert.ok(buddhaY > nineDragonsY + 3.5, `Buddha podium (${buddhaY}) should rise well above plaza (${nineDragonsY})`);
  // Five Mudras Mandala island rises cleanly out of the Eastern Perfume Sea
  assert.ok(sampleTerrainHeight(22.0, 16.5) > 0.4, "Mandala island must sit above water level");
  // Southwest Mountain Trail peninsula for the offline mini-game rises above water level
  assert.ok(sampleTerrainHeight(-17.5, 18.0) > 0.6, "Mountain trail peninsula must sit above water level");
});

test("detectInitialQualityTier scales cleanly for desktop, mobile, and low-spec devices", () => {
  assert.equal(detectInitialQualityTier({ width: 1920, deviceMemory: 16, cores: 8 }), "high");
  assert.equal(detectInitialQualityTier({ width: 390, deviceMemory: 8, cores: 6 }), "medium");
  assert.equal(detectInitialQualityTier({ width: 390, deviceMemory: 4, cores: 4 }), "low");
});

test("tourist router defaults / to /portal-3d with VITE_ENABLE_PORTAL_3D_HOME=false rollback and preserves /tourist", async () => {
  const touristRouter = await readFile(resolve(frontendRoot, "apps/tourist/router.js"), "utf8");
  const legacyRouter = await readFile(resolve(frontendRoot, "src/router/index.js"), "utf8");
  for (const src of [touristRouter, legacyRouter]) {
    assert.match(src, /path:\s*["']\/portal-3d["']/);
    assert.match(src, /path:\s*["']\/tourist["']/);
    assert.match(src, /VITE_ENABLE_PORTAL_3D_HOME\s*!==\s*["']false["']/);
    assert.match(src, /enablePortalHome\s*\?\s*["']\/portal-3d["']\s*:\s*["']\/tourist["']/);
  }
});
