import { describe, expect, it } from 'vitest'
import {
  hotlistPages,
  shellGroup,
  shellModules,
  strmPages,
  subscriptionPages,
  taskCenterPages,
  topTabs,
} from '@/features/media/mediaNav'

const labels = (items: { label: string }[]) => items.map((i) => i.label)
const active = (items: { label: string; match: (p: string) => boolean }[], path: string) =>
  items.filter((i) => i.match(path)).map((i) => i.label)

describe('topTabs', () => {
  it('原生不可用时顶栏和现在一样', () => {
    const tabs = topTabs(false)
    expect(labels(tabs)).toEqual(['首页', '媒体管理', 'NSFW', '配置'])
    expect(active(tabs, '/admin/rapid')).toEqual(['媒体管理'])
    expect(active(tabs, '/admin/hotlist/builtins')).toEqual(['媒体管理'])
  })

  it('原生可用时拆成「媒体」「任务」，秒传归任务', () => {
    const tabs = topTabs(true)
    expect(labels(tabs)).toEqual(['首页', '媒体', '任务', 'NSFW', '配置'])
    expect(tabs.find((t) => t.label === '任务')?.to).toBe('/admin/tasks')
    expect(active(tabs, '/admin/rapid')).toEqual(['任务'])
    expect(active(tabs, '/admin/tasks')).toEqual(['任务'])
    expect(active(tabs, '/admin/dedup/monitor')).toEqual(['媒体'])
    expect(active(tabs, '/admin/hotlist')).toEqual(['媒体'])
    expect(active(tabs, '/dashboard')).toEqual(['首页'])
  })
})

describe('订阅（原生订阅可用时）', () => {
  it('顶栏「媒体」默认进订阅；订阅页算媒体组', () => {
    const tabs = topTabs(true, true)
    expect(tabs.find((t) => t.label === '媒体')?.to).toBe('/admin/subscriptions')
    expect(active(tabs, '/admin/subscriptions/sub_1')).toEqual(['媒体'])
    expect(topTabs(true).find((t) => t.label === '媒体')?.to).toBe('/admin/dedup')
    expect(active(topTabs(false), '/admin/subscriptions')).toEqual(['媒体管理'])
    expect(shellGroup('/admin/subscriptions/sub_1')).toBe('media')
  })

  it('媒体组第一个是「订阅」，详情页也算它', () => {
    const media = shellModules(true, 'media', true)
    expect(labels(media)).toEqual(['订阅', '榜单', '重复清理', '入库监控'])
    // STRM 可用时排在订阅后面（设计第 5 节：订阅、整理、STRM、榜单…）
    expect(labels(shellModules(true, 'media', true, true))).toEqual([
      '订阅',
      'STRM',
      '榜单',
      '重复清理',
      '入库监控',
    ])
    expect(active(shellModules(true, 'media', false, true), '/admin/strm/settings')).toEqual([
      'STRM',
    ])
    expect(active(topTabs(true, true), '/admin/strm/artifacts')).toEqual(['媒体'])
    expect(shellGroup('/admin/strm')).toBe('media')
    expect(active(media, '/admin/subscriptions/sub_1')).toEqual(['订阅'])
    expect(labels(shellModules(true, 'media'))).toEqual(['榜单', '重复清理', '入库监控'])
    expect(labels(shellModules(true, 'tasks', true))).toEqual(['任务中心', '秒传'])
  })
})

describe('shellModules', () => {
  it('原生不可用时是原来的四个标签', () => {
    expect(labels(shellModules(false, 'media'))).toEqual([
      '重复清理',
      '入库监控',
      '热榜订阅',
      '秒传任务',
    ])
    expect(labels(shellModules(false, 'tasks'))).toEqual([
      '重复清理',
      '入库监控',
      '热榜订阅',
      '秒传任务',
    ])
  })

  it('原生可用时按组给标签：媒体组（P0 只有已有页面）、任务组', () => {
    expect(labels(shellModules(true, 'media'))).toEqual(['榜单', '重复清理', '入库监控'])
    const tasks = shellModules(true, 'tasks')
    expect(labels(tasks)).toEqual(['任务中心', '秒传'])
    expect(active(tasks, '/admin/rapid')).toEqual(['秒传'])
  })

  it('重复清理只匹配自己，不把入库监控也算进去', () => {
    const media = shellModules(true, 'media')
    expect(active(media, '/admin/dedup/monitor')).toEqual(['入库监控'])
    expect(active(media, '/admin/dedup')).toEqual(['重复清理'])
  })
})

describe('shellGroup', () => {
  it('任务中心和秒传属于任务组，其余属于媒体组', () => {
    expect(shellGroup('/admin/tasks')).toBe('tasks')
    expect(shellGroup('/admin/rapid')).toBe('tasks')
    expect(shellGroup('/admin/hotlist/defaults')).toBe('media')
    expect(shellGroup('/admin/dedup')).toBe('media')
  })
})

describe('taskCenterPages', () => {
  it('任务中心分调度台、投递记录和设置，各自只匹配自己', () => {
    const pages = taskCenterPages()
    expect(labels(pages)).toEqual(['调度台', '投递记录', '设置'])
    expect(active(pages, '/admin/tasks')).toEqual(['调度台'])
    expect(active(pages, '/admin/tasks/deliveries')).toEqual(['投递记录'])
    expect(active(pages, '/admin/tasks/settings')).toEqual(['设置'])
  })
})

describe('subscriptionPages', () => {
  it('订阅分订阅列表、设置和智能目录；详情页都不算', () => {
    const pages = subscriptionPages()
    expect(labels(pages)).toEqual(['订阅', '设置', '智能目录'])
    expect(active(pages, '/admin/subscriptions')).toEqual(['订阅'])
    expect(active(pages, '/admin/subscriptions/settings')).toEqual(['设置'])
    expect(active(pages, '/admin/subscriptions/smart-dirs')).toEqual(['智能目录'])
    expect(active(pages, '/admin/subscriptions/sub_1')).toEqual([])
  })
})

describe('strmPages', () => {
  it('STRM 分任务、产物、分享播放、设置，各自只匹配自己', () => {
    const pages = strmPages()
    expect(labels(pages)).toEqual(['任务', '产物', '分享播放', '设置'])
    expect(active(pages, '/admin/strm')).toEqual(['任务'])
    expect(active(pages, '/admin/strm/artifacts')).toEqual(['产物'])
    expect(active(pages, '/admin/strm/share-playback')).toEqual(['分享播放'])
    expect(active(pages, '/admin/strm/settings')).toEqual(['设置'])
  })
})

describe('hotlistPages', () => {
  it('原生可用时改名，免得和原生「订阅」混', () => {
    expect(labels(hotlistPages(false))).toEqual(['我的订阅', '发现榜单', '新订阅默认规则'])
    expect(labels(hotlistPages(true))).toEqual(['已订榜单', '发现榜单', '默认规则'])
  })
})
