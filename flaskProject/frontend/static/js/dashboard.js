const POLL_INTERVAL = 2000;
const HISTORY_LIMIT = 30;
const API_BASE = '';  // 同源访问：页面由 Flask 托管，API 走 /api/*
const CO2_AXIS_MIN = 0;
const CO2_AXIS_MAX = 1000;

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
let simulationDevice = '';

window.addEventListener('simulation-device', (event) => {
  simulationDevice = event.detail;
  resetZoomOnNextRender = true;
});

if (chartsAvailable) {
  historyChart = echarts.init(document.getElementById('history-chart'));
} else {
  showChartUnavailable('history-chart');
}

window.addEventListener('resize', () => {
  if (historyChart) {
    historyChart.resize();
    renderDashboard();
  }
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

function setStatus(kind, text, detail = text) {
  statusEl.textContent = text;
  statusEl.className = { ok: 'status ok', alarm: 'status alarm', error: 'status error' }[kind] || 'status';
  statusEl.title = detail;
}

function updateMonitoringStatus(rows) {
  const alerts = rows.filter(row => toNumber(row.alarm) === 1 || toNumber(row.smoke) === 1);
  if (alerts.length) {
    setStatus('alarm', `环境告警（${alerts.length}台）`,
      `接口连接正常；报警设备：${alerts.map(row => row.device_id).join('、')}`);
  } else if (!rows.length) {
    setStatus('empty', '暂无数据', '接口连接正常，尚未收到设备数据');
  } else if (rows.some(row => toNumber(row.alarm) !== 0 || toNumber(row.smoke) !== 0)) {
    setStatus('empty', '状态未知', '接口连接正常，部分设备缺少有效报警或烟感状态');
  } else {
    setStatus('ok', '监测正常', '接口连接正常，所有设备的最新数据均未报警');
  }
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
          <div class="secondary-item ${smokeDanger ? 'smoke-warning' : ''}">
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
  selectedDevice = simulationDevice && devices.includes(simulationDevice)
    ? simulationDevice : previous && devices.includes(previous) ? previous : devices[0];
  deviceFilterEl.value = selectedDevice;
}

function seriesData(rows, key) {
  return rows.map((row) => {
    const value = toNumber(row[key]);
    return Number.isFinite(value) ? value : null;
  });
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
  rows.forEach((row, index) => {
    if (Number(row.alarm) === 1) {
      const temperature = toNumber(row.temperature);
      if (Number.isFinite(temperature)) {
        alarmPoints.push([index, temperature]);
      }
    }
  });

  const smokeData = seriesData(rows, 'smoke');
  // 只在烟感触发的时间段着色；保持原始 0/1 数据用于提示和缩放。
  const smokeAreas = [];
  for (let start = 0; start < smokeData.length; start += 1) {
    if (smokeData[start] !== 1) continue;
    let end = start;
    while (end + 1 < smokeData.length && smokeData[end + 1] === 1) end += 1;
    smokeAreas.push([
      // 单点分类轴没有时间跨度，使用绘图区宽度保留烟雾背景提示。
      smokeData.length === 1 ? { x: 64 } : { xAxis: start === 0 ? 'min' : start - 0.5 },
      smokeData.length === 1 ? { x: historyChart.getWidth() - (narrow ? 96 : 140) }
        : { xAxis: end === smokeData.length - 1 ? 'max' : end + 0.5 },
    ]);
    start = end;
  }
  const temperatureData = seriesData(rows, 'temperature');
  const humidityData = seriesData(rows, 'humidity');
  const co2Data = seriesData(rows, 'co2');
  const co2AxisMax = Math.max(CO2_AXIS_MAX, Math.ceil(Math.max(0, ...co2Data.filter(Number.isFinite)) / 500) * 500);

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
      type: 'category',
      name: '时间',
      boundaryGap: false,
      data: rows.map((row) => row.created_at || ''),
      axisLine: { lineStyle: { color: '#d8e2ef' } },
      axisLabel: {
        color: '#7b8ba3',
        fontSize: 11,
        hideOverlap: true,
        formatter: (value) => {
          const text = String(value ?? '');
          return text.length >= 19 ? text.slice(11, 19) : text;
        },
      },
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
        max: co2AxisMax,
        interval: co2AxisMax / 5,
        nameTextStyle: { color: '#7b8ba3', fontSize: 12 },
        axisLabel: { color: '#7b8ba3', fontSize: 11 },
        splitLine: { show: false },
      },
      {
        type: 'value',
        name: '烟感',
        show: false,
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
        showSymbol: false,
        lineStyle: { opacity: 0 },
        itemStyle: { color: '#dc2626' },
        emphasis: { disabled: true },
        tooltip: {
          valueFormatter: (value) => binaryStatus(value, '烟雾'),
        },
        markArea: {
          silent: true,
          itemStyle: { color: 'rgba(220, 38, 38, 0.09)' },
          label: { show: false },
          data: smokeAreas,
        },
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

        // 已缩放时保留当前可见窗口，避免刷新后缩放位置变化。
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
  if (response.status === 401) {
    location.replace('/login.html');
    throw new Error('请先登录');
  }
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

    updateMonitoringStatus(latestData);
    lastUpdateEl.textContent = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  } catch (err) {
    setStatus('error', '连接异常，重试中…', '查询接口失败，页面可能暂时保留上一次的数据');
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
  simulationDevice = '';
  selectedDevice = deviceFilterEl.value;
  resetZoomOnNextRender = true;
  renderDashboard();
});

cardsEl.addEventListener('click', (event) => {
  const card = event.target.closest ? event.target.closest('.device-card') : null;
  if (!card) return;
  const deviceId = card.dataset.deviceId;
  if (!deviceId || deviceId === selectedDevice) return;
  simulationDevice = '';
  selectedDevice = deviceId;
  resetZoomOnNextRender = true;
  renderDashboard();
});

refreshButtonEl.addEventListener('click', refresh);
resetZoomEl.addEventListener('click', resetZoom);

window.pageReady.then((ready) => {
  if (ready) {
    refresh();
    setInterval(refresh, POLL_INTERVAL);
  }
});
