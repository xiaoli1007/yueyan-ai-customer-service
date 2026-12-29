/* 员工登录页：会话 Cookie + CSRF，由服务端签发。 */
(function () {
  'use strict';

  const { apiGet, apiPost, qs } = window.YY;
  const form = qs('#loginForm');
  const usernameInput = qs('#loginUsername');
  const passwordInput = qs('#loginPassword');
  const errorEl = qs('#loginError');
  const noteEl = qs('#loginNote');
  const button = qs('#loginBtn');
  const params = new URLSearchParams(window.location.search);
  let authEnabled = true;

  function safeNext() {
    const next = params.get('next') || '';
    if (next && next.charAt(0) === '/' && next.indexOf('//') !== 0 && next.indexOf('/login') !== 0) return next;
    return '';
  }

  function targetFor(role) {
    const next = safeNext();
    if (role === 'agent') {
      if (next && (next.indexOf('/agent') === 0 || next.indexOf('/douyin-sim') === 0)) return next;
      return '/agent';
    }
    return next || '/dashboard';
  }

  async function init() {
    try {
      const me = await apiGet('/api/auth/me');
      authEnabled = !!me.auth_enabled;
      if (!authEnabled) {
        noteEl.textContent = '当前未启用鉴权（AUTH_ENABLED=0，仅建议本机演示）。点击下方按钮可直接进入管理端。';
        button.textContent = '进入管理端';
        return;
      }
      if (me.authenticated) {
        window.location.href = targetFor(me.role);
      }
    } catch (err) {
      errorEl.textContent = '无法连接服务，请确认 server.py 正在运行。';
    }
  }

  form.addEventListener('submit', async function (event) {
    event.preventDefault();
    errorEl.textContent = '';
    if (!authEnabled) {
      window.location.href = targetFor('admin');
      return;
    }
    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    if (!username || !password) {
      errorEl.textContent = '请输入账号和密码。';
      return;
    }
    button.disabled = true;
    try {
      const res = await apiPost('/api/auth/login', { username: username, password: password });
      window.location.href = targetFor(res.role);
    } catch (err) {
      errorEl.textContent = err.message || '登录失败，请稍后重试。';
      button.disabled = false;
      passwordInput.select();
    }
  });

  init();
})();
