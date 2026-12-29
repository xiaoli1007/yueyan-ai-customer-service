/* 抖音私信模拟器：以抖音新客身份发消息，走与真实 Webhook 相同的通道适配与编排 */
(function () {
  'use strict';

  const { apiGet, apiPost, renderRich, formatTime, el, qs, toast } = window.YY;
  const LS_UID = 'yueyan_dy_user_v1';
  const LS_NICK = 'yueyan_dy_nick_v1';

  const els = {
    modeBadge: qs('#douyinModeBadge'),
    chatStatus: qs('#simChatStatus'),
    userId: qs('#simUserId'),
    nickname: qs('#simNickname'),
    switchBtn: qs('#simSwitchBtn'),
    notice: qs('#simNotice'),
    chat: qs('#simChat'),
    chips: qs('#simChips'),
    input: qs('#simInput'),
    sendBtn: qs('#simSendBtn'),
    statusBox: qs('#douyinStatusBox'),
    statusNote: qs('#douyinStatusNote'),
    outbox: qs('#simOutbox'),
  };

  const state = {
    userId: '',
    nickname: '',
    detail: null,
    sig: '',
    busy: false,
    pollingBusy: false,
    status: null,
  };
  let sessionSeq = 0;

  function modeLabel(mode) {
    if (mode === 'live') return '真实接入（live）';
    if (mode === 'off') return '已停用（off）';
    return '本地模拟器（simulator）';
  }

  function readIds() {
    try {
      state.userId = localStorage.getItem(LS_UID) || 'dy_new_001';
      state.nickname = localStorage.getItem(LS_NICK) || '抖音新客·小美';
    } catch (e) {
      state.userId = 'dy_new_001';
      state.nickname = '抖音新客·小美';
    }
    els.userId.value = state.userId;
    els.nickname.value = state.nickname;
  }

  function simulatorOn() {
    if (!state.status) return true;
    return state.status.simulator_enabled !== false;
  }

  function updateComposer() {
    const enabled = simulatorOn() && !state.busy;
    els.input.disabled = !enabled;
    els.sendBtn.disabled = !enabled;
    els.switchBtn.disabled = !enabled;
    Array.prototype.forEach.call(els.chips.querySelectorAll('button'), function (b) { b.disabled = !enabled; });
    if (state.status && !simulatorOn()) {
      els.notice.textContent = '当前抖音通道为「' + modeLabel(state.status.mode) + '」，本地模拟器已禁用；请直接在真实抖音私信里测试。';
      els.notice.classList.remove('hidden');
    } else {
      els.notice.classList.add('hidden');
    }
  }

  // ------------------------------------------------------------------ status / outbox
  function kv(label, value) {
    const box = el('div', 'sim-kv');
    box.appendChild(el('div', 'k', label));
    box.appendChild(el('div', 'v', value));
    return box;
  }

  function renderStatus() {
    const s = state.status;
    if (!s) return;
    els.statusBox.innerHTML = '';
    const grid = el('div', 'sim-status-grid');
    grid.appendChild(kv('运行模式', modeLabel(s.mode)));
    grid.appendChild(kv('模拟器', s.simulator_enabled ? '已开启' : '已关闭'));
    grid.appendChild(kv('Webhook 验签', s.signature_required ? '需要验签' : '模拟模式（未配密钥时免验签）'));
    grid.appendChild(kv('live 就绪', s.ready_for_live ? '是' : '否'));
    const flags = s.configured || {};
    grid.appendChild(kv('已配置凭证', [
      flags.client_key ? 'client_key ✓' : 'client_key ✗',
      flags.client_secret ? 'client_secret ✓' : 'client_secret ✗',
      flags.access_token ? 'access_token ✓' : 'access_token ✗',
      flags.open_id ? 'open_id ✓' : 'open_id ✗',
    ].join(' / ')));
    els.statusBox.appendChild(grid);
    if (!s.ready_for_live && s.missing_for_live && s.missing_for_live.length) {
      const warn = el('div', 'suggest-warning', '距离真实 live 还缺：' + s.missing_for_live.join('、'));
      warn.style.marginTop = '10px';
      els.statusBox.appendChild(warn);
    }
    els.statusNote.textContent = s.notes || '';
    els.modeBadge.className = 'badge ' + (s.mode === 'live' ? (s.ready_for_live ? 'ok' : 'warn') : (s.mode === 'off' ? 'off' : 'warn'));
    els.modeBadge.textContent = s.mode === 'live' ? (s.ready_for_live ? '抖音真实接入' : '抖音 live 待配置') : (s.mode === 'off' ? '抖音通道已停用' : '抖音模拟器模式');
    els.modeBadge.title = s.send_endpoint || '';
    updateComposer();
    renderOutbox();
  }

  function outboxStatus(status) {
    if (status === 'sent') return { label: '已发送', cls: 'sage' };
    if (status === 'simulated') return { label: '模拟发送', cls: 'gold' };
    if (status === 'failed') return { label: '发送失败', cls: 'amber' };
    return { label: status || 'pending', cls: 'gray' };
  }

  function renderOutbox() {
    els.outbox.innerHTML = '';
    const s = state.status;
    let rows = (s && s.recent_outbox) || [];
    const cid = state.detail && state.detail.conversation ? state.detail.conversation.id : '';
    if (cid) rows = rows.filter(function (r) { return r.conversation_id === cid; });
    if (!rows.length) {
      els.outbox.appendChild(el('div', 'empty-small', '暂无出站消息。发一条私信后，这里会出现 AI/人工回复的发送记录。'));
      return;
    }
    rows.slice(0, 8).forEach(function (r) {
      const item = el('div', 'outbox-item');
      const head = el('div', 'outbox-head');
      head.appendChild(el('span', null, (r.id ? '#' + r.id + ' · ' : '') + formatTime(r.created_at, 'datetime')));
      const st = outboxStatus(r.status);
      head.appendChild(el('span', 'chip ' + st.cls, st.label));
      item.appendChild(head);
      item.appendChild(el('div', 'outbox-text', r.text || ''));
      if (r.error) item.appendChild(el('div', 'outbox-error', r.error));
      els.outbox.appendChild(item);
    });
  }

  async function loadStatus() {
    try {
      state.status = await apiGet('/api/douyin/status');
      renderStatus();
    } catch (e) { /* 静默，页面其他部分继续 */ }
  }

  // ------------------------------------------------------------------ session / chat
  function signature(detail) {
    if (!detail || !detail.conversation) return '';
    const c = detail.conversation;
    const msgs = detail.messages || [];
    const last = msgs.length ? msgs[msgs.length - 1].id : 0;
    return [c.id, c.updated_at, c.status, c.intent, msgs.length, last, detail.lead ? detail.lead.id : 0].join('|');
  }

  function scrollChat() {
    requestAnimationFrame(function () { els.chat.scrollTop = els.chat.scrollHeight; });
  }

  function buildRow(m) {
    const isUser = m.role === 'user';
    const isHuman = m.role === 'human';
    const row = el('div', 'msg-row ' + (isUser ? 'user' : isHuman ? 'human' : 'assistant'));
    const avatar = el('div', 'msg-avatar ' + (isUser ? 'dy' : isHuman ? 'human' : 'bot'), isUser ? '抖' : isHuman ? '人' : '悦');
    const col = el('div', 'msg-col');
    if (isHuman) col.appendChild(el('span', 'msg-role-tag', '人工顾问'));
    const bubble = el('div', 'msg-bubble');
    if (isUser) bubble.textContent = m.content;
    else bubble.innerHTML = renderRich(m.content);
    col.appendChild(bubble);
    let meta = formatTime(m.created_at, 'datetime');
    if (m.meta && m.meta.recommendation) meta += ' · 含推荐方案';
    col.appendChild(el('div', 'msg-meta', meta));
    row.appendChild(avatar);
    row.appendChild(col);
    return row;
  }

  function renderChat() {
    const detail = state.detail;
    els.chat.innerHTML = '';
    if (!detail || !detail.conversation) {
      const empty = el('div', 'empty-small', '还没有消息。用上面的模拟抖音账号发一条私信试试，例如：想了解一下项目，最近脸很干。');
      empty.style.padding = '24px 8px';
      els.chat.appendChild(empty);
      els.chatStatus.innerHTML = '';
      els.chatStatus.appendChild(el('span', 'chip gray', '未开始'));
      renderOutbox();
      return;
    }
    const c = detail.conversation;
    (detail.messages || []).forEach(function (m) { els.chat.appendChild(buildRow(m)); });
    if (state.busy) {
      const row = el('div', 'typing-row');
      row.appendChild(el('div', 'msg-avatar bot', '悦'));
      const bubble = el('div', 'typing-bubble');
      bubble.appendChild(el('i')); bubble.appendChild(el('i')); bubble.appendChild(el('i'));
      row.appendChild(bubble);
      els.chat.appendChild(row);
    }
    scrollChat();
    // header chips
    els.chatStatus.innerHTML = '';
    const st = c.status === 'human' ? { label: '人工服务中', cls: 'amber' } : (c.status === 'closed' ? { label: '已结束', cls: 'gray' } : { label: 'AI 接待中', cls: 'rose' });
    els.chatStatus.appendChild(el('span', 'chip ' + st.cls, st.label));
    if (detail.lead) els.chatStatus.appendChild(el('span', 'chip gold', '已留资' + (detail.lead.project ? ' · ' + detail.lead.project : '')));
    renderOutbox();
  }

  function applyDetail(detail) {
    state.detail = detail || null;
    state.sig = signature(detail);
    renderChat();
  }

  async function loadSession() {
    if (!state.userId || state.pollingBusy || state.busy) return;
    const seq = ++sessionSeq;
    state.pollingBusy = true;
    try {
      const data = await apiGet('/api/douyin/simulate/session?user_id=' + encodeURIComponent(state.userId));
      if (seq !== sessionSeq) return;
      const detail = data ? data.state : null;
      const sig = signature(detail);
      if (sig !== state.sig) applyDetail(detail);
    } catch (e) { /* ignore */ }
    finally { state.pollingBusy = false; }
  }

  async function sendMessage(override) {
    if (state.busy || !simulatorOn()) return;
    const text = (override !== undefined ? override : els.input.value).trim();
    if (!text) { toast('请先输入一条私信', 'error'); return; }
    if (text.length > 1000) { toast('消息不能超过 1000 字', 'error'); return; }
    state.userId = (els.userId.value || state.userId).trim() || 'dy_new_001';
    state.nickname = (els.nickname.value || '').trim();
    state.busy = true;
    els.input.value = '';
    updateComposer();
    // 先把顾客消息显示出来（真实落库由 /simulate 完成）
    const optimistic = state.detail && state.detail.conversation
      ? Object.assign({}, state.detail, { messages: (state.detail.messages || []).concat([{ id: 'tmp_u', role: 'user', content: text, created_at: new Date().toISOString().slice(0, 19).replace('T', ' ') }]) })
      : { conversation: { id: '', status: 'bot' }, messages: [{ id: 'tmp_u', role: 'user', content: text, created_at: '' }], lead: null, leads: [] };
    state.detail = optimistic;
    renderChat();
    try {
      const resp = await apiPost('/api/douyin/simulate', { user_id: state.userId, nickname: state.nickname, text: text });
      state.busy = false;
      if (resp.ok === false) {
        toast(resp.error || '抖音模拟发送失败', 'error');
      } else if (resp.duplicate) {
        toast('重复消息（已按 server_message_id 去重）', 'info');
      } else if (resp.kind === 'ignored') {
        toast('通道已忽略：' + (resp.note || ''), 'info');
      } else if (resp.state) {
        applyDetail(resp.state);
      } else {
        await loadSession();
      }
      updateComposer();
      await loadStatus();
      loadSession();
    } catch (e) {
      state.busy = false;
      toast(e.message || '发送失败，请确认服务在运行', 'error');
      updateComposer();
      loadSession();
    }
  }

  function switchUser() {
    const uid = (els.userId.value || '').trim();
    if (!uid) { toast('请填写抖音用户 ID', 'error'); return; }
    state.userId = uid.slice(0, 80);
    state.nickname = (els.nickname.value || '').trim().slice(0, 40);
    try {
      localStorage.setItem(LS_UID, state.userId);
      localStorage.setItem(LS_NICK, state.nickname);
    } catch (e) { /* ignore */ }
    state.detail = null;
    state.sig = '';
    renderChat();
    loadSession();
    loadStatus();
  }

  function bindEvents() {
    els.sendBtn.addEventListener('click', function () { sendMessage(); });
    els.input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendMessage();
      }
    });
    els.chips.addEventListener('click', function (e) {
      const btn = e.target.closest('button[data-text]');
      if (!btn) return;
      sendMessage(btn.dataset.text || btn.textContent);
    });
    els.switchBtn.addEventListener('click', switchUser);
    [els.userId, els.nickname].forEach(function (inp) {
      inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') switchUser(); });
    });
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) { loadStatus(); loadSession(); }
    });
  }

  async function init() {
    readIds();
    bindEvents();
    await loadStatus();
    updateComposer();
    await loadSession();
  }

  setInterval(function () { loadSession(); }, 2500);
  setInterval(function () { if (!document.hidden) loadStatus(); }, 9000);

  init();
})();
