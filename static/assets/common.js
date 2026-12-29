/* 悦颜美肌 AI 客服 v1 —— 公共前端工具（无第三方依赖） */
(function () {
  'use strict';

  const STATUS = {
    bot: { label: 'AI 接待中', cls: 'rose' },
    human: { label: '人工服务中', cls: 'amber' },
    closed: { label: '已结束', cls: 'gray' },
  };

  async function apiRequest(path, options) {
    let res;
    try {
      res = await fetch(path, Object.assign({ headers: { Accept: 'application/json' } }, options || {}));
    } catch (err) {
      throw new Error('无法连接服务，请确认 server.py 正在运行');
    }
    let data = null;
    try { data = await res.json(); } catch (err) { /* ignore */ }
    if (!res.ok) {
      const msg = (data && data.error) || ('请求失败（' + res.status + '）');
      const error = new Error(msg);
      error.status = res.status;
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
  };
})();
