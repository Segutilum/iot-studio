const POLL_INTERVAL = 2000;
const HISTORY_LIMIT = 30;
const API_BASE = '';  // 同源访问：页面由 Flask 托管，API 走 /api/*
const CO2_AXIS_MIN = 0;
const CO2_AXIS_MAX = 1000;
const MAX_GAP_MS = 5 * 60 * 1000;

const statusEl = document.getElementById('status');
const lastUpdateEl = document.getElementById('last-update');
const cardsEl = document.getElementById('device-cards');
const deviceFilterEl = document.getElementById('device-filter');
const refreshButtonEl = document.getElementById('refresh-button');
const resetZoomEl = document.getElementById('reset-zoom');
const chartDeviceLabelEl = document.getElementById('chart-device-label');
const statDeviceCountEl = document.getElementById('stat-device-count');
const statAvgTempEl = document.getElementById('stat-avg-temp');
const statAvgHumidityEl = document.getElementById('stat-avg-humidity');
const statHistoryCountEl = document.getElementById('stat-history-count');

const chartsAvailable = typeof echarts !== 'undefined';
let historyChart = null;

let latestData = [];
let historyData = [];
let selectedDevice = '';
let resetZoomOnNextRender = false;
let isRefreshing = false;

if (chartsAvailable) {
  historyChart = echarts.init(document.getElementById('history-chart'));
} else {
  showChartUnavailable('history-chart');
}

window.addEventListener('resize', () => {
  if (historyChart) historyChart.resize();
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

function showEmptyChart(text) {
  if (!historyChart) return;
  historyChart.setOption({
    title: {
      text,
      left: 'center',
      top: 'middle',
      textStyle: { color: '#8a99ad', fontSize: 14, fontWeight: 'normal' },
    },
  }, true);
}

function setStatus(kind, text) {
  statusEl.textContent = text;
  statusEl.className = kind === 'ok' ? 'status ok' : 'status error';
}

function averageByKey(rows, key) {
  const values = rows.map((row) => toNumber(row[key])).filter(Number.isFinite);
  if (!values.length) return '--';
  const sum = values.reduce((total, value) => total + value, 0);
  return formatValue(sum / values.length, 1);
}

function binaryStatus(value, dangerText) {
  if (value === null || value === undefined || value === '') return '--';
  const number = Number(value);
  if (number === 0) return '正常';
  if (number === 1) return dangerText;
  return '--';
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

  cardsEl.innerHTML = latest.map((row) => {
    const smokeDanger = Number(row.smoke) === 1;
    const alarmDanger = Number(row.alarm) === 1;
    const active = String(row.device_id) === selectedDevice;
    const classes = ['device-card'];
    if (active) classes.push('active');
    if (smokeDanger || alarmDanger) classes.push('alert');

    const smokeClass = smokeDanger ? 'danger' : (Number(row.smoke) === 0 ? 'normal' : '');
    const alarmClass = alarmDanger ? 'danger' : (Number(row.alarm) === 0 ? 'normal' : '');

    return `
      <div class="${classes.join(' ')}" data-device-id="${escapeHtml(row.device_id)}">
        <div class="card-header">
          <span class="device-dot" aria-hidden="true"></span>
          <h2>${escapeHtml(row.device_id)}</h2>
          ${active ? '<span class="card-badge">当前图表</span>' : ''}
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
        <div class="secondary-metrics">
          <div class="secondary-item">
            <span class="secondary-label">CO₂</span>
            <strong class="secondary-value">${formatValue(row.co2, 0)}<small>ppm</small></strong>
          </div>
          <div class="secondary-item">
            <span class="secondary-label">烟感</span>
            <strong class="status-value ${smokeClass}">${binaryStatus(row.smoke, '烟雾')}</strong>
          </div>
          <div class="secondary-item">
            <span class="secondary-label">报警</span>
            <strong class="status-value ${alarmClass}">${binaryStatus(row.alarm, '告警')}</strong>
          </div>
        </div>
        <div class="time">最近采集：${escapeHtml(row.created_at || '--')}</div>
      </div>
    `;
  }).join('');
}

function collectDevices() {
  const devices = new Set();
  latestData.forEach((row) => {
    if (row.device_id !== null && row.device_id !== undefined) devices.add(String(row.device_id));
  });
  historyData.forEach((row) => {
    if (row.device_id !== null && row.device_id !== undefined) devices.add(String(row.device_id));
  });
  return [...devices].sort((a, b) => a.localeCompare(b, 'zh-CN'));
}

function updateDeviceOptions(devices) {
  const previous = selectedDevice;
  deviceFilterEl.innerHTML = '';

  if (!devices.length) {
    const option = document.createElement('option');
    option.value = '';
    option.textContent = '暂无设备';
    deviceFilterEl.appendChild(option);
    deviceFilterEl.disabled = true;
    selectedDevice = '';
    return;
  }

  devices.forEach((deviceId) => {
    const option = document.createElement('option');
    option.value = deviceId;
    option.textContent = deviceId;
    deviceFilterEl.appendChild(option);
  });

  deviceFilterEl.disabled = false;
  selectedDevice = previous && devices.includes(previous) ? previous : devices[0];
  deviceFilterEl.value = selectedDevice;
}

function seriesData(rows, key) {
  const points = [];
  let previousTime = null;
  rows.forEach((row) => {
    const time = parseTime(row.created_at);
    if (!Number.isFinite(time)) return;

    // 数据中断超过 5 分钟时插入空值，让折线断开，避免跨过长时间空档连成一条长线。
    if (previousTime !== null && time - previousTime > MAX_GAP_MS) {
      points.push([previousTime, null]);
    }

    const value = toNumber(row[key]);
    points.push([time, Number.isFinite(value) ? value : null]);
    previousTime = time;
  });
  return points;
}

function buildHistoryOption(rows) {
  if (!rows.length) {
    return {
      title: {
        text: '暂无历史数据',
        left: 'center',
        top: 'middle',
        textStyle: { color: '#8a99ad', fontSize: 14, fontWeight: 'normal' },
      },
    };
  }

  const narrow = window.innerWidth <= 720;
  const alarmPoints = [];
  rows.forEach((row) => {
    if (Number(row.alarm) === 1) {
      const time = parseTime(row.created_at);
      const temperature = toNumber(row.temperature);
      if (Number.isFinite(time) && Number.isFinite(temperature)) {
        alarmPoints.push([time, temperature]);
      }
    }
  });

  const smokeData = seriesData(rows, 'smoke');
  const temperatureData = seriesData(rows, 'temperature');
  const humidityData = seriesData(rows, 'humidity');
  const co2Data = seriesData(rows, 'co2');

  return {
    animation: false,
    color: ['#f97316', '#2563eb', '#7c3aed', '#a16207', '#dc2626'],
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      confine: true,
    },
    legend: {
      type: 'scroll',
      top: 4,
      left: 4,
      right: 4,
      itemWidth: 18,
      itemHeight: 10,
      textStyle: { color: '#53657d', fontSize: 12 },
    },
    grid: {
      left: 64,
      right: narrow ? 96 : 140,
      top: 58,
      bottom: 84,
    },
    xAxis: {
      type: 'time',
      name: '时间',
      boundaryGap: false,
      axisLine: { lineStyle: { color: '#d8e2ef' } },
      axisLabel: { color: '#7b8ba3', fontSize: 11, hideOverlap: true },
      splitLine: { show: false },
    },
    yAxis: [
      {
        type: 'value',
        name: '温度 / 湿度',
        position: 'left',
        scale: true,
        nameTextStyle: { color: '#7b8ba3', fontSize: 12 },
        axisLabel: { color: '#7b8ba3', fontSize: 11 },
        splitLine: { lineStyle: { color: '#edf2f8', type: 'dashed' } },
      },
      {
        type: 'value',
        name: 'CO₂ (ppm)',
        position: 'right',
        min: CO2_AXIS_MIN,
        max: CO2_AXIS_MAX,
        interval: 200,
        nameTextStyle: { color: '#7b8ba3', fontSize: 12 },
        axisLabel: { color: '#7b8ba3', fontSize: 11 },
        splitLine: { show: false },
      },
      {
        type: 'value',
        name: '烟感',
        position: 'right',
        offset: narrow ? 46 : 64,
        min: 0,
        max: 1,
        interval: 1,
        nameTextStyle: { color: '#7b8ba3', fontSize: 12 },
        axisLabel: { color: '#7b8ba3', fontSize: 11 },
        splitLine: { show: false },
      },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: 0, start: 0, end: 100 },
      {
        type: 'slider',
        xAxisIndex: 0,
        start: 0,
        end: 100,
        height: 18,
        bottom: 26,
        borderColor: '#cbd5e1',
        fillerColor: 'rgba(37, 99, 235, 0.12)',
        handleStyle: { color: '#2563eb' },
        textStyle: { color: '#7b8ba3', fontSize: 10 },
      },
    ],
    // 始终显示数据点：缩放后窗口内可能只剩一个点，若隐藏 symbol，整条线会看起来消失
    series: [
      {
        name: '温度 (°C)',
        type: 'line',
        yAxisIndex: 0,
        data: temperatureData,
        smooth: 0.2,
        showSymbol: true,
        symbol: 'circle',
        symbolSize: 6,
        lineStyle: { width: 2 },
      },
      {
        name: '湿度 (%)',
        type: 'line',
        yAxisIndex: 0,
        data: humidityData,
        smooth: 0.2,
        showSymbol: true,
        symbol: 'circle',
        symbolSize: 6,
        lineStyle: { width: 2 },
      },
      {
        name: 'CO₂ (ppm)',
        type: 'line',
        yAxisIndex: 1,
        data: co2Data,
        smooth: 0.2,
        showSymbol: true,
        symbol: 'circle',
        symbolSize: 6,
        lineStyle: { width: 2 },
      },
      {
        name: '烟感',
        type: 'line',
        yAxisIndex: 2,
        step: 'end',
        data: smokeData,
        showSymbol: true,
        symbol: 'circle',
        symbolSize: 7,
        lineStyle: { width: 2 },
      },
      {
        name: '报警事件',
        type: 'scatter',
        yAxisIndex: 0,
        data: alarmPoints,
        symbol: 'triangle',
        symbolSize: 13,
        z: 10,
        itemStyle: { color: '#dc2626' },
        label: {
          show: alarmPoints.length > 0 && alarmPoints.length <= 8,
          position: 'top',
          formatter: '报警',
          color: '#dc2626',
          fontSize: 10,
        },
        labelLayout: { hideOverlap: true },
      },
    ],
  };
}

function updateChart(chart, option, preserveZoom) {
  if (!chart) return;

  if (preserveZoom && Array.isArray(option.dataZoom)) {
    const previous = chart.getOption();
    if (previous && Array.isArray(previous.dataZoom) && previous.dataZoom.length) {
      option.dataZoom = option.dataZoom.map((item, index) => {
        const old = previous.dataZoom[index];
        if (!old) return item;

        // 已缩放时保留绝对时间范围，避免新数据改变数据范围后缩放窗口跟着漂移。
        const isZoomed = Number.isFinite(old.start) && Number.isFinite(old.end)
          && (old.start > 0.01 || old.end < 99.99);
        if (isZoomed && Number.isFinite(old.startValue) && Number.isFinite(old.endValue)) {
          const { start, end, ...rest } = item;
          return { ...rest, startValue: old.startValue, endValue: old.endValue };
        }

        if (Number.isFinite(old.start) && Number.isFinite(old.end)) {
          return { ...item, start: old.start, end: old.end };
        }
        return item;
      });
    }
  }

  chart.setOption(option, true);
}

function renderDashboard() {
  const devices = collectDevices();
  updateDeviceOptions(devices);

  renderStats(latestData, historyData);
  renderCards(latestData);

  const chartRows = selectedDevice
    ? historyData.filter((row) => String(row.device_id) === selectedDevice)
    : [];
  chartDeviceLabelEl.textContent = `当前设备：${selectedDevice || '--'} · 最近 ${HISTORY_LIMIT} 条`;

  if (historyChart) {
    updateChart(historyChart, buildHistoryOption(chartRows), !resetZoomOnNextRender);
    resetZoomOnNextRender = false;
  }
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
      showEmptyChart('数据加载失败，正在重试…');
    }
    console.error('刷新失败:', err);
  } finally {
    isRefreshing = false;
    refreshButtonEl.disabled = false;
  }
}

function resetZoom() {
  if (!historyChart) return;
  historyChart.setOption({
    dataZoom: [
      { start: 0, end: 100 },
      { start: 0, end: 100 },
    ],
  });
}

deviceFilterEl.addEventListener('change', () => {
  selectedDevice = deviceFilterEl.value;
  resetZoomOnNextRender = true;
  renderDashboard();
});

cardsEl.addEventListener('click', (event) => {
  const card = event.target.closest ? event.target.closest('.device-card') : null;
  if (!card) return;
  const deviceId = card.dataset.deviceId;
  if (!deviceId || deviceId === selectedDevice) return;
  selectedDevice = deviceId;
  resetZoomOnNextRender = true;
  renderDashboard();
});

refreshButtonEl.addEventListener('click', refresh);
resetZoomEl.addEventListener('click', resetZoom);

refresh();
setInterval(refresh, POLL_INTERVAL);
