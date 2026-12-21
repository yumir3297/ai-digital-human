import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH});
try { for (const viewport of [{width:390,height:844},{width:844,height:390},{width:1440,height:900}]) {
const page=await browser.newPage({viewport}); await page.route(url=>!['127.0.0.1','localhost'].includes(url.hostname),route=>route.abort());
await page.goto('http://127.0.0.1:15145/tourist'); await page.getByRole('button',{name:'实时地图'}).click();
const map=page.locator('.map-stage'); await map.waitFor(); const box=await map.boundingBox(); const dialog=await page.locator('.tool-sheet').boundingBox();
assert.ok(box.width>200&&box.height>100); if(viewport.width===390||viewport.height===390){assert.ok(Math.abs(dialog.width-viewport.width)<2&&Math.abs(dialog.height-viewport.height)<2,JSON.stringify(dialog));}
await page.screenshot({path:`${process.env.EVIDENCE}/product-map-${viewport.width}.png`});
await page.locator('.map-info-panel summary').click(); assert.ok(await page.locator('.map-info-panel').evaluate(e=>e.open));
await page.getByRole('button',{name:'开启讲解设置'}).click(); await page.waitForTimeout(1000);
console.log('PASS',JSON.stringify({viewport,dialog,box,infoExpanded:true,geoText:await page.locator('.map-geo-tip').allTextContents(),tiles:await page.locator('.leaflet-tile-loaded').count()}));
await page.close(); }} finally {await browser.close();}
