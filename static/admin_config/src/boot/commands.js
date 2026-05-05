// boot/commands.js —— ⌘K 命令面板的命令清单
//
// 工厂函数：buildCommands({ showPanel, runServiceTest }) → 命令数组
// 拆出来的原因：
//   - 让 main.js 只关心 boot 编排；命令清单的增删改不再污染主入口。
//   - showPanel / runServiceTest 是 main.js 的私有函数（依赖 PANELS 表），
//     用 factory 注入避免 commands.js 反过来 import main.js（循环依赖）。
//
// 其它依赖（saveConfig 等）都来自 dataLayer 这种叶子模块，直接 import。

import { Icons } from '../components/icons.js';
import { confirmModal } from '../components/modal.js';
import { getTheme, toggleTheme } from '../components/theme.js';
import { SERVICES } from '../api/meta.js';
import {
    saveConfig, openDiffModal, discardChanges,
    importConfig, exportConfig, loadConfig,
} from './dataLayer.js';

export function buildCommands({ showPanel, runServiceTest }) {
    const list = [
        {
            label: '保存所有更改',
            icon: Icons.save,
            shortcut: '⌘ S',
            keywords: ['save', '保存'],
            action: () => saveConfig(),
        },
        {
            label: '查看变更（Diff）',
            icon: Icons.diff,
            keywords: ['diff', 'changes', '变更'],
            action: () => openDiffModal(),
        },
        {
            label: '放弃所有未保存改动',
            icon: Icons.refresh,
            keywords: ['discard', 'reset', '放弃'],
            action: async () => {
                const ok = await confirmModal({
                    title: '放弃未保存的更改？',
                    message: '所有当前服务的未保存改动都会被丢弃，且无法恢复。',
                    okText: '放弃改动',
                    cancelText: '取消',
                    danger: true,
                });
                if (ok) discardChanges();
            },
        },
        {
            label: '导入配置',
            icon: Icons.upload,
            keywords: ['import', '导入'],
            action: importConfig,
        },
        {
            label: '导出配置',
            icon: Icons.download,
            keywords: ['export', '导出'],
            action: exportConfig,
        },
        {
            label: '切换主题',
            icon: getTheme() === 'dark' ? Icons.sun : Icons.moon,
            shortcut: 'T',
            keywords: ['theme', 'dark', 'light', '主题'],
            action: () => toggleTheme(),
        },
        {
            label: '重新加载配置',
            icon: Icons.refresh,
            keywords: ['reload', 'refresh', '刷新'],
            action: loadConfig,
        },
    ];
    // 跳服务命令（每个 service 一条）
    for (const svc of SERVICES) {
        list.push({
            label: `跳转 · ${svc.name}`,
            icon: svc.icon,
            keywords: [svc.id, svc.name, svc.subtitle],
            action: () => showPanel(svc.id),
        });
    }
    // 测试命令（仅可测试的服务）
    for (const svc of SERVICES) {
        if (!svc.canTest) continue;
        list.push({
            label: `测试 · ${svc.name}`,
            icon: Icons.checkCircle,
            keywords: ['test', '测试', svc.id, svc.name],
            action: () => { showPanel(svc.id); runServiceTest(svc.id); },
        });
    }
    return list;
}
