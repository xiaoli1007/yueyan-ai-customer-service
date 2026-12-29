/* 悦颜美肌 AI 客服 v1 —— 公共前端工具（无第三方依赖） */
(function () {
  'use strict';

  const STATUS = {
    bot: { label: 'AI 接待中', cls: 'rose' },
    human: { label: '人工服务中', cls: 'amber' },
    closed: { label: '已结束', cls: 'gray' },
  };

  function getCookie(name) {
    const parts = String(document.cookie || '').split(';');
    for (let i = 0; i < parts.length; i += 1) {
      const item = parts[i].trim();
      if (item.indexOf(name + '=') === 0) return decodeURIComponent(item.slice(name.length + 1));
    }
    return '';
  }

  async function apiRequest(path, options) {
    const opts = Object.assign({}, options || {});
    const method = String(opts.method || 'GET').toUpperCase();
    const headers = Object.assign({ Accept: 'application/json' }, opts.headers || {});
    if (method !== 'GET' && method !== 'HEAD') {
      const csrf = getCookie('yueyan_csrf');
      if (csrf) headers['X-CSRF-Token'] = csrf;
    }
    const controller = new AbortController();
    const timeoutMs = Number(opts.timeoutMs) > 0 ? Number(opts.timeoutMs) : 185000;
    const timer = setTimeout(function () { controller.abort(); }, timeoutMs);
    let res;
    try {
      res = await fetch(path, Object.assign({}, opts, { headers: headers, credentials: 'same-origin', signal: controller.signal }));
    } catch (err) {
      if (err && err.name === 'AbortError') {
        throw new Error('请求超时，请检查网络或稍后重试');
      }
      throw new Error('无法连接服务，请确认 server.py 正在运行');
    } finally {
      clearTimeout(timer);
    }
    let data = null;
    try { data = await res.json(); } catch (err) { /* ignore */ }
    if (!res.ok) {
      const msg = (data && data.error) || ('请求失败（' + res.status + '）');
      const error = new Error(msg);
      error.status = res.status;
      if (res.status === 401 && path.indexOf('/api/auth/') !== 0) {
        const next = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.href = '/login?next=' + next;
      }
      throw error;
    }
    return data;
  }

  function apiGet(path) {
    return apiRequest(path, { method: 'GET' });
  }

  function apiPost(path, body) {
    return apiRequest(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body || {}),
    });
  }

  // 前端即时校验与提示；服务端仍会再次校验。
  function normalizePhone(value) {
    return String(value || '').replace(/[\s-]/g, '');
  }

  function isValidPhone(value) {
    return /^1[3-9]\d{9}$/.test(normalizePhone(value));
  }

  function maskPhone(value) {
    const digits = normalizePhone(value);
    return digits.length === 11 ? digits.slice(0, 3) + '****' + digits.slice(-4) : '***';
  }

  function escapeHtml(value) {
    return String(value === undefined || value === null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }

  function renderRich(text) {
    let s = escapeHtml(text || '');
    s = s.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
    s = s.replace(/^#{1,6}\s*(.+)$/gm, '<strong>$1</strong>');
    s = s.replace(/^\s*[-*]\s+/gm, '• ');
    s = s.replace(/\n/g, '<br>');
    return s;
  }

  function formatTime(ts, mode) {
    const m = String(ts || '').match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
    if (!m) return String(ts || '');
    if (mode === 'time') return m[4] + ':' + m[5];
    if (mode === 'date') return m[2] + '-' + m[3];
    return m[2] + '-' + m[3] + ' ' + m[4] + ':' + m[5];
  }

  function statusInfo(status) {
    return STATUS[status] || { label: status || '未知', cls: 'gray' };
  }

  function channelClass(channel) {
    if (channel === '微信私信') return 'sage';
    if (channel === '抖音私信') return 'blue';
    if (channel === '美团咨询') return 'gold';
    return 'gray';
  }

  function qs(selector, root) {
    return (root || document).querySelector(selector);
  }

  function qsa(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function toast(message, type) {
    let root = document.getElementById('toastRoot');
    if (!root) {
      root = document.createElement('div');
      root.id = 'toastRoot';
      document.body.appendChild(root);
    }
    const item = document.createElement('div');
    item.className = 'toast ' + (type || 'info');
    item.textContent = message;
    root.appendChild(item);
    requestAnimationFrame(function () { item.classList.add('show'); });
    setTimeout(function () {
      item.classList.remove('show');
      setTimeout(function () { item.remove(); }, 280);
    }, 3400);
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (err) { /* fall through */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      const ok = document.execCommand('copy');
      ta.remove();
      return ok;
    } catch (err) {
      return false;
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    const btn = document.querySelector('[data-logout]');
    if (!btn) return;
    fetch('/api/auth/me', { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (me) {
        if (me && me.auth_enabled && me.authenticated) btn.classList.remove('hidden');
      })
      .catch(function () { /* ignore */ });
    btn.addEventListener('click', async function () {
      btn.disabled = true;
      try { await apiPost('/api/auth/logout', {}); } catch (err) { /* 跳登录页即可 */ }
      window.location.href = '/login';
    });
  });

  window.YY = {
    apiGet: apiGet,
    apiPost: apiPost,
    escapeHtml: escapeHtml,
    renderRich: renderRich,
    formatTime: formatTime,
    statusInfo: statusInfo,
    channelClass: channelClass,
    qs: qs,
    qsa: qsa,
    el: el,
    toast: toast,
    copyText: copyText,
    getCookie: getCookie,
    isValidPhone: isValidPhone,
    maskPhone: maskPhone,
  };
})();
