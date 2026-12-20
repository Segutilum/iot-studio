// 所有页面使用同一个 API 客户端，Cookie 和 CSRF 令牌均由后端签发。
window.Api = (() => {
  const base = ''; // 沿用目标项目的 Flask 同源访问
  let csrf = '';
  let initializing;
  let currentUser = null;
  async function session() {
    if (!initializing) initializing = (async () => {
      const r = await fetch(base + '/api/session', { credentials: 'include', signal: AbortSignal.timeout(8000) });
      if (!r.ok) throw Error('无法获取登录状态');
      const d = await r.json(); csrf = d.csrf_token; currentUser = d.user; return d;
    })().catch(e => { initializing = null; throw e; });
    return initializing;
  }
  async function request(path, method = 'GET', data) {
    await session();
    const headers = {};
    if (data !== undefined) headers['Content-Type'] = 'application/json';
    if (method !== 'GET') headers['X-CSRF-Token'] = csrf;
    let r;
    try { r = await fetch(base + path, { method, headers, credentials: 'include', signal: AbortSignal.timeout(10000), body: data === undefined ? undefined : JSON.stringify(data) }); }
    catch { throw Error('无法连接后端，请检查后端是否已启动'); }
    const d = await r.json();
    if (!r.ok) {
      if (r.status === 401 && path !== '/api/login') location.replace('/login.html');
      throw Error(d.error || '请求失败');
    }
    if (d.csrf_token) csrf = d.csrf_token;
    if (path === '/api/logout') { initializing = null; currentUser = null; }
    if (d.user) currentUser = d.user;
    return d;
  }
  async function requireLogin() {
    const d = await session();
    if (!d.user) { location.replace('/login.html'); return false; }
    const name = document.getElementById('current-user');
    if (name) name.textContent = d.user.username;
    return true;
  }
  return { session, request, requireLogin };
})();
window.pageReady = (async () => {
  if (!document.getElementById('logout')) return true;
  try {
    const ready = await Api.requireLogin();
    document.getElementById('logout').onclick = async () => {
      try { await Api.request('/api/logout', 'POST'); location.replace('/login.html'); }
      catch (e) { alert(e.message); }
    };
    return ready;
  } catch (e) {
    const message = document.getElementById('message') || document.getElementById('status');
    if (message) message.textContent = e.message;
    return false;
  }
})();
