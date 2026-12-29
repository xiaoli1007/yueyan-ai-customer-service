/**
 * 抖音私信模拟器 + 坐席台人工回复 真实浏览器走查（Chrome DevTools Protocol）。
 * 需要服务已运行、Chrome 已安装。运行：node tests/douyin_ui_test.mjs
 * 默认以一个新的模拟抖音用户（dy_ui_<时间戳>）走一遍：
 *   需求推荐 → 团购口径 → 留手机号约周三小气泡（自动留资/转人工/通知）→ 坐席台人工回复 → 模拟器轮询收到人工回复。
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
const SIM_USER = process.env.SIM_USER || ('dy_ui_' + Date.now());
const SIM_NICK = process.env.SIM_NICK || '抖音新客·小美';
const PORT = Number(process.env.CDP_PORT || 9335);
const CHROME = process.env.CHROME_PATH || join(process.env.LOCALAPPDATA || '', 'Google', 'Chrome', 'Application', 'chrome.exe');
const profile = mkdtempSync(join(tmpdir(), 'yueyan-douyin-cdp-'));
if (!existsSync(CHROME)) { console.error('Chrome not found:', CHROME); process.exit(2); }
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--window-size=1440,1100', 'about:blank'], { stdio: 'ignore' });
const errors = [];
function log(m) { console.log(m); }
function check(c, m) { if (!c) throw new Error('CHECK FAILED: ' + m); log('PASS ' + m); }

class Page {
  constructor(wsUrl, name) { this.wsUrl = wsUrl; this.name = name; this.pending = new Map(); this.id = 1; }
  async open() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((res, rej) => { this.ws.addEventListener('open', res, { once: true }); this.ws.addEventListener('error', () => rej(new Error('ws error')), { once: true }); });
    this.ws.addEventListener('message', (ev) => this._msg(ev));
    await this.send('Runtime.enable'); await this.send('Page.enable'); await this.send('Log.enable');
  }
  _msg(ev) {
    let msg; try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.id && this.pending.has(msg.id)) { const p = this.pending.get(msg.id); this.pending.delete(msg.id); msg.error ? p.reject(new Error(msg.error.message)) : p.resolve(msg.result); return; }
    if (msg.method === 'Runtime.exceptionThrown') { const d = msg.params.exceptionDetails; errors.push('[' + this.name + '] exception: ' + ((d.exception && d.exception.description) || d.text)); }
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') errors.push('[' + this.name + '] console.error: ' + msg.params.args.map((a) => a.value !== undefined ? String(a.value) : (a.description || '')).join(' '));
    if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') errors.push('[' + this.name + '] log.error: ' + msg.params.entry.text);
  }
  send(method, params = {}) { return new Promise((res, rej) => { const id = this.id++; this.pending.set(id, { resolve: res, reject: rej }); this.ws.send(JSON.stringify({ id, method, params })); }); }
  async ev(expr) { const r = await this.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true, userGesture: true }); if (r.exceptionDetails) throw new Error(((r.exceptionDetails.exception && r.exceptionDetails.exception.description) || r.exceptionDetails.text) + '\n' + expr.slice(0, 200)); return r.result ? r.result.value : undefined; }
  async waitFor(expr, timeout = 40000, label = '') { const t0 = Date.now(); let last; while (Date.now() - t0 < timeout) { try { const v = await this.ev(expr); last = v; if (v) return v; } catch (e) { last = e.message; } await sleep(220); } throw new Error(`timeout [${label}]: ${expr}\nlast=${JSON.stringify(last)}`); }
  async shot(name) { const r = await this.send('Page.captureScreenshot', { format: 'png', fromSurface: true }); writeFileSync(join(SHOTS, name), Buffer.from(r.data, 'base64')); log('  screenshot -> docs/screenshots/' + name); }
  async setValue(selector, value) {
    const ok = await this.ev(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, ${JSON.stringify(value)}); el.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
    if (!ok) throw new Error('setValue not found: ' + selector);
  }
  async click(selector) {
    const ok = await this.ev(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.click(); return true; })()`);
    if (!ok) throw new Error('click not found: ' + selector);
  }
  async navigate(url, waitExpr) {
    await this.send('Page.navigate', { url });
    await this.waitFor(`document.readyState === 'complete'`, 15000, 'ready ' + url);
    if (waitExpr) await this.waitFor(waitExpr, 15000, 'page ready');
    await sleep(500);
  }
}
async function newPage(name) {
  const r = await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' });
  const target = await r.json();
  const p = new Page(target.webSocketDebuggerUrl, name);
  await p.open();
  return p;
}

async function main() {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) { try { if ((await fetch(`http://127.0.0.1:${PORT}/json/version`)).ok) break; } catch { /* retry */ } await sleep(250); }

  log('--- 1) 打开抖音私信模拟器，切换为模拟新客 ---');
  const sim = await newPage('douyin-sim');
  await sim.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false });
  await sim.navigate(BASE + '/douyin-sim', `!!document.querySelector('#simSendBtn') && !!document.querySelector('#douyinModeBadge').textContent && !document.querySelector('#douyinModeBadge').textContent.includes('加载')`);
  await sim.waitFor(`document.querySelector('#douyinStatusBox').textContent.includes('模拟器')`, 12000, 'douyin status loaded');
  check((await sim.ev(`document.querySelector('#douyinModeBadge').textContent`)).includes('模拟'), 'channel status shows simulator mode');
  await sim.setValue('#simUserId', SIM_USER);
  await sim.setValue('#simNickname', SIM_NICK);
  await sim.click('#simSwitchBtn');
  await sim.waitFor(`!document.querySelector('#simSendBtn').disabled`, 8000, 'simulator ready');
  await sleep(600);
  const initialChat = await sim.ev(`document.querySelector('#simChat').textContent`);
  check(initialChat.includes('还没有消息') || initialChat.includes('抖音'), 'simulator chat area loaded');

  log('--- 2) 抖音新客说：想了解一下项目，最近脸很干 ---');
  await sim.ev(`(() => { const b = [...document.querySelectorAll('#simChips button')].find(x => x.dataset.text === '想了解一下项目，最近脸很干'); if (b) b.click(); return !!b; })()`);
  await sim.waitFor(`(() => { const t = document.querySelector('#simChat').textContent; return t.includes('深层水润修护护理') && t.includes('水光焕亮补水护理') && !document.querySelector('.typing-row'); })()`, 50000, 'douyin recommendation reply');
  const chatAfterRec = await sim.ev(`document.querySelector('#simChat').textContent`);
  check(chatAfterRec.includes('¥358') && chatAfterRec.includes('¥238'), 'Douyin reply carries recommended projects and prices');
  check(!chatAfterRec.includes('没有确切的信息'), 'Douyin reply is not the fallback');
  check(!chatAfterRec.includes('微信号'), 'Douyin reply does not ask for WeChat');
  await sim.waitFor(`document.querySelectorAll('#simOutbox .outbox-item').length >= 1 && document.querySelector('#simOutbox').textContent.includes('模拟发送')`, 10000, 'simulated outbox');
  await sleep(400);
  await sim.shot('douyin-1-rec.png');

  log('--- 3) 抖音团购券口径 ---');
  await sim.ev(`(() => { const b = [...document.querySelectorAll('#simChips button')].find(x => x.dataset.text === '抖音团购券能用吗？'); if (b) b.click(); return !!b; })()`);
  await sim.waitFor(`(() => { const t = document.querySelector('#simChat').textContent; return document.querySelectorAll('.msg-row.assistant').length >= 2 && !document.querySelector('.typing-row') && (t.includes('抖音主页') || t.includes('没有收录') || t.includes('团购')); })()`, 50000, 'douyin groupbuy reply');
  await sleep(300);
  await sim.shot('douyin-2-groupbuy.png');

  log('--- 4) 留手机号约周三小气泡 → 自动留资 + 转人工 + 确认消息 ---');
  await sim.setValue('#simInput', '我手机号 13800138000，想约周三下午做小气泡');
  await sim.click('#simSendBtn');
  await sim.waitFor(`(() => { const s = document.querySelector('#simChatStatus').textContent; const t = document.querySelector('#simChat').textContent; return s.includes('人工服务中') && s.includes('已留资') && t.includes('138****8000') && !document.querySelector('.typing-row'); })()`, 40000, 'auto lead + handoff');
  await sim.waitFor(`document.querySelector('#simOutbox').textContent.includes('模拟发送') && document.querySelector('#simOutbox').textContent.includes('138****8000')`, 10000, 'lead confirmation outbox');
  const outboxText = await sim.ev(`document.querySelector('#simOutbox').textContent`);
  check(!outboxText.includes('13800138000'), 'outbox masks phone (no full number)');
  check(!outboxText.includes('微信号'), 'outbox does not mention WeChat');
  const sessionInfo = await sim.ev(`(async () => { const r = await fetch('/api/douyin/simulate/session?user_id=' + encodeURIComponent(${JSON.stringify(SIM_USER)})); const d = await r.json(); const s = d.state; return s ? { status: s.conversation.status, reason: s.conversation.handoff_reason, lead: s.lead ? { name: s.lead.name, contact: s.lead.contact, type: s.lead.contact_type, project: s.lead.project, channel: s.lead.channel } : null, channel: s.conversation.channel } : null; })()`);
  log('  session: ' + JSON.stringify(sessionInfo));
  check(sessionInfo && sessionInfo.channel === '抖音私信' && sessionInfo.lead && sessionInfo.lead.contact === '13800138000' && sessionInfo.lead.project === '小气泡清洁' && sessionInfo.lead.channel === '抖音私信', 'lead auto-created from Douyin text with project & channel');
  await sleep(300);
  await sim.shot('douyin-3-lead.png');

  log('--- 5) 坐席台：查看抖音会话、人工回复 ---');
  const agent = await newPage('agent');
  await agent.send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });
  await agent.navigate(BASE + '/agent', `!!document.querySelector('#convList')`);
  await agent.waitFor(`document.querySelectorAll('.conv-item').length >= 1`, 15000, 'conversation list');
  await agent.waitFor(`document.querySelector('#convList').textContent.includes(${JSON.stringify(SIM_NICK)})`, 12000, 'douyin conversation listed');
  const picked = await agent.ev(`(() => { const it = [...document.querySelectorAll('.conv-item')].find(x => x.textContent.includes(${JSON.stringify(SIM_NICK)})); if (!it) return false; it.click(); return true; })()`);
  check(picked, 'agent inbox lists the Douyin customer');
  await agent.waitFor(`document.querySelector('#convTitle').textContent.includes(${JSON.stringify(SIM_NICK)}) && !document.querySelector('#replyInput').disabled`, 15000, 'douyin conversation detail');
  const convMeta = await agent.ev(`document.querySelector('.conversation').textContent`);
  check(convMeta.includes('抖音私信') && convMeta.includes('13800138000') && convMeta.includes('小气泡清洁'), 'agent sees channel, lead phone and project');
  const humanReply = '您好，我是门店顾问小雅～已收到您的预约，稍后电话和您确认时间。';
  await agent.setValue('#replyInput', humanReply);
  await agent.click('#sendReplyBtn');
  await agent.waitFor(`document.querySelector('#agentTranscript').textContent.includes('门店顾问小雅')`, 10000, 'agent reply sent');
  await sleep(700);
  await agent.shot('agent-douyin.png');

  log('--- 6) 模拟器轮询收到人工回复 ---');
  await sim.waitFor(`document.querySelector('#simChat').textContent.includes('门店顾问小雅') && !!document.querySelector('#simChat .msg-row.human')`, 15000, 'simulator sees human reply');
  await sleep(300);
  await sim.shot('douyin-4-human.png');

  log('\nBrowser console errors: ' + errors.length);
  for (const e of errors) log('  ' + e);
  check(errors.length === 0, 'no browser console errors');
  for (const f of ['douyin-1-rec.png', 'douyin-3-lead.png', 'douyin-4-human.png', 'agent-douyin.png']) check(existsSync(join(SHOTS, f)), 'screenshot exists: ' + f);
  log('\nDOUYIN UI TEST PASSED');
}
let code = 0;
try { await main(); } catch (e) { console.error('\nDOUYIN UI FAILED:', e.message); for (const x of errors) console.error('  ' + x); code = 1; }
finally { try { spawnSync('taskkill', ['/pid', String(chrome.pid), '/T', '/F'], { stdio: 'ignore' }); } catch { /* ignore */ } await sleep(400); try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ } }
process.exit(code);
