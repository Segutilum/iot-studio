const POLL_INTERVAL = 2000;
const HISTORY_LIMIT = 30;

const statusEl = document.getElementById('status');
const lastUpdateEl = document.getElementById('last-update');
const cardsEl = document.getElementById('device-cards');

const tempChart = echarts.init(document.getElementById('temp-chart'));
const humidityChart = echarts.init(document.getElementById('humidity-chart'));

const API_BASE = '';  // 同源访问：页面由 Flask 托管，API 走 /api/*


window.addEventListener('resize', () => {
  tempChart.resize();
  humidityChart.resize();
});

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[ch]));
}

function parseTime(text) {
  return new Date(text.replace(' ', 'T')).getTime();
}

function renderCards(latest) {
  if (!latest.length) {
    cardsEl.innerHTML = '<p class="empty">暂无数据</p>';
    return;
  }
  cardsEl.innerHTML = latest.map((row) => `
    <div class="device-card" data-device-id="${escapeHtml(row.device_id)}">
      <h2>${escapeHtml(row.device_id)}</h2>
      <div class="metric">${row.temperature ?? '--'} <small>°C</small></div>
      <div class="metric">${row.humidity ?? '--'} <small>%</small></div>
      <div class="time">${escapeHtml(row.created_at)}</div>
    </div>
  `).join('');
}

function groupHistory(history) {
  const groups = {};
  history.forEach((row) => {
    if (!groups[row.device_id]) groups[row.device_id] = [];
    groups[row.device_id].push(row);
  });
  return groups;
}

function buildOption(groups, valueKey, unit, title) {
  const devices = Object.keys(groups).sort();
  return {
    title: { text: title, left: 'center', textStyle: { fontSize: 16 } },
    tooltip: { trigger: 'axis' },
    legend: { top: 30 },
    grid: { left: 50, right: 24, top: 70, bottom: 32 },
    xAxis: { type: 'time' },
    yAxis: { type: 'value', name: unit },
    series: devices.map((deviceId) => ({
      name: deviceId,
      type: 'line',
      showSymbol: false,
      data: groups[deviceId].map((row) => [
        parseTime(row.created_at),
        row[valueKey],
      ]),
    })),
  };
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function refresh() {
  try {
    const [latest, history] = await Promise.all([
      fetchJson(`${API_BASE}/api/sensor/latest`),
      fetchJson(`${API_BASE}/api/sensor/history?limit=${HISTORY_LIMIT}`),
    ]);

    renderCards(latest);

    const groups = groupHistory(history);
    tempChart.setOption(buildOption(groups, 'temperature', '°C', '温度趋势'), true);
    humidityChart.setOption(buildOption(groups, 'humidity', '%', '湿度趋势'), true);

    statusEl.textContent = '正常';
    statusEl.className = 'ok';
    lastUpdateEl.textContent = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  } catch (err) {
    statusEl.textContent = '刷新失败，重试中…';
    statusEl.className = 'error';
    console.error('刷新失败:', err);
  } finally {
    setTimeout(refresh, POLL_INTERVAL);
  }
}

refresh();
