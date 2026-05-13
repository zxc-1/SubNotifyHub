import { fetchChart } from '../api/stats.js';
import { state } from '../store/state.js';

let trendChart = null;
let bound = false;

function buildGradient(ctx) {
    const styles = getComputedStyle(document.documentElement);
    const gradient = ctx.createLinearGradient(0, 0, 0, 220);
    gradient.addColorStop(0, styles.getPropertyValue('--accent').trim() || '#e85d04');
    gradient.addColorStop(1, styles.getPropertyValue('--accent2').trim() || '#ffba08');
    return gradient;
}

function applyThemeOptions() {
    if (!trendChart) return;
    const styles = getComputedStyle(document.documentElement);
    const tickColor = styles.getPropertyValue('--text-muted').trim() || styles.getPropertyValue('--muted').trim() || '#9ca3af';
    const gridColor = document.documentElement.dataset.theme === 'light'
        ? 'rgba(15, 23, 42, 0.08)'
        : 'rgba(255, 255, 255, 0.08)';
    trendChart.data.datasets[0].backgroundColor = buildGradient(trendChart.ctx);
    trendChart.options.scales.x.ticks.color = tickColor;
    trendChart.options.scales.y.ticks.color = tickColor;
    trendChart.options.scales.y.grid.color = gridColor;
    trendChart.update();
}

function ensureChart() {
    const canvas = document.getElementById('trendChart');
    if (!canvas || !window.Chart || trendChart) return trendChart;
    const ctx = canvas.getContext('2d');
    trendChart = new window.Chart(ctx, {
        type: 'bar',
        data: {
            labels: [],
            datasets: [{
                data: [],
                backgroundColor: buildGradient(ctx),
                borderRadius: 10,
                borderSkipped: false,
                barThickness: 26,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
                x: { grid: { display: false }, ticks: { color: '#9ca3af', font: { size: 11, family: 'Outfit, sans-serif' } } },
                y: { beginAtZero: true, grid: { color: 'rgba(255,255,255,.08)' }, ticks: { color: '#9ca3af', font: { size: 11, family: 'Outfit, sans-serif' } } },
            },
            animation: { duration: 900, easing: 'easeOutQuart' },
        },
    });
    document.addEventListener('themechange', applyThemeOptions);
    document.addEventListener('accentchange', applyThemeOptions);
    return trendChart;
}

function bindRangeTabs() {
    if (bound) return;
    bound = true;
    document.querySelectorAll('.chart-tab').forEach((tab) => {
        tab.addEventListener('click', () => update(tab.dataset.range || 'week'));
    });
}

export async function init() {
    ensureChart();
    bindRangeTabs();
    await update(state.chart.range || 'week');
}

export async function update(range = state.chart.range || 'week', opts = {}) {
    state.chart.range = range || 'week';
    const chart = ensureChart();
    if (!chart) return null;
    document.querySelectorAll('.chart-tab').forEach((tab) => {
        tab.classList.toggle('active', tab.dataset.range === state.chart.range);
    });
    const result = await fetchChart(state.chart.range, opts);
    const payload = result?.data || {};
    state.chart.data = payload;
    chart.data.labels = payload.labels || [];
    chart.data.datasets[0].data = payload.values || [];
    applyThemeOptions();
    return result;
}

export function destroy() {
    if (trendChart) trendChart.destroy();
    trendChart = null;
}
