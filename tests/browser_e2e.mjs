/**
 * 真实浏览器端到端走查（Chrome DevTools Protocol，无第三方依赖）。
 * 需要：Node 22+（内置 WebSocket / fetch）与已安装 Chrome；服务端已运行在 http://127.0.0.1:8000。
 * 运行：node tests/browser_e2e.mjs
 */
import { spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync, mkdirSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as sleep } from 'node:timers/promises';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const SHOTS = join(ROOT, 'docs', 'screenshots');
mkdirSync(SHOTS, { recursive: true });
const BASE = process.env.APP_BASE || 'http://127.0.0.1:8000';
const PORT = Number(process.env.CDP_PORT || 9333);
const CHROME = process.env.CHROME_PATH || join(process.env.LOCALAPPDATA || '', 'Google', 'Chrome', 'Application', 'chrome.exe');
const profile = mkdtempSync(join(tmpdir(), 'yueyan-cdp-'));

if (!existsSync(CHROME)) {
  console.error('Chrome not found:', CHROME);
  process.exit(2);
}

const chrome = spawn(CHROME, [
  '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check',
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--window-size=1440,1000', 'about:blank',
], { stdio: 'ignore' });

const consoleErrors = [];
function log(msg) { console.log(msg); }

class Page {
  constructor(wsUrl, name) {
    this.wsUrl = wsUrl;
    this.name = name;
    this.pending = new Map();
    this.nextId = 1;
    this.errors = [];
  }
  async open() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((res, rej) => {
      this.ws.addEventListener('open', res, { once: true });
      this.ws.addEventListener('error', (e) => rej(new Error('ws error')), { once: true });
    });
    this.ws.addEventListener('message', (ev) => this._onMessage(ev));
    await this.send('Runtime.enable');
    await this.send('Page.enable');
    await this.send('Log.enable');
  }
  _onMessage(ev) {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.id && this.pending.has(msg.id)) {
      const { resolve: res, reject: rej } = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      if (msg.error) rej(new Error(msg.error.message || JSON.stringify(msg.error)));
      else res(msg.result);
      return;
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      const d = msg.params.exceptionDetails;
      const text = (d.exception && d.exception.description) || d.text || 'exception';
      this.errors.push('exception: ' + text);
    } else if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      const text = msg.params.args.map((a) => a.value !== undefined ? String(a.value) : (a.description || '')).join(' ');
      this.errors.push('console.error: ' + text);
    } else if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') {
      this.errors.push('log.error: ' + msg.params.entry.text + ' ' + (msg.params.entry.url || ''));
    }
  }
  send(method, params = {}) {
    return new Promise((res, rej) => {
      const id = this.nextId++;
      this.pending.set(id, { resolve: res, reject: rej });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async evaluate(expression) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true });
    if (r.exceptionDetails) {
      throw new Error('evaluate error: ' + ((r.exceptionDetails.exception && r.exceptionDetails.exception.description) || r.exceptionDetails.text) + '\nExpr: ' + expression.slice(0, 220));
    }
    return r.result ? r.result.value : undefined;
  }
  async waitFor(expr, timeout = 20000, label = '') {
    const t0 = Date.now();
    let last;
    while (Date.now() - t0 < timeout) {
      try {
        const v = await this.evaluate(expr);
        last = v;
        if (v) return v;
      } catch (e) { last = e.message; }
      await sleep(220);
    }
    throw new Error(`waitFor timeout [${label}] (${timeout}ms): ${expr}\nlast=${JSON.stringify(last)}`);
  }
  async setViewport(width, height) {
    await this.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
  }
  async navigate(url) {
    await this.send('Page.navigate', { url });
    await this.waitFor(`document.readyState === 'complete'`, 15000, 'ready ' + url);
    await sleep(900);
  }
  async screenshot(name) {
    const res = await this.send('Page.captureScreenshot', { format: 'png', fromSurface: true });
    writeFileSync(join(SHOTS, name), Buffer.from(res.data, 'base64'));
    log('  screenshot -> docs/screenshots/' + name);
  }
  async bringToFront() {
    await this.send('Page.bringToFront');
  }
  async click(selector) {
    const ok = await this.evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.click(); return true; })()`);
    if (!ok) throw new Error('click: not found ' + selector);
  }
  async setValue(selector, value) {
    const ok = await this.evaluate(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return false;
      const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
      setter.call(el, ${JSON.stringify(value)});
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    })()`);
    if (!ok) throw new Error('setValue: not found ' + selector);
  }
  async setSelect(selector, value) {
    const ok = await this.evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.value = ${JSON.stringify(value)}; el.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`);
    if (!ok) throw new Error('setSelect: not found ' + selector);
  }
  async key(selector, key, code) {
    const ok = await this.evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.focus(); el.dispatchEvent(new KeyboardEvent('keydown', { key: ${JSON.stringify(key)}, code: ${JSON.stringify(code || key)}, bubbles: true, cancelable: true })); return true; })()`);
    if (!ok) throw new Error('key: not found ' + selector);
  }
}

async function waitForDebugger() {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) return await r.json();
    } catch { /* retry */ }
    await sleep(250);
  }
  throw new Error('Chrome DevTools endpoint did not start');
}

async function connectFirstPage(name) {
  const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
  const target = list.find((t) => t.type === 'page');
  if (!target) throw new Error('no page target');
  const page = new Page(target.webSocketDebuggerUrl, name);
  await page.open();
  return page;
}

async function newPage(name) {
  const r = await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' });
  const target = await r.json();
  const page = new Page(target.webSocketDebuggerUrl, name);
  await page.open();
  return page;
}

function check(cond, msg) {
  if (!cond) throw new Error('CHECK FAILED: ' + msg);
  log('PASS ' + msg);
}

async function main() {
  log('Waiting for Chrome DevTools...');
  await waitForDebugger();
  log('Chrome ready.');

  // ============ 1) 客户对话页：主流程（微信私信 → 问价 → 留资 → CSAT → 人工回复） ============
  const cust = await connectFirstPage('customer');
  await cust.setViewport(1440, 1000);
  await cust.navigate(BASE + '/');
  await cust.waitFor(`!!document.querySelector('.msg-row.assistant')`, 15000, 'initial greeting');
  const oldId = await cust.evaluate(`localStorage.getItem('yueyan_conv_v1')`);
  check(!!oldId, 'customer page created a conversation (saved in localStorage)');

  log('--- 1) 客户对话：微信私信，点击推荐问题，等待 DeepSeek 回复 + 留资卡片 ---');
  await cust.setSelect('#channelSelect', '微信私信');
  await cust.waitFor(`(() => { const id = localStorage.getItem('yueyan_conv_v1'); return id && id !== ${JSON.stringify(oldId)} && document.querySelector('#channelSelect').value === '微信私信' && document.querySelector('.msg-row.assistant') && document.querySelector('#statusText').textContent.includes('AI 助手在线'); })()`, 20000, 'new WeChat conversation');
  await sleep(400);
  await cust.click('.quick-chip[data-text="小气泡多少钱？"]');
  await cust.waitFor(`document.querySelector('#transcript').textContent.includes('128') && !!document.querySelector('#leadCard')`, 40000, 'price reply 128 + lead card');
  await cust.waitFor(`!document.querySelector('.typing-row')`, 10000, 'typing ended');
  const replyPrice = await cust.evaluate(`document.querySelector('#transcript').textContent`);
  check(replyPrice.includes('小气泡清洁') && replyPrice.includes('128'), 'DeepSeek price reply mentions 小气泡清洁 and ¥128');
  await cust.screenshot('customer-1-price.png');

  log('--- 2) 客户填留资表单 + 同意隐私声明 + 提交 ---');
  await cust.setValue('#leadName', '李女士');
  await cust.setValue('#leadContact', '13912345678');
  await cust.setSelect('#leadProject', '小气泡清洁');
  await cust.setSelect('#leadTime', '12:00–18:00');
  await cust.click('#leadConsent');
  await cust.click('#leadCard .btn.primary');
  await cust.waitFor(`document.querySelector('#transcript').textContent.includes('已收到') && !!document.querySelector('#csatCard')`, 15000, 'lead confirmation + csat card');
  await cust.waitFor(`!document.querySelector('#leadCard')`, 5000, 'lead form closed');
  const afterLead = await cust.evaluate(`document.querySelector('#statusText').textContent`);
  check(afterLead.includes('人工'), 'after lead, conversation switches to human status');
  await sleep(300);
  await cust.screenshot('customer-2-lead.png');

  log('--- 3) CSAT 5 星 ---');
  await cust.click('#csatCard .star-btn[data-score="5"]');
  await cust.waitFor(`document.querySelector('#csatCard') && document.querySelector('#csatCard').textContent.includes('谢谢您的评价')`, 10000, 'csat thanks');
  await sleep(250);
  await cust.screenshot('customer-3-csat.png');

  // ============ 2) 坐席工作台：接管/回复/粘贴建议/知识收录弹窗/开关 ============
  log('--- 4) 坐席工作台：选中李女士会话并发送人工回复 ---');
  const agent = await newPage('agent');
  await agent.setViewport(1600, 1000);
  await agent.navigate(BASE + '/agent');
  await agent.waitFor(`document.querySelectorAll('.conv-item').length >= 1`, 15000, 'agent list');
  const picked = await agent.evaluate(`(() => { const it = [...document.querySelectorAll('.conv-item')].find(x => x.textContent.includes('李女士')); if (!it) return false; it.click(); return true; })()`);
  check(picked, 'agent inbox lists 李女士');
  await agent.waitFor(`document.querySelector('#convTitle').textContent === '李女士' && !document.querySelector('#replyInput').disabled`, 15000, 'detail open & reply enabled');
  check(await agent.evaluate(`document.querySelector('#conversation') === null`), 'sanity');
  const customerInfoText = await agent.evaluate(`document.querySelector('#customerInfo').textContent`);
  check(customerInfoText.includes('13912345678') && customerInfoText.includes('小气泡清洁') && customerInfoText.includes('已同意'), 'agent sees lead contact, project and consent');
  const humanReply = '李女士您好，我是门店顾问小雅～已收到您的小气泡清洁预约，今天下午会电话和您确认具体时间。';
  await agent.setValue('#replyInput', humanReply);
  await agent.click('#sendReplyBtn');
  await agent.waitFor(`document.querySelector('#agentTranscript').textContent.includes('李女士您好，我是门店顾问小雅')`, 10000, 'human reply sent');
  await agent.screenshot('agent-1-reply.png');

  log('--- 5) 客户页轮询收到人工回复 ---');
  // v1.2：页面隐藏时会暂停轮询以省资源；切回客户页触发可见性刷新后再等待人工回复。
  await cust.bringToFront();
  await cust.waitFor(`document.querySelector('#transcript').textContent.includes('门店顾问小雅') && !!document.querySelector('.msg-row.human')`, 12000, 'customer receives human reply');
  await sleep(300);
  await cust.screenshot('customer-4-reply.png');

  log('--- 6) 坐席台：粘贴外部消息 → AI 建议回复 ---');
  await agent.setSelect('#pasteChannel', '美团咨询');
  await agent.setValue('#pasteInput', '小气泡多少钱？今天能约吗？');
  await agent.click('#suggestBtn');
  await agent.waitFor(`!document.querySelector('#suggestResult').classList.contains('hidden') && document.querySelector('#suggestText').textContent.includes('128')`, 40000, 'suggest result with 128');
  const sug = await agent.evaluate(`document.querySelector('#suggestText').textContent`);
  check(sug.length > 20, 'suggest result is substantial');
  await sleep(300);
  await agent.screenshot('agent-2-suggest.png');

  log('--- 7) 收录为知识弹窗（打开后取消，不污染真实待审核文件） ---');
  await agent.click('.msg-action-btn');
  await agent.waitFor(`!document.querySelector('#learnModal').classList.contains('hidden') && document.querySelector('#learnQ').value.length > 0 && document.querySelector('#learnA').value.length > 0`, 5000, 'learn modal prefilled');
  await agent.click('#learnCancel');
  check(await agent.evaluate(`document.querySelector('#learnModal').classList.contains('hidden')`), 'learn modal closed');

  log('--- 8) AI 总开关关 → 开 ---');
  await agent.click('#aiToggle');
  await agent.waitFor(`document.querySelector('#aiToggle').getAttribute('aria-checked') === 'false'`, 10000, 'AI toggle off');
  await sleep(500);
  await agent.click('#aiToggle');
  await agent.waitFor(`document.querySelector('#aiToggle').getAttribute('aria-checked') === 'true'`, 10000, 'AI toggle on');
  await sleep(600);

  // ============ 3) 客户页再开两段对话（抖音私信 / 美团咨询） ============
  log('--- 9) 抖音私信：光子嫩肤合规问答 + 敏感肌修护价格 ---');
  const idBeforeDouyin = await cust.evaluate(`localStorage.getItem('yueyan_conv_v1')`);
  await cust.setSelect('#channelSelect', '抖音私信');
  await cust.waitFor(`(() => { const id = localStorage.getItem('yueyan_conv_v1'); return id && id !== ${JSON.stringify(idBeforeDouyin)} && document.querySelector('#channelSelect').value === '抖音私信' && document.querySelector('#statusText').textContent.includes('AI 助手在线') && document.querySelector('.msg-row.assistant'); })()`, 20000, 'new Douyin conversation');
  await sleep(400);
  await cust.setValue('#input', '你们有光子嫩肤吗？');
  await cust.click('#sendBtn');
  await cust.waitFor(`document.querySelector('#transcript').textContent.includes('光子嫩肤') && (document.querySelector('#transcript').textContent.includes('不开展') || document.querySelector('#transcript').textContent.includes('医疗'))`, 40000, 'photon answer');
  await cust.waitFor(`!document.querySelector('.typing-row')`, 10000, 'typing ended 1');
  // 若模型主动弹出留资表单，本轮先不提交，关闭即可
  if (await cust.evaluate(`!!document.querySelector('#leadCard')`)) await cust.click('#leadCard .card-close');
  await cust.setValue('#input', '敏感肌修护多少钱？');
  await cust.click('#sendBtn');
  await cust.waitFor(`document.querySelector('#transcript').textContent.includes('298')`, 40000, 'sensitive price 298');
  await cust.waitFor(`!document.querySelector('.typing-row')`, 10000, 'typing ended 2');
  await sleep(300);
  await cust.screenshot('customer-5-douyin.png');

  log('--- 10) 美团咨询：投诉/退款 → 规则硬转人工 ---');
  const idBeforeMeituan = await cust.evaluate(`localStorage.getItem('yueyan_conv_v1')`);
  await cust.setSelect('#channelSelect', '美团咨询');
  await cust.waitFor(`(() => { const id = localStorage.getItem('yueyan_conv_v1'); return id && id !== ${JSON.stringify(idBeforeMeituan)} && document.querySelector('#channelSelect').value === '美团咨询' && document.querySelector('#statusText').textContent.includes('AI 助手在线') && document.querySelector('.msg-row.assistant'); })()`, 20000, 'new Meituan conversation');
  await sleep(400);
  await cust.setValue('#input', '我要投诉你们服务态度太差，我要退款');
  await cust.click('#sendBtn');
  await cust.waitFor(`document.querySelector('#transcript').textContent.includes('非常抱歉') && document.querySelector('#statusText').textContent.includes('人工')`, 15000, 'complaint auto handoff');
  await cust.waitFor(`!document.querySelector('.typing-row')`, 10000, 'typing ended 3');
  await sleep(300);
  await cust.screenshot('customer-6-complaint.png');

  // ============ 4) 数据看板 ============
  log('--- 11) 数据看板 ---');
  const dash = await newPage('dashboard');
  await dash.setViewport(1440, 1300);
  await dash.navigate(BASE + '/dashboard');
  await dash.waitFor(`document.querySelectorAll('.kpi-card').length === 6 && !document.querySelector('#kpiGrid').textContent.includes('加载中')`, 15000, 'kpi loaded');
  await dash.waitFor(`document.querySelectorAll('.recent-item').length >= 3 && document.querySelector('#leadsBody').textContent.includes('李女士')`, 15000, 'dashboard recent & leads');
  const kpiText = await dash.evaluate(`document.querySelector('#kpiGrid').textContent`);
  log('  KPI text: ' + kpiText.replace(/\s+/g, ' ').slice(0, 220));
  check(/会话数/.test(kpiText) && /留资率/.test(kpiText) && /转人工率/.test(kpiText), 'dashboard KPI cards rendered');
  await sleep(500);
  await dash.screenshot('dashboard-1.png');

  // 再截一张 agent 最终状态（选中李女士）
  await agent.evaluate(`(() => { const it = [...document.querySelectorAll('.conv-item')].find(x => x.textContent.includes('李女士')); if (it) it.click(); })()`);
  await sleep(700);
  await agent.screenshot('agent-3-final.png');

  // 汇总浏览器错误
  for (const p of [cust, agent, dash]) {
    for (const e of p.errors) consoleErrors.push(`[${p.name}] ${e}`);
  }
  log('\nBrowser console errors: ' + consoleErrors.length);
  for (const e of consoleErrors) log('  ' + e);

  // 简单产物检查
  for (const f of ['customer-4-reply.png', 'agent-2-suggest.png', 'dashboard-1.png']) {
    check(existsSync(join(SHOTS, f)), 'screenshot exists: ' + f);
  }
  if (consoleErrors.length) throw new Error('Browser errors detected, see list above');
  log('\nBROWSER E2E PASSED');
}

let exitCode = 0;
try {
  await main();
} catch (e) {
  console.error('\nE2E FAILED:', e.message);
  for (const p of []) { /* noop */ }
  exitCode = 1;
} finally {
  try { spawnSync('taskkill', ['/pid', String(chrome.pid), '/T', '/F'], { stdio: 'ignore' }); } catch { /* ignore */ }
  await sleep(500);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ }
}
process.exit(exitCode);
