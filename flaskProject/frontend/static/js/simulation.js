(() => {
  const toggle = document.getElementById('simulation-toggle');
  const faultButtons = [...document.querySelectorAll('.simulation-fault')];
  const reset = document.getElementById('simulation-reset');
  const names = { temperature: '温度', humidity: '湿度', co2: 'CO₂', smoke: '烟雾' };
  const message = document.getElementById('simulation-status');
  let state = { running: false, mode: 'stopped', anomalies: [] };
  let busy = false;
  let polling = false;
  let revision = 0;

  function render() {
    toggle.textContent = state.stopping ? '正在停止…' : state.running ? '停止仿真' : '开启仿真';
    const active = state.anomalies || [];
    for (const button of faultButtons) {
      const selected = state.running && active.includes(button.dataset.sensor);
      button.setAttribute('aria-pressed', String(selected));
      button.textContent = names[button.dataset.sensor] + (selected ? '恢复' : '异常');
      button.disabled = busy || !!state.stopping;
    }
    toggle.disabled = reset.disabled = busy || !!state.stopping;
    const mode = active.length ? `独立异常：${active.map(x => names[x]).join(' / ')}`
      : state.latest?.alarm ? '撤除异常，逐步恢复中' : '正常随机数据';
    message.textContent = state.error || (state.running
      ? `${state.connected ? '正在发送' : '正在连接'}${mode} · ${state.device_id} · 已发布 ${state.sent} 条${state.latest?.alarm ? ' · 当前读数已报警' : ''}`
      : `仿真已停止 · 已发布 ${state.sent || 0} 条`);
    message.classList.toggle('simulation-error', !!state.error);
    message.title = '模拟数据通过 EMQX 转发，由 MQTTprj 入库；无新记录时请检查接收程序是否运行。';
  }

  async function poll() {
    if (busy || polling) return;
    polling = true;
    const version = revision;
    try { const result = await Api.request('/api/simulation'); if (!busy && version === revision) { state = result; render(); } }
    catch (error) { message.textContent = error.message; message.classList.add('simulation-error'); }
    finally { polling = false; }
  }

  async function change(mode, anomalies) {
    if (busy) return;
    revision += 1;
    busy = true;
    render();
    try {
      state = await Api.request('/api/simulation', 'POST', anomalies === undefined ? { mode } : { mode, anomalies });
      if (mode !== 'stop') window.dispatchEvent(new CustomEvent('simulation-device', { detail: state.device_id }));
    } catch (error) {
      state.error = error.message;
    } finally {
      busy = false;
      render();
    }
  }

  toggle.onclick = () => change(state.running ? 'stop' : 'normal');
  for (const button of faultButtons) button.onclick = () => {
    const sensor = button.dataset.sensor, active = state.anomalies || [];
    change('custom', active.includes(sensor) ? active.filter(x => x !== sensor) : [...active, sensor]);
  };
  reset.onclick = () => change('normal');
  window.pageReady.then(ready => {
    if (ready) { poll(); setInterval(poll, 1000); }
  });
})();
