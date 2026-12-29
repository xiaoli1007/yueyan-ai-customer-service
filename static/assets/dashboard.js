/* 数据看板逻辑：KPI、近 7 日趋势、Top 榜、最近线索与对话 */
(function () {
  'use strict';

  const { apiGet, apiPost, formatTime, statusInfo, channelClass, qs, qsa, el, toast } = window.YY;

  const els = {
    llmBadge: qs('#llmBadge'),
    aiToggle: qs('#aiToggle'),
    rangeTabs: qs('#rangeTabs'),
    kpiGrid: qs('#kpiGrid'),
    trendChart: qs('#trendChart'),
    topUnresolved: qs('#topUnresolved'),
    topProjects: qs('#topProjects'),
    handoffReasons: qs('#handoffReasons'),
    leadsBody: qs('#leadsBody'),
    recentConvs: qs('#recentConvs'),
  };

  const state = {
    meta: null,
    range: 'today',
    busy: false,
    toggling: false,
  };

  function fmtNum(v, digits) {
    const n = Number(v);
    if (!isFinite(n)) return String(v);
    const s = n.toFixed(digits === undefined ? 1 : digits);
    return s.replace(/\.0+$/, '');
  }

  // ------------------------------------------------------------------ meta / AI toggle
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
  }

  async function loadMeta(showError) {
    try {
      state.meta = await apiGet('/api/meta');
      updateMetaUI();
    } catch (e) {
      if (showError) toast(e.message || '加载配置失败', 'error');
    }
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
      if (resp.ai_enabled) toast('AI 自动回复已开启（新会话生效）', 'success');
      else toast('AI 自动回复已关闭' + (resp.switched ? '，' + resp.switched + ' 个进行中的会话已转人工' : ''), 'success');
      refreshAll();
    } catch (e) {
      state.toggling = false;
      updateMetaUI();
      toast(e.message || '切换失败', 'error');
    }
  }

  // ------------------------------------------------------------------ KPI
  function renderKpis(d) {
    const cards = [
      { label: '会话数', value: String(d.conversations), unit: '', sub: '共 ' + d.messages_total + ' 条消息' },
      { label: '留资数', value: String(d.leads_total), unit: '', sub: '有效线索 ' + d.leads_valid + ' · 留资会话 ' + d.lead_conversations },
      { label: '留资率', value: fmtNum(d.lead_rate, 1), unit: '%', sub: '留资会话数 ÷ 会话数' },
      { label: '平均对话轮数', value: fmtNum(d.avg_turns, 1), unit: '', sub: '按顾客消息数计' },
      { label: 'CSAT', value: d.csat_avg === null || d.csat_avg === undefined ? '—' : String(d.csat_avg), unit: d.csat_avg === null || d.csat_avg === undefined ? '' : '/ 5', sub: d.csat_count + ' 份评价 · 1–5 星' },
      { label: '转人工率', value: fmtNum(d.handoff_rate, 1), unit: '%', sub: d.handoff_count + ' 个会话转人工' },
    ];
    els.kpiGrid.innerHTML = '';
    cards.forEach(function (c) {
      const card = el('div', 'kpi-card');
      const label = el('div', 'kpi-label');
      label.appendChild(el('i'));
      label.appendChild(document.createTextNode(c.label));
      card.appendChild(label);
      const value = el('div', 'kpi-value');
      value.appendChild(document.createTextNode(c.value));
      if (c.unit) value.appendChild(el('span', 'unit', c.unit));
      card.appendChild(value);
      card.appendChild(el('div', 'kpi-sub', c.sub));
      els.kpiGrid.appendChild(card);
    });
  }

  // ------------------------------------------------------------------ trend
  function renderTrend(trend) {
    els.trendChart.innerHTML = '';
    const list = trend || [];
    if (!list.length) {
      els.trendChart.appendChild(el('div', 'empty-small', '暂无趋势数据'));
      return;
    }
    let max = 1;
    list.forEach(function (d) { max = Math.max(max, d.conversations, d.leads); });
    list.forEach(function (day) {
      const col = el('div', 'trend-col');
      col.title = day.date + '：会话 ' + day.conversations + ' · 留资 ' + day.leads;
      const bars = el('div', 'trend-bars');
      function makeBar(kind, value, label) {
        const b = el('div', 'bar ' + kind);
        const h = value <= 0 ? 2 : Math.max(7, Math.round(value / max * 100));
        b.style.height = h + '%';
        b.title = day.date + ' ' + label + '：' + value;
        return b;
      }
      bars.appendChild(makeBar('conv', day.conversations, '会话'));
      bars.appendChild(makeBar('lead', day.leads, '留资'));
      col.appendChild(bars);
      col.appendChild(el('div', 'trend-day', day.label));
      els.trendChart.appendChild(col);
    });
  }

  // ------------------------------------------------------------------ lists
  function renderListBlock(container, items, key, suffix, fillClass, emptyText, nameAttr) {
    container.innerHTML = '';
    if (!items || !items.length) {
      container.appendChild(el('div', 'empty-small', emptyText));
      return;
    }
    const max = Math.max.apply(null, items.map(function (it) { return it.count; }).concat([1]));
    items.forEach(function (it) {
      const row = el('div', 'list-row');
      const name = el('div', 'list-name', it[key] || '（未填写）');
      name.title = it[key] || '';
      row.appendChild(name);
      row.appendChild(el('div', 'list-count', it.count + (suffix || '')));
      const track = el('div', 'list-track');
      const fill = el('div', 'list-fill' + (fillClass ? ' ' + fillClass : ''));
      fill.style.width = Math.max(4, Math.round(it.count / max * 100)) + '%';
      track.appendChild(fill);
      row.appendChild(track);
      container.appendChild(row);
    });
  }

  // ------------------------------------------------------------------ leads / recent
  function renderLeads(leads) {
    els.leadsBody.innerHTML = '';
    if (!leads || !leads.length) {
      const tr = el('tr');
      const td = el('td', 'table-empty', '还没有线索。顾客在客户对话页留下联系方式后，会出现在这里。');
      td.colSpan = 8;
      tr.appendChild(td);
      els.leadsBody.appendChild(tr);
      return;
    }
    leads.forEach(function (l) {
      const tr = el('tr');
      function td(text, cls) {
        const cell = el('td', cls || '', text === undefined || text === null ? '—' : text);
        tr.appendChild(cell);
        return cell;
      }
      td(formatTime(l.created_at, 'datetime'));
      const nameCell = td(l.name || '未留');
      if (l.name) nameCell.style.fontWeight = '600';
      const contact = el('td');
      contact.appendChild(el('div', 'lead-contact', (l.contact_type || '') + ' ' + (l.contact || '')));
      tr.appendChild(contact);
      td(l.project || '—');
      td(l.contact_time || '不限');
      const chCell = el('td');
      chCell.appendChild(el('span', 'chip ' + channelClass(l.channel), l.channel || '未知'));
      tr.appendChild(chCell);
      const stCell = el('td');
      stCell.appendChild(el('span', 'chip gold', l.status || '待跟进'));
      tr.appendChild(stCell);
      const convCell = el('td');
      const link = el('a', 'link-btn', '查看对话');
      link.href = '/agent#' + encodeURIComponent(l.conversation_id);
      convCell.appendChild(link);
      tr.appendChild(convCell);
      els.leadsBody.appendChild(tr);
    });
  }

  function renderRecent(convs) {
    els.recentConvs.innerHTML = '';
    const list = (convs || []).slice(0, 8);
    if (!list.length) {
      els.recentConvs.appendChild(el('div', 'empty-small', '还没有会话。可先到「客户对话页」发起一次咨询。'));
      return;
    }
    list.forEach(function (c) {
      const a = el('a', 'recent-item');
      a.href = '/agent#' + encodeURIComponent(c.id);
      const top = el('div', 'recent-top');
      top.appendChild(el('span', 'recent-title', (c.lead_name || '访客') + (c.lead_project ? ' · ' + c.lead_project : '')));
      top.appendChild(el('span', 'recent-time', formatTime(c.updated_at, 'datetime')));
      a.appendChild(top);
      a.appendChild(el('div', 'recent-preview', c.last_message || '（暂无消息）'));
      const meta = el('div', 'recent-meta');
      const st = statusInfo(c.status);
      meta.appendChild(el('span', 'chip ' + st.cls, st.label));
      meta.appendChild(el('span', 'chip ' + channelClass(c.channel), c.channel || '网页演示'));
      meta.appendChild(el('span', 'chip gray', c.message_count + ' 条消息'));
      if (c.csat !== null && c.csat !== undefined) meta.appendChild(el('span', 'chip rose', 'CSAT ' + c.csat + ' 星'));
      if (c.lead_count > 0) meta.appendChild(el('span', 'chip gold', '已留资'));
      a.appendChild(meta);
      els.recentConvs.appendChild(a);
    });
  }

  // ------------------------------------------------------------------ refresh
  async function refreshAll(showError) {
    if (state.busy) return;
    state.busy = true;
    try {
      const results = await Promise.all([
        apiGet('/api/dashboard?range=' + encodeURIComponent(state.range)),
        apiGet('/api/dashboard/leads'),
        apiGet('/api/agent/conversations'),
      ]);
      const stats = results[0];
      renderKpis(stats);
      renderTrend(stats.trend);
      renderListBlock(els.topUnresolved, stats.top_unresolved, 'question', ' 次', '', '暂无未解决问题。', '');
      renderListBlock(els.topProjects, stats.top_projects, 'project', ' 人', 'gold', '暂无项目意向数据。', '');
      renderListBlock(els.handoffReasons, stats.handoff_reasons, 'trigger', ' 次', 'sage', '暂无转人工记录。', '');
      renderLeads(results[1].leads || []);
      renderRecent(results[2].conversations || []);
    } catch (e) {
      if (showError) toast(e.message || '加载看板数据失败', 'error');
    } finally {
      state.busy = false;
    }
  }

  function bindEvents() {
    els.aiToggle.addEventListener('click', toggleAi);
    els.rangeTabs.addEventListener('click', function (e) {
      const btn = e.target.closest('button[data-range]');
      if (!btn) return;
      state.range = btn.dataset.range;
      qsa('button[data-range]', els.rangeTabs).forEach(function (b) { b.classList.toggle('active', b === btn); });
      refreshAll(true);
    });
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) { loadMeta(false); refreshAll(); }
    });
  }

  async function init() {
    bindEvents();
    await loadMeta(true);
    await refreshAll(true);
  }

  setInterval(function () { refreshAll(); }, 8000);
  setInterval(function () { if (!document.hidden) loadMeta(false); }, 20000);

  init();
})();
