// Mock 海报数据 — 上线后可整文件删除
import { rand } from '../src/utils/seed.js';

const SOURCES = ['色花堂', '91Porn', 'JavBus'];
const SECTIONS = ['亚洲无码', '国产原创', '动漫', '欧美'];
const TITLES = [
    '【国产精品】某网红主播私房合集 4K 蓝光收藏版',
    '[亚洲无码] 极品美少女初体验 全程无码高清',
    '【动漫】2025 年度新番合集 1080P 中文字幕',
    '[欧美] 经典作品集 BluRay Remux',
    '【独家】某大学校花私拍流出 完整版',
    '[国产] 邻家女孩 真实情侣自拍系列',
    '【4K】高质量影像作品 杜比视界',
    '[制服诱惑] 学生 / 护士 / 空姐 系列合辑',
    '【新片速递】本周热门作品 Top 20',
    '[精选] 老司机推荐合集 第 47 期',
    '【高清】某位人气模特个人写真',
    '[原档] 蓝光原盘 50G 完整收藏版',
    '【限时】下架前最后一波资源',
    '[VR] 沉浸式 3D 体验合集',
    '【私拍】某摄影师作品集 RAW 原档',
    '[现场] 演出实录 多机位高清',
    '【花絮】幕后拍摄独家放出',
    '[修复版] 经典作品 4K 修复',
    '【合集】2024 年度回顾',
    '[导演剪辑] 加长完整版',
];
const STATUSES = ['new', 'delivered', 'failed', null, null, null, null, null];

let CACHE = null;

export function generate(n = 200) {
    const list = [];
    const now = Date.now();
    for (let i = 0; i < n; i++) {
        const tid = 100000 + i;
        const ts = now - Math.floor(Math.random() * 14 * 24 * 3600 * 1000);
        list.push({
            id: tid, tid,
            title: rand(TITLES),
            source: rand(SOURCES),
            section: rand(SECTIONS),
            cover: `https://picsum.photos/seed/${tid}/600/800`,
            status: rand(STATUSES),
            ts,
            link: `https://example.com/thread/${tid}`,
            tags: ['HD', '4K', '中字', '原档', '完整'].filter(() => Math.random() > 0.6),
            desc: '该资源由系统自动抓取整理，含完整封面与详情链接。点击「投递到网盘」可一键转存到默认目标。',
        });
    }
    return list.sort((a, b) => b.ts - a.ts);
}

export function listAll() {
    if (!CACHE) CACHE = generate();
    return CACHE;
}

export function refresh() {
    CACHE = generate();
    return CACHE;
}

export function findById(id) {
    return listAll().find(x => x.id === id);
}

export function setStatus(id, status) {
    const p = findById(id);
    if (p) p.status = status;
    return p;
}
