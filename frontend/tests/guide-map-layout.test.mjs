import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const chatView = readFileSync(new URL('../src/views/tourist/ChatView.vue', import.meta.url), 'utf8');
const guideCss = readFileSync(new URL('../src/assets/guide-page.css', import.meta.url), 'utf8');
const mapView = readFileSync(new URL('../src/views/tourist/MapView.vue', import.meta.url), 'utf8');

function mediaBlocks(css, header) {
  const blocks = [];
  let searchFrom = 0;
  while (true) {
    const start = css.indexOf(header, searchFrom);
    if (start < 0) return blocks;
    const open = css.indexOf('{', start);
    assert.ok(open >= 0, `${header} has a block`);
    let depth = 0;
    let end = -1;
    for (let index = open; index < css.length; index++) {
      if (css[index] === '{') depth++;
      else if (css[index] === '}' && --depth === 0) { end = index; break; }
    }
    assert.ok(end > open, `${header} block is terminated`);
    blocks.push(css.slice(open + 1, end));
    searchFrom = end + 1;
  }
}

function ruleBody(source, selectorPattern) {
  const match = source.match(new RegExp(`${selectorPattern}\\s*\\{([^}]*)\\}`));
  assert.ok(match, `rule ${selectorPattern} exists`);
  return match[1];
}

test('desktop map tool gets a non-modal panel that keeps the guide dock clear', () => {
  assert.match(chatView, /class="tool-sheet"\s+:class="\{[^}]*'map-task'\s*:\s*activeTool\s*===\s*'map'/);
  assert.match(chatView, /class="guide-dock"\s+:class="\{[^}]*'map-active'\s*:\s*activeTool\s*===\s*'map'/);
  assert.match(chatView, /const modal = activeTool\.value !== "map" \|\| !desktopToolMedia\.matches;/);

  const desktop = mediaBlocks(guideCss, '@media (min-width: 1000px) and (min-height: 650px)')
    .find(block => block.includes('.tool-sheet.map-task[open]:not(:modal)'));
  assert.ok(desktop, 'desktop map panel breakpoint exists');
  assert.match(ruleBody(desktop, '\\.guide-layout'), /--map-assist-width:\s*345px;/);

  const mapPanel = ruleBody(desktop, '\\.tool-sheet\\.map-task\\[open\\]:not\\(:modal\\)');
  assert.match(mapPanel, /position:\s*absolute;/);
  assert.match(mapPanel, /inset:\s*0 16px auto auto;/);
  assert.match(mapPanel, /z-index:\s*6;/);
  assert.match(mapPanel, /width:\s*min\(720px,\s*calc\(100% - var\(--map-assist-width\) - 56px\)\);/);
  assert.match(mapPanel, /height:\s*calc\(100% - 190px\);/);
  assert.match(mapPanel, /max-height:\s*none;/);
  assert.match(mapPanel, /margin:\s*0;/);

  const dock = ruleBody(desktop, '\\.guide-dock\\.map-active > \\*');
  assert.match(dock, /width:\s*var\(--map-assist-width\);/);
  assert.match(dock, /margin-right:\s*auto;/);
});

test('mobile map opens as a full-screen workspace with a collapsible information panel', () => {
  assert.match(chatView, /class="tool-sheet"\s+:class="\{[^}]*'map-task'\s*:\s*activeTool\s*===\s*'map'/);
  assert.match(mapView, /<details\s+class="map-info-panel">\s*<summary>/);
  assert.ok(mapView.indexOf('class="map-info-panel"') < mapView.indexOf('class="map-info-content"'));
  assert.match(mapView, /<div v-if="selectedSpot" class="map-place-card">[\s\S]*?<strong>\{\{ selectedSpot\.name \}\}<\/strong>[\s\S]*?@click="askGuide"/);

  const mobile = mediaBlocks(guideCss, '@media (max-width: 720px)')
    .find(block => block.includes('.tool-sheet.map-task[open]'));
  assert.ok(mobile, 'mobile map breakpoint exists');
  const mobileMap = ruleBody(mobile, '\\.tool-sheet\\.map-task\\[open\\]');
  assert.match(mobileMap, /width:\s*100%;/);
  assert.match(mobileMap, /height:\s*100dvh;/);
  assert.match(mobileMap, /max-height:\s*100dvh;/);
  assert.match(mobileMap, /border-radius:\s*0;/);

  const landscape = mediaBlocks(guideCss, '@media (max-height: 520px) and (orientation: landscape)')
    .find(block => block.includes('.tool-sheet.map-task[open]'));
  assert.ok(landscape, 'short landscape map breakpoint exists');
  const landscapeMap = ruleBody(landscape, '\\.tool-sheet\\.map-task\\[open\\]');
  assert.match(landscapeMap, /width:\s*100%;/);
  assert.match(landscapeMap, /max-width:\s*100vw;/);
  assert.match(landscapeMap, /height:\s*100dvh;/);
  assert.match(landscapeMap, /max-height:\s*100dvh;/);
  assert.match(landscapeMap, /border-radius:\s*0;/);

  const workspace = ruleBody(mapView, '\\.map-tool\\.map-workspace');
  assert.match(workspace, /position:\s*relative;/);
  assert.match(workspace, /width:\s*100%;/);
  assert.match(workspace, /height:\s*100%;/);
  const stage = ruleBody(mapView, '\\.map-stage');
  assert.match(stage, /position:\s*absolute;/);
  assert.match(stage, /inset:\s*0;/);
  const infoPanel = ruleBody(mapView, '\\.map-info-panel');
  assert.match(infoPanel, /position:\s*absolute;/);
  assert.match(infoPanel, /max-height:/);
  assert.match(infoPanel, /overflow:\s*auto;/);
  assert.match(mapView, /\.map-info-panel:not\(\[open\]\)\s*\{\s*max-height:\s*none;\s*\}/);
});
