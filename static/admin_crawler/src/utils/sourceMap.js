// 来源单一事实源：UI label 与后端 id / 图表 short key 的映射
// - id     : 后端 / API 中的标准取值（提交给 BFF 的 source 用这个）
// - short  : 图表 daily 数据中的字段名 / data-source 属性（areaChart / stackBar 硬依赖）
// - label  : UI 显示给用户的中文/可读名称
export const SOURCE_MAP = [
    { id: 'sehuatang', short: 'sht',    label: '色花堂' },
    { id: 't66y',      short: 't66y',   label: 't66y'   },
    { id: 'x1080x',    short: 'x1080x', label: 'x1080x' },
];
