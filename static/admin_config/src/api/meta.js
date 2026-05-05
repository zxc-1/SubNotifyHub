// 服务元数据：图标 / 标题 / 副标题 / 文档 / 测试方法
// 用于 rail 渲染 + 命令面板跳转 + panel 头部
import { Icons } from '../components/icons.js';

export const SERVICES = [
    {
        id: 'emby',
        section: 'media',
        name: 'Emby',
        subtitle: '媒体库元数据 · 通知锚点',
        icon: Icons.emby,
        canTest: true,
    },
    {
        id: 'tmdb',
        section: 'media',
        name: 'TMDB',
        subtitle: '影视元数据补全',
        icon: Icons.tmdb,
        canTest: false,
    },
    {
        id: 'webhook',
        section: 'media',
        name: 'Webhook',
        subtitle: '接入安全 · IP 白名单',
        icon: Icons.webhook,
        canTest: true,
    },
    {
        id: 'notifier',
        section: 'notify',
        name: '通知器',
        subtitle: '渠道 / 重试 / 聚合 / 去重',
        icon: Icons.bell,
        canTest: true,
    },
    {
        id: 'telegram',
        section: 'notify',
        name: 'Telegram Bot',
        subtitle: '凭证 · 模式 · 访问控制',
        icon: Icons.telegram,
        canTest: true,
    },
    {
        id: 'cloud115',
        section: 'storage',
        name: '115 网盘',
        subtitle: 'Cookie · 扫码 · 去重',
        icon: Icons.cloud,
        canTest: true,
    },
    {
        id: 'forward',
        section: 'storage',
        name: 'Forward Bridge',
        subtitle: '转发桥 · MediaHelp · 鉴权',
        icon: Icons.forward,
        canTest: true,
    },
    {
        id: 'hdhive',
        section: 'storage',
        name: 'HDHive',
        subtitle: '账号 · 自动签到',
        icon: Icons.hive,
        canTest: false,
    },
];

export const SECTIONS = {
    media:   { label: '媒体源' },
    notify:  { label: '通知' },
    storage: { label: '网盘 / 中继' },
};

export function getService(id) {
    return SERVICES.find(s => s.id === id) || null;
}
