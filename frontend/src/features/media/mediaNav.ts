// features/media/mediaNav.ts —— 顶栏和媒体页头的导航项
// 原生媒体后端可用时，顶栏把「媒体管理」拆成「媒体」「任务」两个入口（设计文档第 5 节）；
// 不可用时导航和现在完全一样。订阅、整理、STRM、自动化等页面在后面几期加进来。

export interface NavItem {
  to: string
  label: string
  match: (path: string) => boolean
}

export type ShellGroup = 'media' | 'tasks'

const startsWith = (prefix: string) => (path: string) => path.startsWith(prefix)
const isTasksPath = (path: string) =>
  path.startsWith('/admin/tasks') || path.startsWith('/admin/rapid')
const isMediaPath = (path: string) =>
  path.startsWith('/admin/dedup') || path.startsWith('/admin/hotlist')

const HOME: NavItem = {
  to: '/dashboard',
  label: '首页',
  match: (p) => p === '/' || p === '/dashboard' || p === '/admin',
}
const NSFW: NavItem = { to: '/admin/crawler', label: 'NSFW', match: startsWith('/admin/crawler') }
const CONFIG: NavItem = { to: '/admin/config', label: '配置', match: startsWith('/admin/config') }

const DEDUP: NavItem = { to: '/admin/dedup', label: '重复清理', match: (p) => p === '/admin/dedup' }
const MONITOR: NavItem = {
  to: '/admin/dedup/monitor',
  label: '入库监控',
  match: startsWith('/admin/dedup/monitor'),
}

export function topTabs(native: boolean): NavItem[] {
  if (!native) {
    return [
      HOME,
      {
        to: '/admin/dedup',
        label: '媒体管理',
        match: (p) => isMediaPath(p) || p.startsWith('/admin/rapid'),
      },
      NSFW,
      CONFIG,
    ]
  }
  return [
    HOME,
    { to: '/admin/dedup', label: '媒体', match: isMediaPath },
    { to: '/admin/tasks', label: '任务', match: isTasksPath },
    NSFW,
    CONFIG,
  ]
}

export function shellGroup(path: string): ShellGroup {
  return isTasksPath(path) ? 'tasks' : 'media'
}

export function shellModules(native: boolean, group: ShellGroup): NavItem[] {
  if (!native) {
    return [
      DEDUP,
      MONITOR,
      { to: '/admin/hotlist', label: '热榜订阅', match: startsWith('/admin/hotlist') },
      { to: '/admin/rapid', label: '秒传任务', match: startsWith('/admin/rapid') },
    ]
  }
  if (group === 'tasks') {
    return [
      { to: '/admin/tasks', label: '任务中心', match: startsWith('/admin/tasks') },
      { to: '/admin/rapid', label: '秒传', match: startsWith('/admin/rapid') },
    ]
  }
  return [
    { to: '/admin/hotlist', label: '榜单', match: startsWith('/admin/hotlist') },
    DEDUP,
    MONITOR,
  ]
}

/** 任务中心的二级分段 */
export function taskCenterPages(): NavItem[] {
  return [
    { to: '/admin/tasks', label: '调度台', match: (p) => p === '/admin/tasks' },
    {
      to: '/admin/tasks/deliveries',
      label: '投递记录',
      match: startsWith('/admin/tasks/deliveries'),
    },
    { to: '/admin/tasks/settings', label: '设置', match: startsWith('/admin/tasks/settings') },
  ]
}

export function hotlistPages(native: boolean): NavItem[] {
  return [
    {
      to: '/admin/hotlist',
      label: native ? '已订榜单' : '我的订阅',
      match: (p) => p === '/admin/hotlist',
    },
    {
      to: '/admin/hotlist/builtins',
      label: '发现榜单',
      match: startsWith('/admin/hotlist/builtins'),
    },
    {
      to: '/admin/hotlist/defaults',
      label: native ? '默认规则' : '新订阅默认规则',
      match: startsWith('/admin/hotlist/defaults'),
    },
  ]
}
