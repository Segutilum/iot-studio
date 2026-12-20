(() => {
  const toggle = document.getElementById('simulation-toggle');
  const abnormal = document.getElementById('simulation-abnormal');
  const message = document.getElementById('simulation-status');
  let state = { running: false, mode: 'stopped' };
  let busy = false;
  let polling = false;

  function render() {
    toggle.textContent = state.stopping ? '正在停止…' : state.running ? '停止仿真' : '开启仿真';
    abnormal.textContent = state.running && state.mode === 'abnormal' ? '恢复正常' : '异常数据';
    abnormal.setAttribute('aria-pressed', String(state.running && state.mode === 'abnormal'));
    toggle.disabled = abnormal.disabled = busy || !!state.stopping;
    const mode = state.mode === 'abnormal' ? '异常数据（高温 / 烟雾）' : '正常随机数据';
    message.textContent = state.error || (state.running
      ? `${state.connected ? '正在发送' : '正在连接'}${mode} · ${state.device_id} · 已发布 ${state.sent} 条`
      : `仿真已停止 · 已发布 ${state.sent || 0} 条`);
    message.classList.toggle('simulation-error', !!state.error);
    message.title = '模拟数据通过 EMQX 转发，由 MQTTprj 入库；无新记录时请检查接收程序是否运行。';
  }

  async function poll() {
    if (busy || polling) return;
    polling = true;
    try { state = await Api.request('/api/simulation'); render(); }
    catch (error) { message.textContent = error.message; message.classList.add('simulation-error'); }
    finally { polling = false; }
  }

  async function change(mode) {
    if (busy) return;
    busy = true;
    render();
    try {
      state = await Api.request('/api/simulation', 'POST', { mode });
      if (mode !== 'stop') window.dispatchEvent(new CustomEvent('simulation-device', { detail: state.device_id }));
    } catch (error) {
      state.error = error.message;
    } finally {
      busy = false;
      render();
    }
  }

  toggle.onclick = () => change(state.running ? 'stop' : 'normal');
  abnormal.onclick = () => change(state.running && state.mode === 'abnormal' ? 'normal' : 'abnormal');
  window.pageReady.then(ready => {
    if (ready) { poll(); setInterval(poll, 1000); }
  });
})();
