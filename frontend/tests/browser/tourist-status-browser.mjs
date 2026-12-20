/**
 * 游客端数字人状态卡 / 确定性演示 / 反馈 / 停止 / 重试 / 同批取消枚举浏览器回归。
 *
 * 运行方式（在 frontend 目录）：
 *   node tests/browser/tourist-status-browser.mjs
 *
 * 环境要求与限制：
 * - Node.js >= 22（依赖内置 WebSocket 与 fetch）；当前在 Node 24 验证。
 * - 需要本机 Chrome/Chromium，可通过 CHROME_BIN 指定路径；默认探测 macOS 与 Linux 常见路径。
 * - 仅使用临时端口与临时 Chrome profile，从内存 stub 提供 /api，不读取凭据、不连接真实后端、不改动生产数据。
 * - 需要 Chrome Headless 能初始化 WebGL/WebGL2 以加载 VRM 并收到真实 action-start/action-end 事件；
 *   脚本默认使用 SwiftShader 软件渲染，若系统禁止 WebGL 会明确报错并不是业务断言失败。
 * - 通过 Vite dev server 启动，依赖 Vue dev 模式暴露的组件 setupState 验证“cancelKey/actionKey 同批更新”场景。
 */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import vue from "@vitejs/plugin-vue";
import { createServer as createViteServer } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(__dirname, "../..");
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function logStep(name) {
  console.log(`\n[case] ${name}`);
}

function createStubBackend() {
  const failedOnce = new Set();
  return http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    const json = (body, status = 200) => {
      res.writeHead(status, {
        "Content-Type": "application/json",
        "Access-Control-Allow-Origin": "*",
      });
      res.end(JSON.stringify(body));
    };
    if (req.method === "OPTIONS") {
      res.writeHead(204, {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "*",
        "Access-Control-Allow-Methods": "*",
      });
      res.end();
      return;
    }
    if (url.pathname === "/api/display-assets/") {
      return json({
        welcome_text: "您好，欢迎来到测试景区。",
        tourist_settings: {
          brand_name: "测试景区",
          guide_name: "宁灵",
          guide_subtitle: "数字人导游",
          quick_questions: [
            "请沿着路线前往入口",
            "请介绍一下灵山大佛",
            "有哪些值得看的景点？",
          ],
          hotlines: [],
          modules: [
            { id: "explore", title: "景点探索", enabled: true, order: 10 },
            { id: "map", title: "实时地图", enabled: true, order: 20 },
            { id: "route", title: "智能路线", enabled: true, order: 30 },
            { id: "quiz", title: "文化故事", enabled: true, order: 40 },
          ],
        },
      });
    }
    if (url.pathname === "/api/admin/avatar-configs/active") {
      return json({
        id: 1,
        model_path: "/models/hanfu.vrm",
        voice_type: "gentle-female",
        is_active: true,
      });
    }
    if (url.pathname === "/api/chat/welcome-audio") {
      return json({ base64_audio: null });
    }
    if (url.pathname === "/api/quick-select/bootstrap") {
      return json({ topics: [], attractions: [], routes: [] });
    }
    if (url.pathname === "/api/weather/current") {
      return json({ available: false, reason: "browser-test-stub" });
    }
    if (url.pathname === "/api/insights/feedback" && req.method === "POST") {
      await sleep(700);
      return json({ id: 1, rating: "positive", message: "感谢您的反馈" });
    }
    if (url.pathname === "/api/chat/stream" && req.method === "POST") {
      let body = "";
      for await (const chunk of req) body += chunk;
      let payload = {};
      try { payload = JSON.parse(body); } catch {}
      const query = payload.query || "";
      if (query.includes("重试测试") && !failedOnce.has(query)) {
        failedOnce.add(query);
        await sleep(150);
        res.writeHead(503, {
          "Content-Type": "application/json",
          "Access-Control-Allow-Origin": "*",
        });
        res.end(JSON.stringify({ detail: "stub transient failure" }));
        return;
      }
      res.writeHead(200, {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        Connection: "keep-alive",
        "Access-Control-Allow-Origin": "*",
      });
      const send = (event, data) => {
        res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
      };
      if (query.includes("慢")) {
        await sleep(1400);
      }
      await sleep(150);
      send("context", { selection: null, conversation_context: { turn: query }, warnings: [] });
      send("sources", {
        docs: [
          { evidence_id: "证据1", title: "测试来源一", snippet: "路线资料", source: "stub" },
          { evidence_id: "证据2", title: "测试来源二", snippet: "景点资料", source: "stub" },
        ],
      });
      send("emotion", {
        label: "neutral",
        confidence: 0.8,
        modalities: ["text"],
        signals: [],
        response_strategy: "neutral",
      });
      send("status", { text: "正在整理资料" });
      send("text", {
        text: `真实回答：${query}。请沿着路线前往入口，前方就是灵山大佛。`,
        is_complete: true,
      });
      send("avatar", { viseme_text: "请沿着路线前往入口", emotion: "happy" });
      await sleep(120);
      send("avatar", { viseme_text: "前方就是灵山大佛", emotion: "speaking" });
      send("done", { chat_log_id: 100 + Math.floor(Math.random() * 1000) });
      res.end();
      return;
    }
    return json({ detail: `not found: ${url.pathname}` }, 404);
  });
}

async function listen(server) {
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  return server.address().port;
}

async function closeServer(server) {
  if (!server) return;
  await new Promise((resolve) => server.close(() => resolve()));
}

async function getFreePort() {
  const server = net.createServer();
  const port = await listen(server);
  await closeServer(server);
  return port;
}

function findChromeBinary() {
  const explicit = process.env.CHROME_BIN;
  if (explicit) return explicit;
  const candidates = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ];
  return candidates.find((candidate) => existsSync(candidate)) || "";
}

class CdpPage {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 0;
    this.pending = new Map();
    this.exceptions = [];
    ws.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (message.id && this.pending.has(message.id)) {
        const { resolve, reject } = this.pending.get(message.id);
        this.pending.delete(message.id);
        if (message.error) reject(new Error(message.error.message));
        else resolve(message.result);
      } else if (message.method === "Runtime.exceptionThrown") {
        this.exceptions.push(
          message.params.exceptionDetails.exception?.description
            || message.params.exceptionDetails.text,
        );
      }
    });
  }

  static async open(debugPort, url) {
    const target = await fetch(
      `http://127.0.0.1:${debugPort}/json/new?${encodeURIComponent(url)}`,
      { method: "PUT" },
    ).then((r) => r.json());
    const ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      ws.addEventListener("open", resolve, { once: true });
      ws.addEventListener("error", reject, { once: true });
    });
    const page = new CdpPage(ws);
    await page.send("Runtime.enable");
    await page.send("Page.enable");
    await page.send("Page.navigate", { url });
    return page;
  }

  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++this.nextId;
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (result.exceptionDetails) {
      throw new Error(
        result.exceptionDetails.exception?.description || result.exceptionDetails.text,
      );
    }
    return result.result.value;
  }

  async waitFor(expression, timeoutMs = 12000, label = expression) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      const value = await this.evaluate(expression);
      if (value) return value;
      await sleep(120);
    }
    throw new Error(`等待超时：${label}`);
  }

  close() {
    this.ws.close();
  }
}

const snapshotExpr = `(() => {
  const card = document.querySelector('.avatar-live-card');
  const wrapper = document.querySelector('.three-wrapper');
  return {
    modePill: document.querySelector('.mode-pill')?.textContent?.trim() || '',
    cardText: card?.innerText?.replace(/\\n+/g, ' | ') || '',
    avatarStatus: wrapper?.getAttribute('data-avatar-status') || '',
    avatarAction: wrapper?.getAttribute('data-avatar-action') || '',
    avatarState: wrapper?.getAttribute('data-avatar-state') || '',
    messages: [...document.querySelectorAll('.msg-bubble')].map((el) => el.innerText.slice(0, 120)),
    feedbackButtons: [...document.querySelectorAll('.answer-feedback button')].map((el) => ({
      text: el.innerText,
      active: el.classList.contains('active'),
    })),
    stopVisible: Boolean(document.querySelector('.stop-primary, .stop-btn')),
  };
})()`;

async function waitVrm(page, label) {
  const loaded = await page.waitFor(
    "document.querySelector('.three-wrapper')?.getAttribute('data-avatar-status') === 'vrm'",
    20000,
    `${label} VRM 加载`,
  ).catch(() => false);
  assert.equal(
    loaded,
    true,
    "需要 WebGL/WebGL2 可用的 Chrome Headless 才能渲染 VRM 动作；请检查 SwiftShader/GPU 环境",
  );
}

async function submitText(page, text) {
  await page.evaluate(`(() => {
    const textarea = document.querySelector('#tourist-query');
    if (!textarea) throw new Error('未找到提问输入框');
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
    setter.call(textarea, ${JSON.stringify(text)});
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
    const form = document.querySelector('.query-form');
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
  })()`);
}

async function clickQuickQuestion(page, text) {
  await page.evaluate(`(() => {
    const buttons = [...document.querySelectorAll('.rail-discovery button, .starter-questions button')];
    const button = buttons.find((el) => el.textContent.includes(${JSON.stringify(text)}));
    if (!button) throw new Error('未找到快捷问题：' + ${JSON.stringify(text)});
    button.click();
  })()`);
}

async function main() {
  const results = [];
  const runCase = async (name, fn) => {
    logStep(name);
    await fn();
    results.push(name);
    console.log(`PASS ${name}`);
  };

  const stub = createStubBackend();
  let stubPort = 0;
  let viteServer = null;
  let chrome = null;
  let chromePort = 0;
  let profileDir = "";
  const pages = [];
  const chromeBinary = findChromeBinary();
  if (!chromeBinary) {
    throw new Error(
      "未找到 Chrome/Chromium。请安装浏览器或设置 CHROME_BIN=/path/to/chrome 后重试。",
    );
  }
  if (typeof WebSocket === "undefined") {
    throw new Error("当前 Node 不支持内置 WebSocket，请使用 Node.js >= 22。");
  }

  try {
    stubPort = await listen(stub);
    viteServer = await createViteServer({
      root: frontendDir,
      configFile: false,
      plugins: [vue()],
      clearScreen: false,
      logLevel: "error",
      server: {
        host: "127.0.0.1",
        port: 0,
        strictPort: false,
        proxy: {
          "/api": { target: `http://127.0.0.1:${stubPort}`, changeOrigin: true },
          "/ui-assets": { target: `http://127.0.0.1:${stubPort}`, changeOrigin: true },
        },
      },
    });
    await viteServer.listen();
    const vitePort = viteServer.config.server.port;
    const baseUrl = `http://127.0.0.1:${vitePort}`;

    chromePort = await getFreePort();
    profileDir = await mkdtemp(path.join(os.tmpdir(), "tourist-browser-test-"));
    chrome = spawn(
      chromeBinary,
      [
        "--headless=new",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        `--remote-debugging-port=${chromePort}`,
        `--user-data-dir=${profileDir}`,
        "--window-size=1440,900",
        "--enable-unsafe-swiftshader",
        "--use-gl=angle",
        "--use-angle=swiftshader",
        "about:blank",
      ],
      { stdio: "ignore" },
    );
    const debugStart = Date.now();
    while (Date.now() - debugStart < 15000) {
      try {
        const response = await fetch(`http://127.0.0.1:${chromePort}/json/version`);
        if (response.ok) break;
      } catch {}
      await sleep(150);
    }
    await fetch(`http://127.0.0.1:${chromePort}/json/version`);

    const open = async (url) => {
      const page = await CdpPage.open(chromePort, url);
      pages.push(page);
      return page;
    };

    await runCase("demo=1 标识、状态卡与确定性规则动作/表情/反馈", async () => {
      const page = await open(`${baseUrl}/tourist?demo=1`);
      await page.waitFor(
        "document.querySelector('.mode-pill')?.textContent?.includes('演示编排')",
        12000,
        "演示编排标识",
      );
      await waitVrm(page, "demo");
      const initial = await page.evaluate(snapshotExpr);
      assert.equal(initial.modePill, "演示编排");
      assert.match(initial.cardText, /运行模式 \| 演示编排/);
      assert.match(initial.cardText, /数字人状态/);
      assert.match(initial.cardText, /当前表情/);
      assert.match(initial.cardText, /当前动作/);
      assert.match(initial.cardText, /音频播放/);
      assert.match(initial.cardText, /口型信号/);
      assert.match(initial.cardText, /回答来源/);
      assert.match(initial.cardText, /口型信号仅表示同步信号已传入，不代表已检测到嘴部实际运动/);
      assert.doesNotMatch(initial.cardText, /输出固定回答|预置回答内容为/);

      // 延迟响应期间，演示模式下思考动作应固定为 think，而不是随机观察动作。
      await submitText(page, "慢请沿着路线前往入口");
      await sleep(1000);
      const thinking = await page.evaluate(snapshotExpr);
      assert.equal(thinking.avatarState, "thinking");
      assert.equal(thinking.avatarAction, "think");
      assert.match(thinking.cardText, /当前动作 \| 思考/);

      await page.waitFor(
        "[...document.querySelectorAll('.msg-bubble')].some((el) => el.innerText.includes('真实回答'))",
        12000,
        "首轮真实回答",
      );
      await page.waitFor(
        "document.querySelector('.three-wrapper')?.getAttribute('data-avatar-action') === 'speaking_point'",
        12000,
        "路线规则动作开始",
      );
      const actionSnap = await page.evaluate(snapshotExpr);
      assert.match(actionSnap.cardText, /动作播放中/);
      assert.match(actionSnap.cardText, /讲解时指引方向/);
      assert.match(actionSnap.cardText, /触发原因 \| 路线方向规则/);
      assert.match(actionSnap.cardText, /命中词 \| 沿着、路线、前往、入口/);
      assert.match(actionSnap.cardText, /回答来源 \| 2 条（仅当前回答）/);

      // 同轮好评成功后等待当前动作结束再触发 praise。
      await page.waitFor(
        "Boolean(document.querySelector('.answer-feedback button'))",
        8000,
        "首轮回答评价按钮",
      );
      await page.evaluate(`(() => {
        const button = [...document.querySelectorAll('.answer-feedback')][0]?.querySelector('button');
        if (!button) throw new Error('未找到好评按钮');
        button.click();
      })()`);
      const praiseText = await page.evaluate(`(async () => {
        const started = Date.now();
        while (Date.now() - started < 12000) {
          const text = document.querySelector('.avatar-live-card')?.innerText || '';
          if (text.includes('大拇指称赞') && text.includes('好评反馈')) return text;
          await new Promise((resolve) => setTimeout(resolve, 200));
        }
        return '';
      })()`);
      assert.match(praiseText, /大拇指称赞/);
      assert.match(praiseText, /好评反馈/);

      // 跨轮次返回的好评请求不得污染新轮触发 praise。
      await page.waitFor(
        "!document.querySelector('.stop-primary, .stop-btn')",
        10000,
        "首轮播放空闲",
      );
      await clickQuickQuestion(page, "请沿着路线前往入口");
      await page.waitFor(
        "[...document.querySelectorAll('.msg-bubble')].filter((el) => el.innerText.includes('真实回答')).length >= 2",
        12000,
        "第二轮回答",
      );
      await page.waitFor(
        "!document.querySelector('.stop-primary, .stop-btn') && document.querySelectorAll('.answer-feedback').length >= 2",
        8000,
        "第二轮评价按钮",
      );
      await page.evaluate(`(() => {
        const feedbacks = [...document.querySelectorAll('.answer-feedback')];
        const button = feedbacks[feedbacks.length - 1]?.querySelector('button');
        if (!button) throw new Error('未找到第二轮好评按钮');
        button.click();
      })()`);
      await sleep(100);
      await clickQuickQuestion(page, "请沿着路线前往入口");
      await page.waitFor(
        "[...document.querySelectorAll('.msg-bubble')].filter((el) => el.innerText.includes('真实回答')).length >= 3",
        12000,
        "第三轮回答",
      );
      await sleep(1600);
      const crossRound = await page.evaluate(snapshotExpr);
      assert.doesNotMatch(crossRound.cardText, /大拇指称赞|好评反馈/);

      // 停止按钮应中断动作并清理状态卡，不再显示待机/播放中/旧待处理。
      await submitText(page, "慢一点请沿着路线前往入口");
      await sleep(1000);
      const beforeStop = await page.evaluate(snapshotExpr);
      assert.equal(beforeStop.stopVisible, true);
      assert.equal(beforeStop.avatarAction, "think");
      assert.match(beforeStop.cardText, /动作播放中/);
      await page.evaluate(`(() => {
        const button = document.querySelector('.stop-primary, .stop-btn');
        if (!button) throw new Error('未找到停止按钮');
        button.click();
      })()`);
      await sleep(500);
      const afterStop = await page.evaluate(snapshotExpr);
      assert.equal(afterStop.avatarAction, "");
      assert.equal(afterStop.stopVisible, false);
      assert.match(afterStop.cardText, /待机中/);
      assert.match(afterStop.cardText, /当前动作 \| 未播放动作/);
      assert.match(afterStop.cardText, /音频播放 \| 已停止/);
      assert.doesNotMatch(afterStop.cardText, /动作播放中|等待动作开始/);
      assert.deepEqual(page.exceptions, []);
    });

    await runCase("重试请求使用全新轮次与回调，不复用旧闭包", async () => {
      const page = await open(`${baseUrl}/tourist?demo=1`);
      await page.waitFor(
        "document.querySelector('.mode-pill')?.textContent?.includes('演示编排')",
        12000,
        "重试用演示标识",
      );
      await waitVrm(page, "retry");
      await submitText(page, `重试测试-${Date.now()} 请沿着路线前往入口`);
      await page.waitFor("Boolean(document.querySelector('.retry-btn'))", 10000, "失败重试按钮");
      const failed = await page.evaluate(snapshotExpr);
      assert.match(failed.cardText, /运行模式 \| 演示编排/);
      assert.equal(failed.messages.at(-1)?.includes("抱歉"), true);

      await page.evaluate("document.querySelector('.retry-btn').click()");
      await page.waitFor(
        "[...document.querySelectorAll('.msg-bubble')].some((el) => el.innerText.includes('真实回答'))",
        12000,
        "重试后真实回答",
      );
      await page.waitFor(
        "document.querySelector('.three-wrapper')?.getAttribute('data-avatar-action') === 'speaking_point'",
        12000,
        "重试后规则动作开始",
      );
      const retried = await page.evaluate(snapshotExpr);
      assert.match(retried.cardText, /触发原因 \| 路线方向规则/);
      assert.match(retried.cardText, /命中词 \| 沿着、路线、前往、入口/);
      assert.equal(await page.evaluate("Boolean(document.querySelector('.error-notice'))"), false);
      assert.deepEqual(page.exceptions, []);
    });

    await runCase("cancelKey 与 actionKey 同批更新时先取消旧动作再启动新动作", async () => {
      const page = await open(`${baseUrl}/tourist?demo=1`);
      await page.waitFor(
        "document.querySelector('.mode-pill')?.textContent?.includes('演示编排')",
        12000,
        "同批更新演示标识",
      );
      await waitVrm(page, "watcher-order");
      // 等初始欢迎定时器和欢迎动作完成启动，避免同批测试被随后的欢迎动作抢占。
      await page.waitFor(
        "[...document.querySelectorAll('.msg-bubble')].some((el) => el.innerText.includes('欢迎来到测试景区'))",
        8000,
        "欢迎消息",
      );
      await sleep(600);
      const mutated = await page.evaluate(`(() => {
        const root = document.querySelector('.tourist-page')?.__vueParentComponent;
        const state = root?.setupState;
        if (!state?.avatar || typeof state.avatar.triggerAction !== 'function') {
          throw new Error('Vue dev setupState 未暴露，需通过 Vite dev server 运行');
        }
        state.cancelActionKey = state.cancelActionKey + 1;
        const request = state.avatar.triggerAction('agree', {
          source: 'browser_test',
          reason: 'same_batch_action',
          roundId: state.avatar.roundId.value,
        });
        return { cancelKey: state.cancelActionKey, action: request?.action || '' };
      })()`);
      assert.equal(mutated.action, "agree");
      const started = await page.evaluate(`(async () => {
        const started = Date.now();
        while (Date.now() - started < 6000) {
          const wrapper = document.querySelector('.three-wrapper');
          const card = document.querySelector('.avatar-live-card')?.innerText || '';
          if (
            wrapper?.getAttribute('data-avatar-action') === 'agree'
            && card.includes('动作播放中')
            && card.includes('点头同意')
          ) {
            return { action: 'agree', card: card.replace(/\\n+/g, ' | ') };
          }
          await new Promise((resolve) => setTimeout(resolve, 100));
        }
        return null;
      })()`);
      if (!started) {
        const finalSnap = await page.evaluate(snapshotExpr);
        throw new Error(`同批 cancelKey/actionKey 更新后新动作未启动：${JSON.stringify(finalSnap)}`);
      }
      assert.match(started.card, /触发原因 \| same_batch_action/);
      assert.deepEqual(page.exceptions, []);
    });

    await runCase("普通入口显示真实问答标识", async () => {
      const page = await open(`${baseUrl}/tourist`);
      await page.waitFor(
        "document.querySelector('.mode-pill')?.textContent?.includes('真实问答')",
        12000,
        "真实问答标识",
      );
      const snap = await page.evaluate(snapshotExpr);
      assert.equal(snap.modePill, "真实问答");
      assert.match(snap.cardText, /运行模式 \| 真实问答/);
      assert.match(snap.cardText, /真实问答：回答、表情与动作均来自当前实时交互/);
      assert.deepEqual(page.exceptions, []);
    });

    console.log(`\n全部通过（${results.length} 个用例）：\n- ${results.join("\n- ")}`);
  } finally {
    for (const page of pages) page.close();
    if (chrome && chrome.exitCode === null) {
      chrome.kill("SIGKILL");
      await sleep(150);
    }
    if (viteServer) {
      await viteServer.close().catch(() => {});
    }
    await closeServer(stub).catch(() => {});
    if (profileDir) {
      await rm(profileDir, { recursive: true, force: true }).catch(() => {});
    }
  }
}

main().catch((error) => {
  console.error("\nFAIL", error?.stack || error);
  process.exitCode = 1;
});
