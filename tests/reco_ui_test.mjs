/**
 * 推荐方案/推荐项目卡片 UI 走查（Chrome DevTools Protocol）。
 * 需要服务端已运行；如不传 CONV_ID，会自动新建一个会话再发送推荐问句。
 * 运行：node tests/reco_ui_test.mjs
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
let CONV_ID = process.env.CONV_ID || '';
const PORT = Number(process.env.CDP_PORT || 9334);
const CHROME = process.env.CHROME_PATH || join(process.env.LOCALAPPDATA || '', 'Google', 'Chrome', 'Application', 'chrome.exe');
const profile = mkdtempSync(join(tmpdir(), 'yueyan-reco-cdp-'));
if (!existsSync(CHROME)) { console.error('Chrome not found:', CHROME); process.exit(2); }
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--window-size=1440,1050', 'about:blank'], { stdio: 'ignore' });
const errors = [];
function log(m) { console.log(m); }
function check(c, m) { if (!c) throw new Error('CHECK FAILED: ' + m); log('PASS ' + m); }

class Page {
  constructor(wsUrl) { this.wsUrl = wsUrl; this.pending = new Map(); this.id = 1; }
  async open() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((res, rej) => { this.ws.addEventListener('open', res, { once: true }); this.ws.addEventListener('error', () => rej(new Error('ws error')), { once: true }); });
    this.ws.addEventListener('message', (ev) => this._msg(ev));
    await this.send('Runtime.enable'); await this.send('Page.enable'); await this.send('Log.enable');
  }
  _msg(ev) {
    let msg; try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.id && this.pending.has(msg.id)) { const p = this.pending.get(msg.id); this.pending.delete(msg.id); msg.error ? p.reject(new Error(msg.error.message)) : p.resolve(msg.result); return; }
    if (msg.method === 'Runtime.exceptionThrown') { const d = msg.params.exceptionDetails; errors.push('exception: ' + ((d.exception && d.exception.description) || d.text)); }
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') errors.push('console.error: ' + msg.params.args.map((a) => a.value !== undefined ? String(a.value) : (a.description || '')).join(' '));
    if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') errors.push('log.error: ' + msg.params.entry.text);
  }
  send(method, params = {}) { return new Promise((res, rej) => { const id = this.id++; this.pending.set(id, { resolve: res, reject: rej }); this.ws.send(JSON.stringify({ id, method, params })); }); }
  async ev(expr) { const r = await this.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true, userGesture: true }); if (r.exceptionDetails) throw new Error(((r.exceptionDetails.exception && r.exceptionDetails.exception.description) || r.exceptionDetails.text) + '\n' + expr.slice(0, 200)); return r.result ? r.result.value : undefined; }
  async waitFor(expr, timeout = 40000, label = '') { const t0 = Date.now(); let last; while (Date.now() - t0 < timeout) { try { const v = await this.ev(expr); last = v; if (v) return v; } catch (e) { last = e.message; } await sleep(220); } throw new Error(`timeout [${label}]: ${expr}\nlast=${JSON.stringify(last)}`); }
  async shot(name) { const r = await this.send('Page.captureScreenshot', { format: 'png', fromSurface: true }); writeFileSync(join(SHOTS, name), Buffer.from(r.data, 'base64')); log('  screenshot -> docs/screenshots/' + name); }
}
async function main() {
  if (!CONV_ID) {
    const r = await fetch(BASE + '/api/conversations', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ channel: '微信私信' }),
    });
    if (!r.ok) throw new Error('create conversation failed: ' + r.status);
    const data = await r.json();
    CONV_ID = data.conversation.id;
    log('  auto-created conversation: ' + CONV_ID);
  }
  const deadline = Date.now() + 15000;
  let ready = false;
  while (Date.now() < deadline) { try { const r = await fetch(`http://127.0.0.1:${PORT}/json/version`); if (r.ok) { ready = true; break; } } catch { /* retry */ } await sleep(250); }
  if (!ready) throw new Error('DevTools not ready');
  const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
  const page = new Page(list.find((t) => t.type === 'page').webSocketDebuggerUrl);
  await page.open();
  await page.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1050, deviceScaleFactor: 1, mobile: false });
  // 先在同源接口页写入 localStorage，再打开对话页，避免对话页自动新建一条空会话
  await page.send('Page.navigate', { url: BASE + '/api/meta' });
  await page.waitFor(`document.readyState === 'complete'`, 15000, 'ready-meta');
  await sleep(300);
  await page.ev(`localStorage.setItem('yueyan_conv_v1', ${JSON.stringify(CONV_ID)})`);
  await page.send('Page.navigate', { url: BASE + '/' });
  await page.waitFor(`document.readyState === 'complete' && !!document.querySelector('.msg-row.assistant') && !document.querySelector('#input').disabled`, 20000, 'existing conversation loaded');
  const before = await page.ev(`document.querySelector('#transcript').textContent`);
  check(before.includes('悦颜美肌') && before.includes('AI 助手'), 'loaded existing conversation');

  log('--- 发送同一句：想了解一下项目，最近脸很干 ---');
  await page.ev(`(() => { const el = document.querySelector('#input'); const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; setter.call(el, '想了解一下项目，最近脸很干'); el.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await page.ev(`document.querySelector('#sendBtn').click()`);
  await page.waitFor(`(() => { const card = document.querySelector('.reco-card'); const rows = document.querySelectorAll('.msg-row.assistant'); return !!card && !document.querySelector('.typing-row') && document.querySelector('#transcript').textContent.includes('深层水润修护护理') && rows.length >= 2; })()`, 50000, 'recommendation card rendered');
  const lastRec = await page.ev(`(() => { const rows = [...document.querySelectorAll('.msg-row.assistant')]; return rows.length ? rows[rows.length - 1].textContent : ''; })()`);
  check(lastRec.includes('推荐方案') || lastRec.includes('先补水') || lastRec.includes('补水'), 'new reply is a recommendation, not fallback');
  check(!lastRec.includes('没有确切的信息'), 'new reply does not contain the old fallback text');
  const cardInfo = await page.ev(`(() => { const c = document.querySelector('.reco-card'); return { title: c.querySelector('.reco-plan-title').textContent, concern: c.querySelector('.chip').textContent, projects: [...c.querySelectorAll('.reco-item-name')].map(x => x.textContent), metas: [...c.querySelectorAll('.reco-item-meta')].map(x => x.textContent), hasCta: !!c.querySelector('.btn'), steps: c.querySelectorAll('.reco-step').length, text: c.textContent }; })()`);
  log('  card: ' + JSON.stringify({ title: cardInfo.title, concern: cardInfo.concern, projects: cardInfo.projects, metas: cardInfo.metas, steps: cardInfo.steps, hasCta: cardInfo.hasCta }));
  check(cardInfo.projects.includes('深层水润修护护理') && cardInfo.projects.includes('水光焕亮补水护理'), 'recommendation card lists recommended projects');
  check(cardInfo.hasCta && cardInfo.steps >= 2, 'recommendation card has plan steps and CTA');
  check(!(await page.ev(`!!document.querySelector('#leadCard')`)), 'no auto lead form for a pure need statement');
  await page.shot('customer-rec-1-reply.png');

  log('--- 滚动到推荐卡并截图 ---');
  await page.ev(`(() => { const card = document.querySelector('.reco-card'); const sc = document.querySelector('#chatScroll'); const top = card.getBoundingClientRect().top - sc.getBoundingClientRect().top + sc.scrollTop - 8; sc.scrollTop = top; return true; })()`);
  await sleep(350);
  await page.shot('customer-rec-2-card.png');
  // 再往下滚一点看卡片底部与 CTA
  await page.ev(`(() => { const card = document.querySelector('.reco-card'); const sc = document.querySelector('#chatScroll'); sc.scrollTop = sc.scrollTop + card.getBoundingClientRect().height - sc.clientHeight + 90; return true; })()`);
  await sleep(350);
  await page.shot('customer-rec-3-card-bottom.png');

  log('--- 点击推荐卡 CTA：预约/留资（应自动预选首个推荐项目）---');
  await page.ev(`document.querySelector('.reco-card .btn').click()`);
  await page.waitFor(`!!document.querySelector('#leadCard')`, 5000, 'lead card opened');
  const prefilled = await page.ev(`document.querySelector('#leadProject').value`);
  check(prefilled === '深层水润修护护理', 'lead form preset to first recommended project: ' + prefilled);
  await sleep(400);
  await page.shot('customer-rec-4-lead.png');
  await page.ev(`document.querySelector('#leadCard .card-close').click()`);
  await page.waitFor(`!document.querySelector('#leadCard')`, 3000, 'lead card closed');
  check(errors.length === 0, 'no browser console errors (' + errors.length + ')');
  for (const e of errors) log('  ' + e);
  log('\nRECOMMENDATION UI TEST PASSED');
}
let code = 0;
try { await main(); } catch (e) { console.error('\nRECO UI FAILED:', e.message); for (const x of errors) console.error('  ' + x); code = 1; }
finally { try { spawnSync('taskkill', ['/pid', String(chrome.pid), '/T', '/F'], { stdio: 'ignore' }); } catch { /* ignore */ } await sleep(400); try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ } }
process.exit(code);
