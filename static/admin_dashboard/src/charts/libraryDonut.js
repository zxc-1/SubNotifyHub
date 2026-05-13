let chart = null;

function legendData() {
    const values = Array.from(document.querySelectorAll('.pie-legend .legend-item b')).map((el) => Number(el.textContent || 0));
    return values.length >= 3 ? values.slice(0, 3) : [0, 0, 0];
}

export async function init() {
    const canvas = document.getElementById('libraryChart');
    if (!canvas || !window.Chart || chart) return chart;
    const ctx = canvas.getContext('2d');
    const values = legendData();
    chart = new window.Chart(ctx, {
        type: 'doughnut',
        data: {
            labels: ['电影', '剧集', '其他'],
            datasets: [{
                data: values.some(Boolean) ? values : [1, 1, 1],
                backgroundColor: values.some(Boolean) ? ['#e85d04', '#3b82f6', '#22c55e'] : ['#4b5563', '#6b7280', '#9ca3af'],
                borderWidth: 0,
                hoverOffset: 4,
            }],
        },
        options: {
            responsive: false,
            cutout: '62%',
            plugins: { legend: { display: false } },
        },
    });
    return chart;
}

export function update(values) {
    if (!chart || !Array.isArray(values)) return;
    chart.data.datasets[0].data = values;
    chart.update();
}

export function destroy() {
    if (chart) chart.destroy();
    chart = null;
}
