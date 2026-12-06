import { describe, expect, it } from 'vitest'
import { cronText } from '@/features/media/cron'
import * as v from '@/features/strm/strmView'
import { makeCloudAccount, makeStrmProfile } from '../../../fixtures/media/subscriptions'
import { makeStrmTask } from '../../../fixtures/media/strm'

describe('定时说明', () => {
  it('预设写成中文，别的原样写表达式', () => {
    expect(cronText('0 */6 * * *')).toBe('每 6 小时')
    expect(cronText('5 4 * * 1')).toBe('cron 5 4 * * 1')
  })

  it('任务的定时：关着写不定时；开着写频率、时区和下次运行', () => {
    const off = { enabled: false, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' }
    expect(v.scheduleText(off, null)).toBe('不定时')
    const on = { ...off, enabled: true }
    expect(v.scheduleText(on, null)).toBe('每 6 小时（Asia/Shanghai）')
    expect(v.scheduleText(on, Date.UTC(2026, 11, 6, 4, 0))).toMatch(
      /^每 6 小时（Asia\/Shanghai） · 下次 /,
    )
  })
})

describe('任务和映射', () => {
  const task = makeStrmTask({
    task_id: 't1',
    path_mappings: [
      { mapping_id: 'm1', cloud_root_id: '100', output_root: '/strm/电影', enabled: true },
      { mapping_id: 'm2', cloud_root_id: '200', output_root: '/strm/剧集', enabled: false },
    ],
  })
  const mine = makeStrmProfile({
    profile_id: 'p1',
    mapping_set_id: 't1',
    cloud_root_id: '100',
    output_root: '/strm/电影',
  })
  const other = makeStrmProfile({
    profile_id: 'p9',
    mapping_set_id: null,
    cloud_root_id: '900',
    output_root: '/strm/x',
  })
  const stale = makeStrmProfile({
    profile_id: 'p8',
    mapping_set_id: 'gone',
    cloud_root_id: '800',
    output_root: '/strm/y',
  })

  it('每条映射按任务 ID 和两个根目录对上自己的 profile；对不上的是 null', () => {
    // 别的任务里同样两个根目录的、本任务里输出目录不一样的（改过目录留下的），都不算
    const twin = makeStrmProfile({
      profile_id: 'p2',
      mapping_set_id: 't0',
      cloud_root_id: '100',
      output_root: '/strm/电影',
    })
    const moved = makeStrmProfile({
      profile_id: 'p3',
      mapping_set_id: 't1',
      cloud_root_id: '100',
      output_root: '/strm/旧',
    })
    const [row] = v.taskRows([task], [other, twin, moved, mine])
    expect(row.mappings.map((m) => [m.mapping.mapping_id, m.profile?.profile_id ?? null])).toEqual([
      ['m1', 'p1'],
      ['m2', null],
    ])
  })

  it('不属于任何现有任务的 profile 放「其他生成配置」', () => {
    expect(v.looseProfiles([task], [mine, other, stale]).map((p) => p.profile_id)).toEqual([
      'p9',
      'p8',
    ])
  })

  it('云盘目录：根目录、账号默认目录认得出，别的写 ID', () => {
    const account = makeCloudAccount({ default_root_id: '2345' })
    expect(v.dirLabel(account, '0')).toBe('根目录')
    expect(v.dirLabel(account, '2345')).toBe('账号默认目录（ID 2345）')
    expect(v.dirLabel(account, '77')).toBe('目录 ID 77')
    expect(v.dirLabel(undefined, '0')).toBe('目录 ID 0')
  })

  it('新映射的 ID 不和现有的重复', () => {
    expect(v.newMappingId(['m1', 'm2'])).toBe('m3')
    expect(v.newMappingId(['m1', 'm3'])).toBe('m2')
    expect(v.newMappingId([])).toBe('m1')
  })
})

describe('状态的说法', () => {
  it('播放方式', () => {
    expect(v.playModeLabel('auto')).toBe('自动')
    expect(v.playModeLabel('redirect')).toBe('302 跳转')
    expect(v.playModeLabel('proxy')).toBe('本机代理')
  })

  it('产物状态和播放授权', () => {
    expect(v.artifactState('committed')).toEqual({ label: '已生成', tone: 'success' })
    // 色调和任务状态共用一套（jobPresentation 的 Tone），出错是 danger
    expect(v.artifactState('missing')).toEqual({ label: '文件不见了', tone: 'danger' })
    expect(v.artifactState('revoked').label).toBe('已撤销')
    expect(v.artifactState('weird')).toEqual({ label: 'weird', tone: 'neutral' })
    expect(v.ARTIFACT_STATES.map((s) => s.value)).toEqual([
      'committed',
      'planned',
      'writing',
      'missing',
      'conflict',
      'revoked',
    ])
  })

  it('生成方式：原样、按整理结果', () => {
    expect(v.modeLabel('raw')).toBe('原样')
    expect(v.modeLabel('organized')).toBe('按整理结果')
  })

  it('上次结果：任务状态照状态表；错误码写成失败和原因', () => {
    expect(v.lastOutcome(null)).toBeNull()
    expect(v.lastOutcome('succeeded')).toEqual({ state: 'succeeded' })
    expect(v.lastOutcome('partial_success')).toEqual({ state: 'partial_success' })
    expect(v.lastOutcome('TASK_TIMEOUT')).toEqual({
      state: 'TASK_TIMEOUT',
      label: '失败：运行超时',
      tone: 'danger',
    })
    expect(v.lastOutcome('WEIRD_CODE')).toMatchObject({ label: '失败：WEIRD_CODE', tone: 'danger' })
  })

  it('其他生成配置是哪来的', () => {
    const p = makeStrmProfile({ mapping_set_id: null })
    expect(v.looseOrigin(p)).toBe('不属于任何任务（例如订阅用的）')
    expect(v.looseOrigin({ ...p, mapping_set_id: 'strm_task_gone' })).toBe('原来的任务已经归档')
  })

  it('最近接收的复制状态', () => {
    expect(v.copyState('ready')).toEqual({ label: '可以播放', tone: 'success' })
    expect(v.copyState('pending').label).toBe('正在复制')
    expect(v.copyState('deleting').label).toBe('正在清理')
    expect(v.copyState('deleted').label).toBe('已清理')
  })
})
