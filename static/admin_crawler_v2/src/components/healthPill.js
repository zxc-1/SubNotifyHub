// 任务健康分计算（0-100 + 色阶）
export function taskHealth(t) {
    const sp = t.spark || [];
    if (!t.enabled) return { score: '—', cls: 'idle' };
    const total = sp.reduce((a, b) => a + b, 0);
    if (total === 0) return { score: 0, cls: 'bad' };
    const max = Math.max(...sp);
    const recentAvg  = sp.slice(-3).reduce((a, b) => a + b, 0) / 3;
    const overallAvg = total / sp.length;
    const trend = recentAvg / Math.max(1, overallAvg);
    let score = Math.round(Math.min(100, (overallAvg / Math.max(1, max)) * 60 + trend * 40));
    if (!t.lastOk) score = Math.max(20, score - 30);
    let cls = 'good';
    if (score < 50) cls = 'bad';
    else if (score < 75) cls = 'warn';
    return { score, cls };
}
