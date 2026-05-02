// Mock 任务数据 — 上线后可整文件删除

let TASKS = [
    {
        id: 't1',
        name: '国产新片每日抓取',
        enabled: true,
        sources: ['色花堂'],
        sections: ['国产原创', '亚洲无码'],
        keywords: ['新片', '国产'],
        freq: 'daily',
        lastRun: Date.now() - 2 * 3600 * 1000,
        lastCount: 12,
        lastOk: true,
        spark: [3, 8, 5, 12, 6, 10, 12],
    },
    {
        id: 't2',
        name: '我的偶像合集',
        enabled: true,
        sources: ['色花堂', 'JavBus'],
        sections: ['亚洲无码'],
        keywords: ['苍井', '仓井', '吉沢'],
        freq: 'hourly',
        lastRun: Date.now() - 24 * 60 * 1000,
        lastCount: 3,
        lastOk: true,
        spark: [1, 0, 2, 1, 4, 2, 3],
    },
    {
        id: 't3',
        name: '动漫新番',
        enabled: false,
        sources: ['91Porn'],
        sections: ['动漫'],
        keywords: [],
        freq: 'weekly',
        lastRun: Date.now() - 5 * 24 * 3600 * 1000,
        lastCount: 0,
        lastOk: false,
        spark: [0, 0, 0, 0, 0, 0, 0],
    },
    {
        id: 't4',
        name: 'JavBus 高清欧美',
        enabled: true,
        sources: ['JavBus'],
        sections: ['欧美'],
        keywords: ['1080p', '4K'],
        freq: 'daily',
        lastRun: Date.now() - 18 * 60 * 1000,
        lastCount: 0,
        lastOk: false,
        spark: [4, 2, 0, 0, 0, 0, 0],
    },
    {
        id: 't5',
        name: 't66y 国产新区',
        enabled: true,
        sources: ['色花堂'],
        sections: ['国产原创'],
        keywords: [],
        freq: 'hourly',
        lastRun: Date.now() - 7 * 60 * 1000,
        lastCount: 8,
        lastOk: true,
        spark: [2, 3, 5, 4, 6, 8, 8],
    },
    {
        id: 't6',
        name: '亚洲有码精选',
        enabled: true,
        sources: ['色花堂', '91Porn'],
        sections: ['亚洲无码'],
        keywords: ['有码', '精选'],
        freq: 'daily',
        lastRun: Date.now() - 4 * 3600 * 1000,
        lastCount: 18,
        lastOk: true,
        spark: [10, 12, 8, 14, 16, 18, 18],
    },
    {
        id: 't7',
        name: '强档主打',
        enabled: false,
        sources: ['色花堂'],
        sections: ['国产原创'],
        keywords: [],
        freq: 'manual',
        lastRun: Date.now() - 12 * 24 * 3600 * 1000,
        lastCount: 0,
        lastOk: true,
        spark: [0, 0, 0, 0, 0, 0, 0],
    },
    {
        id: 't8',
        name: '欧美 4K 系列',
        enabled: true,
        sources: ['JavBus'],
        sections: ['欧美'],
        keywords: ['4K', 'UHD'],
        freq: 'daily',
        lastRun: Date.now() - 1 * 3600 * 1000,
        lastCount: 5,
        lastOk: true,
        spark: [3, 4, 2, 5, 4, 6, 5],
    },
    {
        id: 't9',
        name: '高清中文字幕日采',
        enabled: true,
        sources: ['色花堂'],
        sections: ['亚洲无码'],
        keywords: ['中字', '字幕'],
        freq: 'daily',
        lastRun: Date.now() - 5 * 3600 * 1000,
        lastCount: 22,
        lastOk: true,
        spark: [15, 18, 20, 22, 24, 22, 22],
    },
    {
        id: 't10',
        name: 'x1080x 抓取（弃）',
        enabled: false,
        sources: ['JavBus'],
        sections: ['欧美'],
        keywords: [],
        freq: 'manual',
        lastRun: null,
        lastCount: 0,
        lastOk: true,
        spark: [0, 0, 0, 0, 0, 0, 0],
    },
];

const mockSpark = () => Array.from({ length: 7 }, () => Math.floor(Math.random() * 30));

export function listAll() { return TASKS; }
export function findById(id) { return TASKS.find(t => t.id === id); }

export function upsert(payload) {
    if (payload.id) {
        const t = findById(payload.id);
        if (t) Object.assign(t, payload);
        return t;
    }
    const t = {
        id: 't' + Date.now(),
        enabled: true,
        lastRun: null, lastCount: 0, lastOk: true,
        spark: mockSpark(),
        ...payload,
    };
    TASKS.push(t);
    return t;
}

export function remove(id) {
    TASKS = TASKS.filter(t => t.id !== id);
}

export function toggle(id, enabled) {
    const t = findById(id);
    if (t) t.enabled = enabled;
    return t;
}

// 模拟"运行任务"：随机抓取数 + 更新 spark
export function runOnce(id) {
    const t = findById(id);
    if (!t) return null;
    const got = Math.floor(Math.random() * 20);
    t.lastRun = Date.now();
    t.lastCount = got;
    t.lastOk = true;
    t.spark = [...t.spark.slice(1), got];
    return { task: t, got };
}
