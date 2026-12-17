const POLL_INTERVAL = 2000;
const HISTORY_LIMIT = 30;
const API_BASE = '';  // 同源访问：页面由 Flask 托管，API 走 /api/*

const DEVICE_COLORS = [
  '#2563eb',
  '#0f9f8f',
  '#d97706',
  '#7c3aed',
  '#db2777',
  '#0284c7',
  '#65a30d',
  '#dc2626',
];

const statusEl = document.getElementById('status');
const lastUpdateEl = document.getElementById('last-update');
const cardsEl = document.getElementById('device-cards');
const deviceFilterEl = document.getElementById('device-filter');
const refreshButtonEl = document.getElementById('refresh-button');
const statDeviceCountEl = document.getElementById('stat-device-count');
const statAvgTempEl = document.getElementById('stat-avg-temp');
const statAvgHumidityEl = document.getElementById('stat-avg-humidity');
const statHistoryCountEl = document.getElementById('stat-history-count');

const chartsAvailable = typeof echarts !== 'undefined';
let tempChart = null;
let humidityChart = null;

let latestData = [];
let historyData = [];
let selectedDevice = '';
let resetZoomOnNextRender = false;
let isRefreshing = false;

if (chartsAvailable) {
  tempChart = echarts.init(document.getElementById('temp-chart'));
  humidityChart = echarts.init(document.getElementById('humidity-chart'));
  tempChart.group = 'iot-trend';
  humidityChart.group = 'iot-trend';
  echarts.connect('iot-trend');
} else {
  showChartUnavailable('temp-chart');
  showChartUnavailable('humidity-chart');
}

window.addEventListener('resize', () => {
  if (tempChart) tempChart.resize();
  if (humidityChart) humidityChart.resize();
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

function toNumber(value) {
  if (value === null || value === undefined || value === '') return NaN;
  const number = Number(value);
  return Number.isFinite(number) ? number : NaN;
}

function formatValue(value, digits = 1) {
  const number = toNumber(value);
  return Number.isFinite(number) ? number.toFixed(digits) : '--';
}

function parseTime(text) {
  if (typeof text !== 'string') return NaN;
  return new Date(text.replace(' ', 'T')).getTime();
}

function showChartUnavailable(containerId) {
  const container = document.getElementById(containerId);
  if (container) {
    container.innerHTML = '<p class="chart-message">ECharts 加载失败，请检查网络后刷新页面</p>';
  }
}

function setStatus(kind, text) {
  statusEl.textContent = text;
  statusEl.className = kind === 'ok' ? 'status ok' : 'status error';
}

function showEmptyCharts(text) {
  const option = {
    title: {
      text,
      left: 'center',
      top: 'middle',
      textStyle: { color: '#8a99ad', fontSize: 14, fontWeight: 'normal' },
    },
  };
  if (tempChart) tempChart.setOption(option, true);
  if (humidityChart) humidityChart.setOption(option, true);
}

function averageByKey(rows, key) {
  const values = rows.map((row) => toNumber(row[key])).filter(Number.isFinite);
  if (!values.length) return '--';
  const sum = values.reduce((total, value) => total + value, 0);
  return formatValue(sum / values.length, 1);
}

function renderStats(latest, history) {
  statDeviceCountEl.textContent = String(latest.length);
  statAvgTempEl.textContent = averageByKey(latest, 'temperature');
  statAvgHumidityEl.textContent = averageByKey(latest, 'humidity');
  statHistoryCountEl.textContent = String(history.length);
}

function renderCards(latest) {
  if (!latest.length) {
    cardsEl.innerHTML = '<p class="empty">暂无数据</p>';
    return;
  }

  cardsEl.innerHTML = latest.map((row) => `
    <div class="device-card" data-device-id="${escapeHtml(row.device_id)}">
      <div class="card-header">
        <span class="device-dot" aria-hidden="true"></span>
        <h2>${escapeHtml(row.device_id)}</h2>
      </div>
      <div class="metrics">
        <div class="metric-group">
          <span class="metric-label">温度</span>
          <div class="metric">${formatValue(row.temperature, 1)}<small>°C</small></div>
        </div>
        <div class="metric-group">
          <span class="metric-label">湿度</span>
          <div class="metric">${formatValue(row.humidity, 1)}<small>%</small></div>
        </div>
      </div>
      <div class="time">最近采集：${escapeHtml(row.created_at || '--')}</div>
    </div>
  `).join('');
}

function collectDevices() {
  const devices = new Set();
  latestData.forEach((row) => {
    if (row.device_id) devices.add(row.device_id);
  });
  historyData.forEach((row) => {
    if (row.device_id) devices.add(row.device_id);
  });
  return [...devices].sort((a, b) => String(a).localeCompare(String(b), 'zh-CN'));
}

function updateDeviceOptions(devices) {
  const previous = selectedDevice;
  deviceFilterEl.innerHTML = '';

  const allOption = document.createElement('option');
  allOption.value = '';
  allOption.textContent = '全部设备';
  deviceFilterEl.appendChild(allOption);

  devices.forEach((deviceId) => {
    const option = document.createElement('option');
    option.value = deviceId;
    option.textContent = deviceId;
    deviceFilterEl.appendChild(option);
  });

  selectedDevice = previous && devices.includes(previous) ? previous : '';
  deviceFilterEl.value = selectedDevice;
}

function groupHistory(history) {
  const groups = {};
  history.forEach((row) => {
    if (!row.device_id) return;
    if (!groups[row.device_id]) groups[row.device_id] = [];
    groups[row.device_id].push(row);
  });
  return groups;
}

function buildOption(groups, valueKey, unit, colorMap) {
  const devices = Object.keys(groups).sort((a, b) => a.localeCompare(b, 'zh-CN'));

  if (!devices.length) {
    return {
      title: {
        text: '暂无历史数据',
        left: 'center',
        top: 'middle',
        textStyle: { color: '#8a99ad', fontSize: 14, fontWeight: 'normal' },
      },
    };
  }

  return {
    animationDuration: 300,
    animationDurationUpdate: 300,
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      valueFormatter: (value) => (
        value === null || value === undefined ? '--' : `${formatValue(value, 1)} ${unit}`
      ),
    },
    legend: {
      type: 'scroll',
      top: 4,
      left: 4,
      right: 4,
      itemWidth: 18,
      itemHeight: 8,
      textStyle: { color: '#53657d', fontSize: 12 },
    },
    grid: { left: 54, right: 24, top: 44, bottom: 68 },
    xAxis: {
      type: 'time',
      boundaryGap: false,
      axisLine: { lineStyle: { color: '#d8e2ef' } },
      axisTick: { show: false },
      axisLabel: { color: '#7b8ba3', fontSize: 11, hideOverlap: true },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      scale: true,
      name: unit,
      nameTextStyle: { color: '#7b8ba3', fontSize: 12, padding: [0, 0, 4, 0] },
      axisLabel: { color: '#7b8ba3', fontSize: 11 },
      splitLine: { lineStyle: { type: 'dashed', color: '#edf2f8' } },
    },
    dataZoom: [
      { type: 'inside', start: 0, end: 100 },
      {
        type: 'slider',
        height: 18,
        bottom: 16,
        borderColor: 'transparent',
        backgroundColor: '#f5f8fc',
        fillerColor: 'rgba(37, 99, 235, 0.12)',
        handleStyle: { color: '#2563eb' },
        textStyle: { color: '#7b8ba3', fontSize: 10 },
      },
    ],
    series: devices.map((deviceId) => {
      const points = groups[deviceId]
        .map((row) => [parseTime(row.created_at), toNumber(row[valueKey])])
        .filter(([time, value]) => Number.isFinite(time) && Number.isFinite(value))
        .sort((a, b) => a[0] - b[0]);
      const color = colorMap.get(deviceId) || '#2563eb';

      return {
        name: deviceId,
        type: 'line',
        smooth: 0.2,
        showSymbol: points.length <= 1,
        symbol: 'circle',
        symbolSize: 6,
        connectNulls: false,
        lineStyle: { width: 2.2, color },
        itemStyle: { color },
        emphasis: { focus: 'series' },
        data: points,
      };
    }),
  };
}

function updateChart(chart, option, preserveZoom) {
  if (!chart) return;

  if (preserveZoom && Array.isArray(option.dataZoom)) {
    const previous = chart.getOption();
    if (previous && Array.isArray(previous.dataZoom) && previous.dataZoom.length) {
      option.dataZoom = option.dataZoom.map((item, index) => {
        const old = previous.dataZoom[index];
        if (old && Number.isFinite(old.start) && Number.isFinite(old.end)) {
          return { ...item, start: old.start, end: old.end };
        }
        return item;
      });
    }
  }

  chart.setOption(option, true);
}

function renderCharts(history, devices) {
  if (!tempChart || !humidityChart) return;

  const colorMap = new Map(
    devices.map((deviceId, index) => [deviceId, DEVICE_COLORS[index % DEVICE_COLORS.length]]),
  );
  const groups = groupHistory(history);
  const preserveZoom = !resetZoomOnNextRender;

  updateChart(tempChart, buildOption(groups, 'temperature', '°C', colorMap), preserveZoom);
  updateChart(humidityChart, buildOption(groups, 'humidity', '%', colorMap), preserveZoom);
  resetZoomOnNextRender = false;
}

function renderDashboard() {
  const devices = collectDevices();
  updateDeviceOptions(devices);

  const latest = selectedDevice
    ? latestData.filter((row) => row.device_id === selectedDevice)
    : latestData;
  const history = selectedDevice
    ? historyData.filter((row) => row.device_id === selectedDevice)
    : historyData;

  renderStats(latest, history);
  renderCards(latest);
  renderCharts(history, devices);
}

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function refresh() {
  if (isRefreshing) return;
  isRefreshing = true;
  refreshButtonEl.disabled = true;

  try {
    const [latest, history] = await Promise.all([
      fetchJson(`${API_BASE}/api/sensor/latest`),
      fetchJson(`${API_BASE}/api/sensor/history?limit=${HISTORY_LIMIT}`),
    ]);

    latestData = Array.isArray(latest) ? latest : [];
    historyData = Array.isArray(history) ? history : [];
    renderDashboard();

    setStatus('ok', '正常');
    lastUpdateEl.textContent = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  } catch (err) {
    setStatus('error', '刷新失败，重试中…');
    if (!latestData.length && !historyData.length) {
      cardsEl.innerHTML = '<p class="empty">暂时无法获取数据，重试中…</p>';
      showEmptyCharts('数据加载失败，正在重试…');
    }
    console.error('刷新失败:', err);
  } finally {
    isRefreshing = false;
    refreshButtonEl.disabled = false;
  }
}

deviceFilterEl.addEventListener('change', () => {
  selectedDevice = deviceFilterEl.value;
  resetZoomOnNextRender = true;
  renderDashboard();
});

refreshButtonEl.addEventListener('click', refresh);

refresh();
setInterval(refresh, POLL_INTERVAL);
