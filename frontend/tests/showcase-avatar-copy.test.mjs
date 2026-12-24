import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (path) => readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");

test("licensed avatar distinguishes saved server configuration from the local stand-in", () => {
  const admin = read("views/admin/AvatarConfig.vue");
  const css = read("assets/admin-workbench.css");
  assert.match(admin, /服务端已保存角色/);
  assert.match(admin, /服务端已保存音色/);
  assert.match(admin, /未读取到启用角色/);
  assert.match(admin, /v-if="licensedBuild"[^>]*licensed-preview[\s\S]*?分发版形象预览/);
  assert.equal(admin.match(/<AvatarDisplay\b/g)?.length, 1);
  assert.match(admin, /<article v-else class="panel-card avatar-workbench">[\s\S]*?保存后应用到游客端回答语音/);
  assert.match(css, /\.avatar-admin-layout > \.stat-grid\.licensed-summary\s*\{\s*display:\s*grid/);
});

test("licensed visitor name and accessible image label use the same visible name", () => {
  const chat = read("views/tourist/ChatView.vue");
  const home = read("views/HomePage.vue");
  const avatar = read("components/AvatarDisplay.vue");
  assert.match(chat, /:name="avatarDisplayName"/);
  assert.match(chat, /guide_name \|\| \(licensedBuild \? "小灵"/);
  assert.match(home, /licensedBuild \? "小灵" : AVATAR_MODEL_MAP/);
  assert.match(avatar, /role="img" :aria-label="`原创二维数字人导游\$\{name\}`"/);
});

test("licensed assets heading does not promise uploads", () => {
  const assets = read("views/admin/DisplayAssets.vue");
  assert.match(assets, /licensedBuild \? "页面与素材" : "页面资源替换"/);
  assert.match(assets, /只读查看游客端已保存设置/);
  assert.match(assets, /数字人姓名（留空使用小灵）/);
});
