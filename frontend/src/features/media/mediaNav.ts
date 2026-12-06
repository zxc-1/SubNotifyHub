// features/media/mediaNav.ts —— 顶栏和媒体页头的导航项
// 原生媒体后端可用时，顶栏把「媒体管理」拆成「媒体」「任务」两个入口（设计文档第 5 节）；
// 不可用时导航和现在完全一样。原生订阅可用时媒体组第一个是「订阅」，也是「媒体」的默认入口；
// STRM 可用时排在订阅后面；整理、自动化等页面在后面几期加进来。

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
  path.startsWith('/admin/dedup') ||
  path.startsWith('/admin/hotlist') ||
  path.startsWith('/admin/subscriptions') ||
  path.startsWith('/admin/strm')

const HOME: NavItem = {
  to: '/dashboard',
  label: '首页',
  match: (p) => p === '/' || p === '/dashboard' || p === '/admin',
}
const NSFW: NavItem = { to: '/admin/crawler', label: 'NSFW', match: startsWith('/admin/crawler') }
const CONFIG: NavItem = { to: '/admin/config', label: '配置', match: startsWith('/admin/config') }

const DEDUP: NavItem = { to: '/admin/dedup', label: '重复清理', match: (p) => p === '/admin/dedup' }
const SUBSCRIPTIONS: NavItem = {
  to: '/admin/subscriptions',
  label: '订阅',
  match: startsWith('/admin/subscriptions'),
}
const STRM: NavItem = { to: '/admin/strm', label: 'STRM', match: startsWith('/admin/strm') }
const MONITOR: NavItem = {
  to: '/admin/dedup/monitor',
  label: '入库监控',
  match: startsWith('/admin/dedup/monitor'),
}

/** subscriptions：原生订阅可用（能力表 features.subscriptions）；strm：原样 STRM 可用（features.strm） */
export function topTabs(native: boolean, subscriptions = false): NavItem[] {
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
    { to: subscriptions ? SUBSCRIPTIONS.to : '/admin/dedup', label: '媒体', match: isMediaPath },
    { to: '/admin/tasks', label: '任务', match: isTasksPath },
    NSFW,
    CONFIG,
  ]
}

export function shellGroup(path: string): ShellGroup {
  return isTasksPath(path) ? 'tasks' : 'media'
}

export function shellModules(
  native: boolean,
  group: ShellGroup,
  subscriptions = false,
  strm = false,
): NavItem[] {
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
    ...(subscriptions ? [SUBSCRIPTIONS] : []),
    ...(strm ? [STRM] : []),
    { to: '/admin/hotlist', label: '榜单', match: startsWith('/admin/hotlist') },
    DEDUP,
    MONITOR,
  ]
}

/** 订阅的二级分段：列表、设置、TMDB 智能目录（详情页有自己的返回链接，不算在里面） */
export function subscriptionPages(): NavItem[] {
  return [
    { to: '/admin/subscriptions', label: '订阅', match: (p) => p === '/admin/subscriptions' },
    {
      to: '/admin/subscriptions/settings',
      label: '设置',
      match: startsWith('/admin/subscriptions/settings'),
    },
    {
      to: '/admin/subscriptions/smart-dirs',
      label: '智能目录',
      match: startsWith('/admin/subscriptions/smart-dirs'),
    },
  ]
}

/** STRM 的二级分段：任务、产物、分享播放、设置 */
export function strmPages(): NavItem[] {
  return [
    { to: '/admin/strm', label: '任务', match: (p) => p === '/admin/strm' },
    { to: '/admin/strm/artifacts', label: '产物', match: startsWith('/admin/strm/artifacts') },
    {
      to: '/admin/strm/share-playback',
      label: '分享播放',
      match: startsWith('/admin/strm/share-playback'),
    },
    { to: '/admin/strm/settings', label: '设置', match: startsWith('/admin/strm/settings') },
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
