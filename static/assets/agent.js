/* 坐席工作台逻辑：会话列表、人工接管、回复、粘贴消息建议回复、AI 总开关、知识回流 */
(function () {
  'use strict';

  const { apiGet, apiPost, renderRich, formatTime, statusInfo, channelClass, qs, qsa, el, toast, copyText } = window.YY;

  const els = {
    llmBadge: qs('#llmBadge'),
    aiToggle: qs('#aiToggle'),
    inboxCounts: qs('#inboxCounts'),
    inboxTabs: qs('#inboxTabs'),
    convList: qs('#convList'),
    convTitle: qs('#convTitle'),
    convStatusChip: qs('#convStatusChip'),
    convId: qs('#convId'),
    convChannelChip: qs('#convChannelChip'),
    convMetaBar: qs('#convMetaBar'),
    agentTranscript: qs('#agentTranscript'),
    takeoverBar: qs('#takeoverBar'),
    replyInput: qs('#replyInput'),
    sendReplyBtn: qs('#sendReplyBtn'),
    releaseBtn: qs('#releaseBtn'),
    closeConvBtn: qs('#closeConvBtn'),
    customerInfo: qs('#customerInfo'),
    pasteChannel: qs('#pasteChannel'),
    pasteInput: qs('#pasteInput'),
    suggestBtn: qs('#suggestBtn'),
    suggestResult: qs('#suggestResult'),
    suggestMeta: qs('#suggestMeta'),
    suggestWarning: qs('#suggestWarning'),
    suggestText: qs('#suggestText'),
    copySuggestBtn: qs('#copySuggestBtn'),
    notifyInfo: qs('#notifyInfo'),
    testNotifyBtn: qs('#testNotifyBtn'),
    douyinInfo: qs('#douyinInfo'),
    learnModal: qs('#learnModal'),
    learnClose: qs('#learnClose'),
    learnCancel: qs('#learnCancel'),
    learnSave: qs('#learnSave'),
    learnQ: qs('#learnQ'),
    learnA: qs('#learnA'),
  };

  const state = {
    meta: null,
    convs: [],
    tab: 'all',
    selectedId: null,
    detail: null,
    lastDetailSig: '',
    listBusy: false,
    toggling: false,
    prevHumanCount: null,
    suggestText: '',
  };
  let detailSeq = 0;

  // ------------------------------------------------------------------ meta / header
  function updateMetaUI() {
    const m = state.meta;
    if (!m) return;
    if (m.llm_mode === 'demo') {
      els.llmBadge.className = 'badge off';
      els.llmBadge.textContent = '演示模式（未配置 Key）';
      els.llmBadge.title = '未调用 DeepSeek，使用本地知识库演示回复';
    } else if (m.llm_error) {
      els.llmBadge.className = 'badge warn';
      els.llmBadge.textContent = 'DeepSeek 需检查';
      els.llmBadge.title = m.llm_error;
    } else {
      els.llmBadge.className = 'badge ok';
      els.llmBadge.textContent = 'DeepSeek 已连接';
      els.llmBadge.title = m.llm_model || '';
    }
    els.aiToggle.setAttribute('aria-checked', String(!!m.ai_enabled));
    els.aiToggle.disabled = !!state.toggling;
    els.aiToggle.title = m.ai_enabled ? 'AI 自动回复：开（点击关闭，全部切回人工）' : 'AI 自动回复：关（点击开启，新会话生效）';
    els.notifyInfo.textContent = '当前通道：' + (m.notification_mode || '日志') +
      '。留资与转人工提醒会推送到这里配置的负责人渠道；未配置时只写本机 data/notify.log。';
    if (state.detail && state.detail.conversation.status === 'human') {
      els.releaseBtn.disabled = !m.ai_enabled;
      els.releaseBtn.title = m.ai_enabled ? '' : 'AI 自动回复已关闭，无法切回 AI';
    }
  }

  async function loadMeta(showError) {
    try {
      const meta = await apiGet('/api/meta');
      state.meta = meta;
      updateMetaUI();
    } catch (e) {
      if (showError) toast(e.message || '加载配置失败', 'error');
    }
  }

  async function loadDouyinStatus() {
    try {
      const s = await apiGet('/api/douyin/status');
      if (!els.douyinInfo) return;
      const modeText = s.mode === 'live' ? '真实接入 live' : (s.mode === 'off' ? '已停用 off' : '本地模拟器 simulator');
      if (s.mode === 'live') {
        els.douyinInfo.textContent = s.ready_for_live
          ? '通道模式：' + modeText + '。验签与出站已配置；真实私信会进入坐席台，人工回复会通过抖音接口发送。'
          : '通道模式：' + modeText + '，但还缺：' + (s.missing_for_live || []).join('、') + '。补齐凭证并重启后生效。';
      } else if (s.mode === 'off') {
        els.douyinInfo.textContent = '抖音通道已停用（DOUYIN_MODE=off）。';
      } else {
        els.douyinInfo.textContent = '通道模式：' + modeText + '。本地模拟器走完整通道适配（验签/去重/会话映射/自动留资/出站清洗），不调用真实抖音；真实接入需企业号授权 + 公网 HTTPS 回调。';
      }
    } catch (e) { /* ignore */ }
  }

  async function toggleAi() {
    if (state.toggling || !state.meta) return;
    state.toggling = true;
    els.aiToggle.disabled = true;
    const target = !state.meta.ai_enabled;
    try {
      const resp = await apiPost('/api/settings', { ai_enabled: target });
      state.meta = resp.meta;
      state.toggling = false;
      updateMetaUI();
      if (resp.ai_enabled) {
        toast('AI 自动回复已开启（新会话生效；已转人工的会话保持人工）', 'success');
      } else {
        toast('AI 自动回复已关闭' + (resp.switched ? '，' + resp.switched + ' 个进行中的会话已转人工' : ''), 'success');
      }
      await refreshList({ silent: true });
      await loadDetail(true);
    } catch (e) {
      state.toggling = false;
      updateMetaUI();
      toast(e.message || '切换失败', 'error');
    }
  }

  // ------------------------------------------------------------------ inbox
  function inboxStatus(status) {
    if (status === 'human') return { label: '待接待', cls: 'amber' };
    if (status === 'bot') return { label: 'AI 接待中', cls: 'rose' };
    return { label: '已结束', cls: 'gray' };
  }

  function renderCounts() {
    const all = state.convs.length;
    const human = state.convs.filter(function (c) { return c.status === 'human'; }).length;
    const bot = state.convs.filter(function (c) { return c.status === 'bot'; }).length;
    els.inboxCounts.textContent = human + ' 待接待 · ' + bot + ' AI 中 · ' + all + ' 全部';
  }

  function renderList() {
    const list = state.convs.filter(function (c) { return state.tab === 'all' || c.status === state.tab; });
    els.convList.innerHTML = '';
    if (!list.length) {
      const hint = state.tab === 'human' ? '暂无待接待会话。' : state.tab === 'bot' ? '暂无 AI 接待中的会话。' :
        state.tab === 'closed' ? '暂无已结束会话。' : '还没有会话。可先到「客户对话页」发起一次咨询。';
      const empty = el('div', 'empty-small', hint);
      empty.style.padding = '16px 10px';
      els.convList.appendChild(empty);
      return;
    }
    list.forEach(function (c) {
      const item = el('div', 'conv-item' + (c.id === state.selectedId ? ' active' : ''));
      item.dataset.id = c.id;

      const row1 = el('div', 'conv-row1');
      row1.appendChild(el('span', 'conv-name', c.lead_name || '访客'));
      row1.appendChild(el('span', 'conv-time', formatTime(c.updated_at, 'datetime')));
      item.appendChild(row1);

      const preview = c.last_message ? c.last_message.replace(/\s+/g, ' ') : '（暂无消息）';
      item.appendChild(el('div', 'conv-preview', preview));

      const tags = el('div', 'conv-tags');
      const st = inboxStatus(c.status);
      tags.appendChild(el('span', 'chip ' + st.cls, st.label));
      tags.appendChild(el('span', 'chip ' + channelClass(c.channel), c.channel));
      if (c.lead_count > 0) tags.appendChild(el('span', 'chip gold', '已留资' + (c.lead_project ? ' · ' + c.lead_project : '')));
      item.appendChild(tags);

      item.addEventListener('click', function () { selectConversation(c.id); });
      els.convList.appendChild(item);
    });
  }

  async function refreshList(opts) {
    opts = opts || {};
    if (state.listBusy) return;
    state.listBusy = true;
    try {
      const data = await apiGet('/api/agent/conversations');
      const convs = data.conversations || [];
      const human = convs.filter(function (c) { return c.status === 'human'; }).length;
      if (!opts.initial && !opts.silent && state.prevHumanCount !== null && human > state.prevHumanCount) {
        toast('有新的待接待会话', 'info');
      }
      state.prevHumanCount = human;
      state.convs = convs;
      renderCounts();
      renderList();
    } catch (e) {
      if (opts.initial) toast(e.message || '加载会话列表失败', 'error');
    } finally {
      state.listBusy = false;
    }
  }

  // ------------------------------------------------------------------ detail
  function detailSig(st) {
    if (!st || !st.conversation) return '';
    const c = st.conversation;
    const msgs = st.messages || [];
    const last = msgs.length ? msgs[msgs.length - 1].id : 0;
    const lastLead = st.lead ? st.lead.id : 0;
    const meta = state.meta || {};
    return [c.id, c.updated_at, c.status, c.csat, c.handoff_reason, c.intent, c.channel, msgs.length, last, lastLead,
      (st.leads || []).length, st.ai_enabled, st.after_hours, meta.ai_enabled, meta.llm_mode, meta.llm_error || ''].join('|');
  }

  async function loadDetail(force) {
    if (!state.selectedId) return;
    const id = state.selectedId;
    const seq = ++detailSeq;
    try {
      const st = await apiGet('/api/agent/conversations/' + encodeURIComponent(id));
      if (seq !== detailSeq || id !== state.selectedId) return;
      const sig = detailSig(st);
      if (force || sig !== state.lastDetailSig) {
        const prevId = state.detail && state.detail.conversation ? state.detail.conversation.id : null;
        const convChanged = prevId !== st.conversation.id;
        state.lastDetailSig = sig;
        state.detail = st;
        renderDetail(convChanged);
      }
    } catch (e) {
      if (seq !== detailSeq) return;
      if (e.status === 404) {
        state.selectedId = null;
        state.detail = null;
        state.lastDetailSig = '';
        renderEmptyDetail();
        refreshList({ silent: true });
      }
    }
  }

  async function selectConversation(id) {
    if (!id) return;
    state.selectedId = id;
    try { history.replaceState(null, '', '#' + id); } catch (e) { /* ignore */ }
    renderList();
    state.lastDetailSig = '';
    await loadDetail(true);
  }

  function setDetail(st, opts) {
    opts = opts || {};
    const prevId = state.detail && state.detail.conversation ? state.detail.conversation.id : null;
    const convChanged = prevId !== st.conversation.id;
    state.detail = st;
    state.lastDetailSig = detailSig(st);
    renderDetail(convChanged);
    if (opts.clearInput) els.replyInput.value = '';
    if (opts.focusInput) els.replyInput.focus();
  }

  function renderEmptyDetail() {
    els.convTitle.textContent = '未选择会话';
    els.convStatusChip.innerHTML = '';
    els.convId.textContent = '';
    els.convChannelChip.innerHTML = '';
    els.convMetaBar.innerHTML = '';
    els.agentTranscript.innerHTML = '';
    const empty = el('div', 'agent-empty');
    empty.innerHTML = '从左侧选择一个会话开始查看。<br>没有会话时，可先到「客户对话页」发起一次咨询。';
    els.agentTranscript.appendChild(empty);
    els.customerInfo.innerHTML = '';
    els.customerInfo.appendChild(el('div', 'customer-empty', '选择会话后显示客户信息与留资。'));
    els.takeoverBar.className = 'takeover-bar hidden';
    els.takeoverBar.innerHTML = '';
    els.replyInput.value = '';
    els.replyInput.disabled = true;
    els.replyInput.placeholder = '接管会话后可输入人工回复…';
    els.sendReplyBtn.disabled = true;
    els.sendReplyBtn.classList.remove('hidden');
    els.releaseBtn.classList.add('hidden');
    els.closeConvBtn.classList.add('hidden');
  }

  function canLearn(m) {
    if (m.role !== 'assistant' && m.role !== 'human') return false;
    const kind = (m.meta && m.meta.kind) || '';
    if (['greeting', 'closing', 'lead_confirmation', 'human_takeover', 'ai_disabled', 'ai_resumed'].indexOf(kind) >= 0) return false;
    return true;
  }

  function buildAgentMessageRow(m) {
    const isUser = m.role === 'user';
    const isHuman = m.role === 'human';
    const row = el('div', 'msg-row ' + (isUser ? 'user' : isHuman ? 'human' : 'assistant'));
    const avatar = el('div', 'msg-avatar ' + (isUser ? 'user' : isHuman ? 'human' : 'bot'), isUser ? '顾' : isHuman ? '人' : '机');

    const col = el('div', 'msg-col');
    const top = el('div', 'msg-row-top');
    if (isHuman) top.appendChild(el('span', 'msg-role-tag', '人工顾问'));
    else if (!isUser) top.appendChild(el('span', 'msg-role-tag', 'AI 助手'));
    if (m.meta && m.meta.recommendation) top.appendChild(el('span', 'chip gold', '含推荐方案'));
    top.appendChild(el('span', 'msg-meta', formatTime(m.created_at, 'datetime')));
    col.appendChild(top);

    const bubble = el('div', 'msg-bubble');
    if (isUser) bubble.textContent = m.content;
    else bubble.innerHTML = renderRich(m.content);
    col.appendChild(bubble);

    if (m.sources && m.sources.length && m.role === 'assistant') {
      col.appendChild(el('div', 'msg-sources', '参考：' + m.sources.join('；')));
    }

    if (canLearn(m)) {
      const actions = el('div', 'agent-msg-actions');
      const btn = el('button', 'msg-action-btn', '收录为知识');
      btn.type = 'button';
      btn.dataset.msgId = String(m.id);
      actions.appendChild(btn);
      col.appendChild(actions);
    }

    row.appendChild(avatar);
    row.appendChild(col);
    return row;
  }

  function renderTranscript(st, convChanged) {
    const box = els.agentTranscript;
    const keepBottom = convChanged || (box.scrollHeight - box.scrollTop - box.clientHeight < 180);
    box.innerHTML = '';
    const msgs = st.messages || [];
    if (!msgs.length) {
      box.appendChild(el('div', 'agent-empty', '暂无消息'));
      return;
    }
    msgs.forEach(function (m) { box.appendChild(buildAgentMessageRow(m)); });
    if (keepBottom) requestAnimationFrame(function () { box.scrollTop = box.scrollHeight; });
  }

  function renderReplyArea(conv, convChanged) {
    const bar = els.takeoverBar;
    bar.className = 'takeover-bar';
    bar.innerHTML = '';
    els.releaseBtn.classList.add('hidden');
    els.closeConvBtn.classList.add('hidden');
    els.sendReplyBtn.classList.remove('hidden');

    if (conv.status === 'bot') {
      bar.classList.remove('hidden');
      bar.appendChild(el('span', null, '当前由 AI 助手接待。需要介入时可接管会话，接管后 AI 暂停自动回复。'));
      const btn = el('button', 'btn primary small-btn', '接管会话');
      btn.type = 'button';
      btn.id = 'takeoverBtn';
      btn.addEventListener('click', takeoverConv);
      bar.appendChild(btn);
      els.replyInput.disabled = true;
      els.replyInput.placeholder = '接管会话后可输入人工回复…';
      els.sendReplyBtn.disabled = true;
      els.closeConvBtn.classList.remove('hidden');
      els.closeConvBtn.disabled = false;
    } else if (conv.status === 'human') {
      bar.classList.add('hidden');
      els.replyInput.disabled = false;
      els.replyInput.placeholder = '输入回复，Enter 发送，Shift+Enter 换行';
      els.sendReplyBtn.disabled = false;
      els.releaseBtn.classList.remove('hidden');
      const aiOn = !!(state.meta && state.meta.ai_enabled);
      els.releaseBtn.disabled = !aiOn;
      els.releaseBtn.title = aiOn ? '' : 'AI 自动回复已关闭，无法切回 AI';
      els.closeConvBtn.classList.remove('hidden');
      els.closeConvBtn.disabled = false;
    } else {
      bar.classList.remove('hidden');
      bar.classList.add('closed');
      bar.appendChild(el('span', null, '会话已结束。'));
      els.replyInput.disabled = true;
      els.replyInput.placeholder = '会话已结束';
      els.sendReplyBtn.disabled = true;
    }
    if (convChanged) els.replyInput.value = '';
  }

  function metaItem(label, value) {
    const s = el('span');
    s.appendChild(el('b', null, label + '：'));
    s.appendChild(document.createTextNode(value || '—'));
    return s;
  }

  function renderCustomerInfo(st) {
    els.customerInfo.innerHTML = '';
    const c = st.conversation;
    const info = el('div', 'info-grid');
    function item(label, value, mono) {
      const wrap = el('div', 'info-item');
      wrap.appendChild(el('div', 'info-label', label));
      wrap.appendChild(el('div', 'info-value' + (mono ? ' mono' : ''), value || '—'));
      info.appendChild(wrap);
    }
    item('渠道', c.channel);
    item('状态', statusInfo(c.status).label);
    item('创建时间', formatTime(c.created_at, 'datetime'));
    item('CSAT', c.csat !== null && c.csat !== undefined ? c.csat + ' 星' : '未评价');
    item('意向项目', c.intent || '未识别');
    item('转人工原因', c.handoff_reason || '—');
    const idWrap = el('div', 'info-item');
    idWrap.style.gridColumn = '1 / -1';
    idWrap.appendChild(el('div', 'info-label', '会话编号'));
    idWrap.appendChild(el('div', 'info-value mono', c.id));
    info.appendChild(idWrap);
    els.customerInfo.appendChild(info);

    const leads = st.leads || [];
    if (!leads.length) {
      els.customerInfo.appendChild(el('div', 'customer-empty', '暂未留资。顾客在对话中留下联系方式后，会显示在这里。'));
      return;
    }
    leads.forEach(function (l) {
      const box = el('div', 'lead-box');
      const head = el('div', 'lead-box-head');
      head.appendChild(el('span', null, '留资 #' + l.id));
      head.appendChild(el('span', 'chip gold', l.status || '待跟进'));
      box.appendChild(head);
      function line(label, value, cls) {
        const div = el('div', 'lead-box-row');
        div.appendChild(el('b', null, label + '：'));
        div.appendChild(el('span', cls || '', value || '—'));
        box.appendChild(div);
      }
      line('称呼', l.name || '未留');
      line('联系方式', (l.contact_type || '') + ' ' + (l.contact || ''), 'lead-contact');
      line('意向项目', l.project);
      line('方便联系', l.contact_time);
      line('隐私声明', l.consent ? '已同意' : '未同意');
      line('提交时间', formatTime(l.created_at, 'datetime'));
      els.customerInfo.appendChild(box);
    });
  }

  function renderDetail(convChanged) {
    const st = state.detail;
    if (!st) { renderEmptyDetail(); return; }
    const c = st.conversation;
    const lead = st.lead;

    els.convTitle.textContent = lead && lead.name ? lead.name : '访客';
    els.convId.textContent = '#' + c.id;

    const stInfo = statusInfo(c.status);
    els.convStatusChip.innerHTML = '';
    els.convStatusChip.appendChild(el('span', 'chip ' + stInfo.cls, stInfo.label));
    els.convChannelChip.innerHTML = '';
    els.convChannelChip.appendChild(el('span', 'chip ' + channelClass(c.channel), c.channel));

    els.convMetaBar.innerHTML = '';
    const msgs = st.messages || [];
    els.convMetaBar.appendChild(metaItem('渠道', c.channel));
    els.convMetaBar.appendChild(metaItem('意向项目', c.intent || '未识别'));
    els.convMetaBar.appendChild(metaItem('消息', String(msgs.length)));
    els.convMetaBar.appendChild(metaItem('CSAT', c.csat !== null && c.csat !== undefined ? c.csat + ' 星' : '未评价'));
    if (c.handoff_reason) els.convMetaBar.appendChild(metaItem('转人工原因', c.handoff_reason));
    els.convMetaBar.appendChild(metaItem('创建时间', formatTime(c.created_at, 'datetime')));

    renderTranscript(st, convChanged);
    renderCustomerInfo(st);
    renderReplyArea(c, convChanged);
  }

  // ------------------------------------------------------------------ actions
  async function takeoverConv() {
    if (!state.detail) return;
    const btn = qs('#takeoverBtn');
    if (btn) btn.disabled = true;
    try {
      const st = await apiPost('/api/agent/conversations/' + encodeURIComponent(state.detail.conversation.id) + '/takeover', {});
      setDetail(st, { focusInput: true });
      toast('已接管会话，AI 已暂停自动回复', 'success');
      refreshList({ silent: true });
    } catch (e) {
      toast(e.message || '接管失败', 'error');
      loadDetail(true);
    }
  }

  async function sendAgentReply() {
    if (!state.detail || state.detail.conversation.status !== 'human') return;
    const content = els.replyInput.value.trim();
    if (!content) { toast('请输入回复内容', 'error'); els.replyInput.focus(); return; }
    if (content.length > 1000) { toast('回复不能超过 1000 字', 'error'); return; }
    els.sendReplyBtn.disabled = true;
    els.sendReplyBtn.textContent = '发送中…';
    try {
      const st = await apiPost('/api/agent/conversations/' + encodeURIComponent(state.detail.conversation.id) + '/reply', { content: content });
      state.lastDetailSig = detailSig(st);
      state.detail = st;
      renderDetail(false);
      els.replyInput.value = '';
      els.replyInput.focus();
      const box = els.agentTranscript;
      requestAnimationFrame(function () { box.scrollTop = box.scrollHeight; });
      refreshList({ silent: true });
    } catch (e) {
      toast(e.message || '发送失败', 'error');
    } finally {
      els.sendReplyBtn.textContent = '发送回复';
      if (state.detail && state.detail.conversation.status === 'human') els.sendReplyBtn.disabled = false;
    }
  }

  async function releaseConv() {
    if (!state.detail || state.detail.conversation.status !== 'human') return;
    els.releaseBtn.disabled = true;
    try {
      const st = await apiPost('/api/agent/conversations/' + encodeURIComponent(state.detail.conversation.id) + '/release', {});
      setDetail(st);
      toast('已切回 AI 助手', 'success');
      refreshList({ silent: true });
    } catch (e) {
      toast(e.message || '切回 AI 失败', 'error');
      loadDetail(true);
    }
  }

  async function closeConv() {
    if (!state.detail) return;
    els.closeConvBtn.disabled = true;
    try {
      const st = await apiPost('/api/agent/conversations/' + encodeURIComponent(state.detail.conversation.id) + '/close', {});
      setDetail(st);
      toast('会话已结束', 'success');
      refreshList({ silent: true });
    } catch (e) {
      toast(e.message || '结束会话失败', 'error');
      loadDetail(true);
    }
  }

  // ------------------------------------------------------------------ learn modal
  function openLearnModal(question, answer) {
    els.learnQ.value = question || '';
    els.learnA.value = answer || '';
    els.learnSave.disabled = false;
    els.learnSave.textContent = '写入待审核';
    els.learnModal.classList.remove('hidden');
  }

  function closeLearnModal() { els.learnModal.classList.add('hidden'); }

  async function saveLearn() {
    if (!state.detail) return;
    const q = els.learnQ.value.trim();
    const a = els.learnA.value.trim();
    if (!q || !a) { toast('问题和回答都不能为空', 'error'); return; }
    els.learnSave.disabled = true;
    els.learnSave.textContent = '写入中…';
    try {
      await apiPost('/api/agent/conversations/' + encodeURIComponent(state.detail.conversation.id) + '/learn', { question: q, answer: a });
      closeLearnModal();
      toast('已写入待审核知识库（knowledge/learned_pending.md）', 'success');
    } catch (e) {
      toast(e.message || '写入失败', 'error');
    } finally {
      els.learnSave.disabled = false;
      els.learnSave.textContent = '写入待审核';
    }
  }

  // ------------------------------------------------------------------ suggest / notify
  function renderSuggest(resp) {
    state.suggestText = resp.reply || '';
    els.suggestMeta.innerHTML = '';
    let modeLabel = '演示模式';
    if (resp.mode === 'deepseek') modeLabel = 'DeepSeek 生成';
    else if (resp.mode === 'demo_fallback') modeLabel = '已降级演示回复';
    els.suggestMeta.appendChild(el('span', 'chip rose', modeLabel));
    if (resp.must_handoff) els.suggestMeta.appendChild(el('span', 'chip amber', '建议转人工'));
    else if (resp.unsure) els.suggestMeta.appendChild(el('span', 'chip amber', '知识库未覆盖'));
    (resp.sources || []).forEach(function (s) { els.suggestMeta.appendChild(el('span', 'chip gray', '参考：' + s)); });

    let warning = '';
    if (resp.must_handoff) {
      warning = '建议转人工：' + (resp.trigger || '该消息触发转人工规则') + '。请交给门店同事跟进处理，不要让 AI 自行答复。';
    } else if (resp.unsure) {
      warning = '知识库里没有确切答案，建议不要直接发送；先向门店确认，或邀请顾客留下联系方式。';
    }
    els.suggestWarning.textContent = warning;
    els.suggestWarning.classList.toggle('hidden', !warning);
    els.suggestText.textContent = resp.reply || '';
    els.suggestResult.classList.remove('hidden');
  }

  async function doSuggest() {
    const message = els.pasteInput.value.trim();
    if (!message) { toast('请先粘贴顾客消息', 'error'); els.pasteInput.focus(); return; }
    els.suggestBtn.disabled = true;
    els.suggestBtn.textContent = '生成中…';
    try {
      const resp = await apiPost('/api/agent/suggest', { message: message, channel: els.pasteChannel.value || '微信私信' });
      renderSuggest(resp);
    } catch (e) {
      toast(e.message || '生成建议回复失败', 'error');
    } finally {
      els.suggestBtn.disabled = false;
      els.suggestBtn.textContent = '生成建议回复';
    }
  }

  async function doTestNotify() {
    els.testNotifyBtn.disabled = true;
    els.testNotifyBtn.textContent = '发送中…';
    try {
      const res = await apiPost('/api/notifications/test', {});
      const channels = (res.channels || []).join('、');
      if (res.external) toast('测试通知已发送到：' + channels, 'success');
      else toast('未配置外部通道，已写入本地日志（' + (res.detail || 'data/notify.log') + '）', 'info');
      loadMeta(false);
    } catch (e) {
      toast(e.message || '测试通知发送失败', 'error');
    } finally {
      els.testNotifyBtn.disabled = false;
      els.testNotifyBtn.textContent = '发送一条测试通知';
    }
  }

  // ------------------------------------------------------------------ events
  function bindEvents() {
    els.aiToggle.addEventListener('click', toggleAi);
    els.inboxTabs.addEventListener('click', function (e) {
      const btn = e.target.closest('button[data-tab]');
      if (!btn) return;
      state.tab = btn.dataset.tab;
      qsa('button[data-tab]', els.inboxTabs).forEach(function (b) { b.classList.toggle('active', b === btn); });
      renderList();
    });

    els.agentTranscript.addEventListener('click', function (e) {
      const btn = e.target.closest('.msg-action-btn');
      if (!btn || !state.detail) return;
      const id = Number(btn.dataset.msgId);
      const msgs = state.detail.messages || [];
      const idx = msgs.findIndex(function (m) { return m.id === id; });
      if (idx < 0) return;
      let q = '';
      for (let i = idx - 1; i >= 0; i--) {
        if (msgs[i].role === 'user') { q = msgs[i].content; break; }
      }
      openLearnModal(q, msgs[idx].content);
    });

    els.sendReplyBtn.addEventListener('click', sendAgentReply);
    els.replyInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendAgentReply();
      }
    });
    els.releaseBtn.addEventListener('click', releaseConv);
    els.closeConvBtn.addEventListener('click', closeConv);

    els.suggestBtn.addEventListener('click', doSuggest);
    els.copySuggestBtn.addEventListener('click', async function () {
      if (!state.suggestText) return;
      const ok = await copyText(state.suggestText);
      toast(ok ? '已复制到剪贴板，可粘贴发送' : '复制失败，请手动选择文字复制', ok ? 'success' : 'error');
    });
    els.testNotifyBtn.addEventListener('click', doTestNotify);

    els.learnClose.addEventListener('click', closeLearnModal);
    els.learnCancel.addEventListener('click', closeLearnModal);
    els.learnModal.addEventListener('click', function (e) { if (e.target === els.learnModal) closeLearnModal(); });
    els.learnSave.addEventListener('click', saveLearn);

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !els.learnModal.classList.contains('hidden')) closeLearnModal();
    });

    window.addEventListener('hashchange', function () {
      const id = decodeURIComponent(location.hash.replace(/^#/, ''));
      if (id && id !== state.selectedId) selectConversation(id);
    });

    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) {
        refreshList({ silent: true });
        loadDetail(true);
        loadMeta(false);
        loadDouyinStatus();
      }
    });
  }

  // ------------------------------------------------------------------ init
  async function init() {
    bindEvents();
    await loadMeta(true);
    loadDouyinStatus();
    const hashId = decodeURIComponent(location.hash.replace(/^#/, ''));
    if (hashId) state.selectedId = hashId;
    await refreshList({ initial: true });
    if (!state.selectedId && state.convs.length) {
      state.selectedId = state.convs[0].id;
    }
    if (state.selectedId) {
      try { history.replaceState(null, '', '#' + state.selectedId); } catch (e) { /* ignore */ }
      renderList();
      await loadDetail(true);
    } else {
      renderEmptyDetail();
    }
  }

  setInterval(function () { refreshList(); }, 4000);
  setInterval(function () { loadDetail(false); }, 2200);
  setInterval(function () { if (!document.hidden) loadMeta(false); }, 15000);
  setInterval(function () { if (!document.hidden) loadDouyinStatus(); }, 20000);

  init();
})();
