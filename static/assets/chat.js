/* 客户对话演示页逻辑 */
(function () {
  'use strict';

  const { apiGet, apiPost, renderRich, formatTime, qs, el, toast } = window.YY;
  const STORAGE_KEY = 'yueyan_conv_v1';
  let storageKey = STORAGE_KEY;

  const els = {
    channelSelect: qs('#channelSelect'),
    afterHoursBadge: qs('#afterHoursBadge'),
    noticeBanner: qs('#noticeBanner'),
    endBtn: qs('#endBtn'),
    newChatBtn: qs('#newChatBtn'),
    statusDot: qs('#statusDot'),
    statusText: qs('#statusText'),
    chatScroll: qs('#chatScroll'),
    transcript: qs('#transcript'),
    cards: qs('#cards'),
    quickChips: qs('#quickChips'),
    leadBtn: qs('#leadBtn'),
    input: qs('#input'),
    sendBtn: qs('#sendBtn'),
    closedBar: qs('#closedBar'),
    restartBtn: qs('#restartBtn'),
    brandHours: qs('#brandHours'),
    brandAddress: qs('#brandAddress'),
    privacyModal: qs('#privacyModal'),
    privacyClose: qs('#privacyClose'),
    privacyOk: qs('#privacyOk'),
  };

  const state = {
    meta: null,
    conv: null,
    messages: [],
    lead: null,
    after_hours: false,
    ai_enabled: true,
    loading: true,
    sending: false,
    polling: false,
    pollingBusy: false,
    sig: '',
    leadFormOpen: false,
    csatOpen: false,
    prefillProject: '',
    scrollTargetMsgId: null,
  };
  let tempSeq = 0;

  const CSAT_LABELS = { 1: '非常不满意', 2: '不满意', 3: '一般', 4: '满意', 5: '非常满意' };

  // ------------------------------------------------------------------ utils
  function signature(st) {
    if (!st || !st.conversation) return '';
    const c = st.conversation;
    const last = (st.messages || []).length ? st.messages[st.messages.length - 1].id : 0;
    return [c.id, c.updated_at, c.status, c.csat, c.handoff_reason, c.lead_form_shown, (st.lead && st.lead.id) || 0,
      (st.messages || []).length, last, st.after_hours, st.ai_enabled].join('|');
  }

  function saveConvId(id) {
    try { localStorage.setItem(storageKey, id); } catch (e) { /* ignore */ }
  }

  function clearConvId() {
    try { localStorage.removeItem(storageKey); } catch (e) { /* ignore */ }
  }

  function scrollToBottom() {
    const jump = function () { els.chatScroll.scrollTop = els.chatScroll.scrollHeight; };
    requestAnimationFrame(jump);
    setTimeout(jump, 80);
    setTimeout(jump, 220);
  }

  function autoResize() {
    els.input.style.height = 'auto';
    els.input.style.height = Math.min(els.input.scrollHeight, 112) + 'px';
  }

  // ------------------------------------------------------------------ render
  function buildMessageRow(m) {
    const isUser = m.role === 'user';
    const isHuman = m.role === 'human';
    const row = el('div', 'msg-row ' + (isUser ? 'user' : isHuman ? 'human' : 'assistant'));
    if (!m.temp && m.id !== undefined && m.id !== null) row.dataset.msgId = String(m.id);
    const avatar = el('div', 'msg-avatar ' + (isUser ? 'user' : isHuman ? 'human' : 'bot'), isUser ? '我' : isHuman ? '顾' : '悦');
    const col = el('div', 'msg-col');
    if (isHuman) col.appendChild(el('span', 'msg-role-tag', '人工顾问'));
    const bubble = el('div', 'msg-bubble');
    if (isUser) {
      bubble.textContent = m.content;
    } else {
      bubble.innerHTML = renderRich(m.content);
    }
    col.appendChild(bubble);
    if (!m.temp && m.created_at) col.appendChild(el('div', 'msg-meta', formatTime(m.created_at, 'time')));
    row.appendChild(avatar);
    row.appendChild(col);
    return row;
  }

  // 需求识别后的“推荐方案 + 推荐项目”卡片（来自 assistant 消息的 meta.recommendation）
  function buildRecommendationCard(rec) {
    const card = el('div', 'inline-card reco-card');

    const head = el('div', 'reco-head');
    const headMain = el('div', 'reco-head-main');
    headMain.appendChild(el('div', 'reco-eyebrow', '为你推荐 · 需求匹配'));
    headMain.appendChild(el('h4', 'reco-plan-title', rec.plan_name || '推荐方案'));
    head.appendChild(headMain);
    head.appendChild(el('span', 'chip gold', rec.concern_name || '已识别需求'));
    card.appendChild(head);

    if (rec.summary) card.appendChild(el('p', 'reco-summary', rec.summary));

    const steps = rec.plan_steps || [];
    if (steps.length) {
      card.appendChild(el('div', 'reco-label', '方案思路'));
      const stepsWrap = el('div', 'reco-steps');
      steps.forEach(function (step, idx) {
        const row = el('div', 'reco-step');
        row.appendChild(el('span', 'reco-step-num', String(idx + 1)));
        const body = el('div', 'reco-step-body');
        const title = String(step.title || '').replace(/^第\s*\d+\s*步\s*[：:]\s*/, '');
        if (title) body.appendChild(el('div', 'reco-step-title', title));
        if (step.detail) body.appendChild(el('div', 'reco-step-detail', step.detail));
        row.appendChild(body);
        stepsWrap.appendChild(row);
      });
      card.appendChild(stepsWrap);
    }

    const recs = rec.recommendations || [];
    if (recs.length) {
      card.appendChild(el('div', 'reco-label', '推荐项目'));
      const list = el('div', 'reco-projects');
      recs.forEach(function (r) {
        const item = el('div', 'reco-item');
        const top = el('div', 'reco-item-top');
        top.appendChild(el('div', 'reco-item-name', r.project || ''));
        if (r.tag) {
          const strongTag = /重点|首选|推荐/.test(r.tag);
          top.appendChild(el('span', 'chip ' + (strongTag ? 'rose' : 'sage'), r.tag));
        }
        item.appendChild(top);
        const meta = [r.price_text, r.duration].filter(Boolean).join(' · ');
        if (meta) item.appendChild(el('div', 'reco-item-meta', meta));
        if (r.reason) item.appendChild(el('div', 'reco-item-reason', r.reason));
        list.appendChild(item);
      });
      card.appendChild(list);
    }

    if (rec.caution) {
      const caution = el('div', 'reco-caution');
      caution.appendChild(el('strong', null, '需要注意：'));
      caution.appendChild(document.createTextNode(rec.caution));
      card.appendChild(caution);
    }
    if (rec.followup_question) {
      const follow = el('div', 'reco-followup');
      follow.appendChild(el('strong', null, '想再了解一下：'));
      follow.appendChild(document.createTextNode(rec.followup_question));
      card.appendChild(follow);
    }

    const foot = el('div', 'reco-foot');
    foot.appendChild(el('div', 'reco-disclaimer', rec.disclaimer || '以上为日常保养建议，不构成诊断或疗效承诺；具体方案以到店评估为准。'));
    if (state.lead) {
      foot.appendChild(el('span', 'chip gold', '已留资，门店同事会联系您'));
    } else if (state.conv && state.conv.status !== 'closed') {
      const btn = el('button', 'btn primary small-btn', '预约 / 留资');
      btn.type = 'button';
      btn.addEventListener('click', function () {
        state.prefillProject = (rec.recommendations && rec.recommendations[0] && rec.recommendations[0].project) || '';
        openLeadForm();
      });
      foot.appendChild(btn);
    }
    card.appendChild(foot);
    return card;
  }

  function buildTypingRow() {
    const row = el('div', 'typing-row');
    row.appendChild(el('div', 'msg-avatar bot', '悦'));
    const bubble = el('div', 'typing-bubble');
    bubble.appendChild(el('i'));
    bubble.appendChild(el('i'));
    bubble.appendChild(el('i'));
    row.appendChild(bubble);
    return row;
  }

  function renderMessages() {
    els.transcript.innerHTML = '';
    const msgs = state.messages || [];
    if (!msgs.length && state.loading) {
      els.transcript.appendChild(el('div', 'chat-empty', '正在连接门店客服…'));
      return;
    }
    if (!msgs.length && !state.loading) {
      els.transcript.appendChild(el('div', 'chat-empty', '暂时没有对话内容，可以点「新对话」重试。'));
      return;
    }
    msgs.forEach(function (m) {
      els.transcript.appendChild(buildMessageRow(m));
      if (m.role !== 'user' && m.meta && m.meta.recommendation) {
        els.transcript.appendChild(buildRecommendationCard(m.meta.recommendation));
      }
    });
    if (state.sending) els.transcript.appendChild(buildTypingRow());

    // 推荐回答较长：滚动到这条回答的顶部，让顾客从“需求回应 + 推荐方案”开始读
    if (state.scrollTargetMsgId !== null && state.scrollTargetMsgId !== undefined) {
      const targetId = state.scrollTargetMsgId;
      state.scrollTargetMsgId = null;
      const target = els.transcript.querySelector('[data-msg-id="' + targetId + '"]');
      if (target) {
        const top = target.getBoundingClientRect().top - els.chatScroll.getBoundingClientRect().top + els.chatScroll.scrollTop - 6;
        requestAnimationFrame(function () { els.chatScroll.scrollTop = Math.max(0, top); });
        return;
      }
    }
    scrollToBottom();
  }

  function updateStatus() {
    const conv = state.conv;
    if (!conv) {
      els.statusDot.className = 'status-dot';
      els.statusText.textContent = state.loading ? '连接中…' : '未连接';
      return;
    }
    const status = conv.status;
    els.statusDot.className = 'status-dot' + (status === 'human' ? ' human' : status === 'closed' ? ' closed' : '');
    let text = '';
    if (status === 'bot') {
      text = state.after_hours ? 'AI 助手 · 非人工时段' : 'AI 助手在线';
    } else if (status === 'human') {
      if (!state.ai_enabled) text = '人工服务中（AI 已关闭）';
      else text = state.after_hours ? '已登记 · 等待人工上线' : '人工顾问服务中';
    } else {
      text = '咨询已结束';
    }
    els.statusText.textContent = text;
  }

  function updateChrome() {
    const after = !!state.after_hours;
    els.afterHoursBadge.classList.toggle('hidden', !after);
    els.noticeBanner.classList.toggle('hidden', !after);
    if (state.meta) {
      els.brandHours.textContent = state.meta.hours || '';
      els.brandAddress.textContent = (state.meta.brand && state.meta.brand.address) || '';
    }
    const hasConv = !!state.conv;
    const userCount = (state.messages || []).filter(function (m) { return m.role === 'user'; }).length;
    const showChips = hasConv && !state.loading && !state.sending && state.conv.status !== 'closed' && userCount === 0;
    els.quickChips.classList.toggle('hidden', !showChips);
    updateStatus();
  }

  function syncComposer() {
    const hasConv = !!state.conv;
    const closed = hasConv && state.conv.status === 'closed';
    els.input.disabled = !hasConv || closed || state.sending;
    els.sendBtn.disabled = !hasConv || closed || state.sending;
    els.endBtn.classList.toggle('hidden', !hasConv || closed);
    els.endBtn.disabled = state.sending;
    els.closedBar.classList.toggle('hidden', !closed);
    els.newChatBtn.disabled = state.sending || state.loading;
    els.leadBtn.disabled = !hasConv || closed || state.sending || !!state.lead;
    els.leadBtn.textContent = state.lead ? '已留资' : '预约 / 留资';
  }

  function applyState(st) {
    if (!st || !st.conversation) return;
    state.conv = st.conversation;
    state.messages = st.messages || [];
    state.lead = st.lead || null;
    if (state.lead && qs('#leadCard')) closeLeadForm();
    state.after_hours = !!st.after_hours;
    state.ai_enabled = st.ai_enabled !== false;
    state.loading = false;
    state.sending = false;
    const ch = state.conv.channel;
    if (Array.prototype.some.call(els.channelSelect.options, function (o) { return o.value === ch; })) {
      els.channelSelect.value = ch;
    }
    renderMessages();
    updateChrome();
    syncComposer();
  }

  // ------------------------------------------------------------------ data
  async function loadMeta(showError) {
    try {
      const meta = await apiGet('/api/meta');
      state.meta = meta;
      state.after_hours = !!meta.after_hours;
      state.ai_enabled = meta.ai_enabled !== false;
      populateStatic(meta);
      updateChrome();
      updateStatus();
    } catch (e) {
      if (showError) toast(e.message || '加载配置失败', 'error');
    }
  }

  function populateStatic(meta) {
    els.brandHours.textContent = meta.hours || '';
    if (meta.brand && meta.brand.address) els.brandAddress.textContent = meta.brand.address;
  }

  async function refreshConversation() {
    if (document.hidden || !state.conv || state.sending || state.pollingBusy) return;
    state.pollingBusy = true;
    try {
      const st = await apiGet('/api/conversations/' + encodeURIComponent(state.conv.id));
      const sig = signature(st);
      if (sig !== state.sig) {
        state.sig = sig;
        applyState(st);
      }
    } catch (e) {
      if (e.status === 404) {
        clearConvId();
        state.conv = null;
      }
    } finally {
      state.pollingBusy = false;
    }
  }

  async function startNewChat() {
    if (state.sending) return;
    closeAllCards();
    state.loading = true;
    state.conv = null;
    state.messages = [];
    state.lead = null;
    state.sending = false;
    state.sig = '';
    renderMessages();
    updateChrome();
    syncComposer();
    const channel = els.channelSelect.value || '网页演示';
    try {
      const st = await apiPost('/api/conversations', { channel: channel });
      state.sig = signature(st);
      saveConvId(st.conversation.id);
      applyState(st);
      scrollToBottom();
    } catch (e) {
      state.loading = false;
      renderMessages();
      syncComposer();
      toast(e.message || '创建会话失败，请确认服务已启动', 'error');
    }
  }

  // ------------------------------------------------------------------ send
  async function sendMessage(overrideText) {
    const content = (overrideText !== undefined ? overrideText : els.input.value).trim();
    if (!content || state.sending || !state.conv || state.conv.status === 'closed') return;
    if (content.length > 1000) { toast('消息不能超过 1000 字', 'error'); return; }
    els.input.value = '';
    autoResize();
    const temp = { id: 'tmp_' + (++tempSeq), role: 'user', content: content, temp: true };
    state.messages = state.messages.concat([temp]);
    state.sending = true;
    renderMessages();
    updateChrome();
    syncComposer();
    try {
      const resp = await apiPost('/api/conversations/' + encodeURIComponent(state.conv.id) + '/messages', { content: content });
      state.sending = false;
      const msgs = (resp.state && resp.state.messages) || [];
      const last = msgs.length ? msgs[msgs.length - 1] : null;
      const hasRec = !!(last && last.role === 'assistant' && last.meta && last.meta.recommendation);
      if (hasRec) state.scrollTargetMsgId = last.id;
      state.sig = signature(resp.state);
      applyState(resp.state);
      handleActions(resp.actions || []);
      if (!hasRec) scrollToBottom();
    } catch (e) {
      state.sending = false;
      state.messages = state.messages.filter(function (m) { return !m.temp; });
      renderMessages();
      updateChrome();
      syncComposer();
      toast(e.message || '发送失败，请重试', 'error');
      refreshConversation();
    }
  }

  function handleActions(actions) {
    let opened = false;
    (actions || []).forEach(function (a) {
      if (a === 'show_lead_form') {
        if (state.conv && !state.lead) { openLeadForm(); opened = true; }
      } else if (a === 'show_csat') {
        const csatMissing = state.conv && (state.conv.csat === null || state.conv.csat === undefined);
        if (csatMissing && !qs('#csatCard')) { openCsat(); opened = true; }
      }
    });
    if (opened) scrollToBottom();
  }

  // ------------------------------------------------------------------ lead form
  function closeLeadForm() {
    const card = qs('#leadCard');
    if (card) card.remove();
    state.leadFormOpen = false;
  }

  function closeAllCards() {
    els.cards.innerHTML = '';
    state.leadFormOpen = false;
    state.csatOpen = false;
  }

  function openLeadForm() {
    if (!state.conv || state.lead) return;
    if (qs('#leadCard')) { scrollToBottom(); return; }
    state.leadFormOpen = true;
    let contactType = '手机号';

    const card = el('div', 'inline-card lead-card');
    card.id = 'leadCard';
    const closeBtn = el('button', 'card-close', '×');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', '关闭留资表单');
    closeBtn.addEventListener('click', closeLeadForm);
    card.appendChild(closeBtn);
    card.appendChild(el('h4', null, '预约 / 留资'));
    card.appendChild(el('p', 'card-sub', '留个称呼和联系方式，门店同事帮您确认项目和到店时间。手机号或微信号二选一即可，不强制手机号。'));

    const grid = el('div', 'lead-grid');
    function field(labelText, control, full) {
      const wrap = el('div', 'field' + (full ? ' full' : ''));
      wrap.appendChild(el('label', null, labelText));
      wrap.appendChild(control);
      return wrap;
    }

    const nameInput = el('input');
    nameInput.id = 'leadName';
    nameInput.type = 'text';
    nameInput.maxLength = 40;
    nameInput.placeholder = '怎么称呼您（选填）';
    nameInput.autocomplete = 'name';
    grid.appendChild(field('称呼', nameInput, false));

    const timeSelect = el('select');
    timeSelect.id = 'leadTime';
    ['任意时间', '10:00–12:00', '12:00–18:00', '18:00–22:00'].forEach(function (t) {
      const opt = el('option', null, t); opt.value = t; timeSelect.appendChild(opt);
    });
    grid.appendChild(field('方便联系时间', timeSelect, false));

    const projectSelect = el('select');
    projectSelect.id = 'leadProject';
    const ph = el('option', null, '请选择意向项目'); ph.value = ''; projectSelect.appendChild(ph);
    (state.meta && state.meta.projects ? state.meta.projects : []).forEach(function (p) {
      const opt = el('option', null, p.name); opt.value = p.name; projectSelect.appendChild(opt);
    });
    const preferred = state.prefillProject || (state.lead && state.lead.project) || (state.conv && state.conv.intent) || '';
    state.prefillProject = '';
    if (preferred) projectSelect.value = preferred;
    grid.appendChild(field('意向项目', projectSelect, true));

    const contactWrap = el('div');
    const seg = el('div', 'seg');
    ['手机号', '微信号'].forEach(function (t) {
      const b = el('button', t === contactType ? 'active' : '', t);
      b.type = 'button';
      b.dataset.type = t;
      b.addEventListener('click', function () {
        contactType = t;
        Array.prototype.forEach.call(seg.children, function (x) { x.classList.toggle('active', x === b); });
        contactInput.value = '';
        if (t === '手机号') {
          contactInput.type = 'tel'; contactInput.inputMode = 'tel'; contactInput.maxLength = 11;
          contactInput.placeholder = '请输入 11 位手机号';
        } else {
          contactInput.type = 'text'; contactInput.inputMode = 'text'; contactInput.maxLength = 40;
          contactInput.placeholder = '请输入微信号';
        }
      });
      seg.appendChild(b);
    });
    contactWrap.appendChild(seg);
    const contactInput = el('input');
    contactInput.id = 'leadContact';
    contactInput.type = 'tel';
    contactInput.inputMode = 'tel';
    contactInput.maxLength = 11;
    contactInput.placeholder = '请输入 11 位手机号';
    contactInput.autocomplete = 'tel';
    contactInput.style.marginTop = '6px';
    contactWrap.appendChild(contactInput);
    grid.appendChild(field('联系方式（手机号或微信号）', contactWrap, true));

    const consentRow = el('div', 'consent-row');
    const consent = el('input');
    consent.type = 'checkbox';
    consent.id = 'leadConsent';
    const consentText = el('span');
    consentText.appendChild(document.createTextNode('我已阅读并同意'));
    const privacyLink = el('button', 'link-btn', '《隐私声明》');
    privacyLink.type = 'button';
    privacyLink.addEventListener('click', function (e) { e.preventDefault(); openPrivacy(); });
    consentText.appendChild(privacyLink);
    consentText.appendChild(document.createTextNode('，同意门店使用以上信息与我联系。'));
    consentRow.appendChild(consent);
    consentRow.appendChild(consentText);
    grid.appendChild(consentRow);

    const errorEl = el('div', 'form-error');
    grid.appendChild(errorEl);

    const actions = el('div', 'form-actions');
    const submitBtn = el('button', 'btn primary', '提交预约');
    submitBtn.type = 'button';
    actions.appendChild(submitBtn);
    actions.appendChild(el('span', 'form-note', '信息仅用于本次咨询与预约联系'));
    grid.appendChild(actions);

    card.appendChild(grid);
    els.cards.appendChild(card);
    scrollToBottom();

    submitBtn.addEventListener('click', async function () {
      const project = projectSelect.value;
      const contact = contactInput.value.trim();
      errorEl.textContent = '';
      if (!project) { errorEl.textContent = '请选择您想了解或体验的项目。'; projectSelect.focus(); return; }
      if (!contact) { errorEl.textContent = contactType === '手机号' ? '请填写手机号。' : '请填写微信号。'; contactInput.focus(); return; }
      if (contactType === '手机号' && !/^1[3-9]\d{9}$/.test(contact.replace(/[\s-]/g, ''))) {
        errorEl.textContent = '请填写正确的 11 位手机号。'; contactInput.focus(); return;
      }
      if (!consent.checked) { errorEl.textContent = '请先勾选同意《隐私声明》。'; consent.focus(); return; }
      submitBtn.disabled = true;
      submitBtn.textContent = '提交中…';
      try {
        const payload = {
          name: nameInput.value.trim(), contact_type: contactType, contact: contact,
          project: project, contact_time: timeSelect.value || '任意时间', consent: true,
        };
        const resp = await apiPost('/api/conversations/' + encodeURIComponent(state.conv.id) + '/leads', payload);
        closeLeadForm();
        state.sig = signature(resp.state);
        applyState(resp.state);
        toast('已提交，门店同事会尽快联系您', 'success');
        if (resp.state.conversation && (resp.state.conversation.csat === null || resp.state.conversation.csat === undefined)) {
          openCsat();
        }
        scrollToBottom();
      } catch (e) {
        errorEl.textContent = e.message || '提交失败，请稍后重试';
        submitBtn.disabled = false;
        submitBtn.textContent = '提交预约';
      }
    });
  }

  // ------------------------------------------------------------------ CSAT
  function openCsat() {
    if (!state.conv) return;
    if (state.conv.csat !== null && state.conv.csat !== undefined) return;
    if (qs('#csatCard')) return;
    state.csatOpen = true;

    const card = el('div', 'inline-card csat-card');
    card.id = 'csatCard';
    const closeBtn = el('button', 'card-close', '×');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', '关闭评价');
    closeBtn.addEventListener('click', function () { card.remove(); state.csatOpen = false; });
    card.appendChild(closeBtn);
    card.appendChild(el('h4', null, '这次咨询还满意吗？'));
    card.appendChild(el('p', 'card-sub', '请给这次服务打个分（1–5 星），您的评价会帮助门店做得更好。'));

    const stars = el('div', 'csat-stars');
    const feedback = el('div', 'csat-feedback', '点击星星评分');
    const buttons = [];
    let selected = 0;
    let submitting = false;
    function paint(n) {
      buttons.forEach(function (b, idx) { b.classList.toggle('active', idx < n); });
    }
    for (let i = 1; i <= 5; i++) {
      const b = el('button', 'star-btn', '★');
      b.type = 'button';
      b.dataset.score = String(i);
      b.setAttribute('aria-label', i + ' 星 ' + CSAT_LABELS[i]);
      b.addEventListener('mouseenter', function () { if (!submitting) paint(i); });
      b.addEventListener('mouseleave', function () { if (!submitting) paint(selected); });
      b.addEventListener('click', async function () {
        if (submitting) return;
        selected = i;
        paint(selected);
        feedback.textContent = CSAT_LABELS[selected];
        submitting = true;
        buttons.forEach(function (x) { x.disabled = true; });
        try {
          const resp = await apiPost('/api/conversations/' + encodeURIComponent(state.conv.id) + '/csat', { score: selected });
          state.csatOpen = false;
          state.sig = signature(resp.state);
          applyState(resp.state);
          renderCsatThanks(card, selected);
          toast('感谢您的评价', 'success');
        } catch (e) {
          submitting = false;
          buttons.forEach(function (x) { x.disabled = false; });
          feedback.textContent = '提交失败，请再试一次';
          toast(e.message || '评分提交失败', 'error');
        }
      });
      buttons.push(b);
      stars.appendChild(b);
    }
    card.appendChild(stars);
    card.appendChild(feedback);
    els.cards.appendChild(card);
    scrollToBottom();
  }

  function renderCsatThanks(card, score) {
    card.innerHTML = '';
    const closeBtn = el('button', 'card-close', '×');
    closeBtn.type = 'button';
    closeBtn.addEventListener('click', function () { card.remove(); });
    card.appendChild(closeBtn);
    card.appendChild(el('h4', null, '谢谢您的评价'));
    const thanks = el('div', 'csat-thanks');
    thanks.appendChild(el('span', 'big-stars', '★'.repeat(score) + '☆'.repeat(5 - score)));
    thanks.appendChild(document.createTextNode('您给了 ' + score + ' 星 · ' + CSAT_LABELS[score] + '，门店会认真看待您的反馈。'));
    card.appendChild(thanks);
  }

  // ------------------------------------------------------------------ end
  async function endConversation() {
    if (!state.conv || state.conv.status === 'closed' || state.sending) return;
    state.sending = true;
    syncComposer();
    try {
      const resp = await apiPost('/api/conversations/' + encodeURIComponent(state.conv.id) + '/end', {});
      state.sending = false;
      state.sig = signature(resp.state);
      applyState(resp.state);
      handleActions(resp.actions || []);
      scrollToBottom();
    } catch (e) {
      state.sending = false;
      syncComposer();
      toast(e.message || '结束咨询失败', 'error');
    }
  }

  // ------------------------------------------------------------------ modal
  function openPrivacy() { els.privacyModal.classList.remove('hidden'); }
  function closePrivacy() { els.privacyModal.classList.add('hidden'); }

  // ------------------------------------------------------------------ events
  function bindEvents() {
    els.sendBtn.addEventListener('click', function () { sendMessage(); });

    els.input.addEventListener('input', autoResize);
    els.input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendMessage();
      }
    });

    els.quickChips.addEventListener('click', function (e) {
      const btn = e.target.closest('.quick-chip');
      if (!btn) return;
      sendMessage(btn.dataset.text || btn.textContent);
    });

    els.leadBtn.addEventListener('click', function () { openLeadForm(); });
    els.endBtn.addEventListener('click', endConversation);
    els.restartBtn.addEventListener('click', startNewChat);
    els.newChatBtn.addEventListener('click', startNewChat);

    els.channelSelect.addEventListener('change', function () {
      if (state.sending) {
        if (state.conv) els.channelSelect.value = state.conv.channel;
        return;
      }
      const channel = els.channelSelect.value;
      startNewChat();
      toast('已切换到「' + channel + '」，开启新对话', 'info');
    });

    els.privacyClose.addEventListener('click', closePrivacy);
    els.privacyOk.addEventListener('click', closePrivacy);
    els.privacyModal.addEventListener('click', function (e) { if (e.target === els.privacyModal) closePrivacy(); });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !els.privacyModal.classList.contains('hidden')) closePrivacy();
    });

    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) {
        refreshConversation();
        loadMeta(false);
      }
    });
  }

  // ------------------------------------------------------------------ init
  async function init() {
    bindEvents();
    await loadMeta(true);
    // 共用电脑：登录用户的会话 ID 与账号绑定；未启用鉴权/匿名时沿用演示键，兼容旧数据。
    try {
      const me = await apiGet('/api/auth/me');
      if (me && me.auth_enabled && me.authenticated) {
        storageKey = STORAGE_KEY + ':' + (me.username || me.role || 'user');
      }
    } catch (e) { /* 匿名客户仍可正常使用 */ }
    let saved = null;
    try { saved = localStorage.getItem(storageKey); } catch (e) { /* ignore */ }
    if (saved) {
      try {
        const st = await apiGet('/api/conversations/' + encodeURIComponent(saved));
        state.sig = signature(st);
        applyState(st);
        return;
      } catch (e) { /* 失效则新建 */ }
    }
    await startNewChat();
  }

  // 定时轮询：会话状态（人工接管 / 新消息 / 关闭）与元信息（时段 / AI 开关）
  setInterval(refreshConversation, 2500);
  setInterval(function () { if (!document.hidden) loadMeta(false); }, 30000);

  init();
})();
