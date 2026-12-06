import { describe, expect, it } from 'vitest'
import * as d from '@/features/strm/taskDraft'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'
import { makeStrmTask } from '../../../fixtures/media/strm'

const A115 = makeCloudAccount({ binding_id: 'b115', is_default: false, default_root_id: '2345' })
const QUARK = makeCloudAccount({
  binding_id: 'bquark',
  provider_id: 'quark',
  name: '夸克',
  is_default: true,
  default_root_id: '0',
})
// 账号状态取值照 sql/001_core.sql：verified / unavailable / identity_changed / retired
const LOCKED = makeCloudAccount({
  binding_id: 'b189',
  provider_id: 'cloud189',
  state: 'unavailable',
})
const ctx = (over: Partial<d.ValidateContext> = {}): d.ValidateContext => ({
  accounts: [A115, QUARK, LOCKED],
  defaultBaseUrl: 'http://10.0.0.2:8000',
  isNew: true,
  ...over,
})
const valid = (): d.TaskDraft => ({
  ...d.newDraft([A115]),
  name: '电影',
  mappings: [{ mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/电影', enabled: true }],
})

describe('新建任务的草稿', () => {
  it('默认用核验过的默认账号，第一条映射从账号的默认目录开始', () => {
    const draft = d.newDraft([LOCKED, A115, QUARK])
    expect(draft.binding_id).toBe('bquark')
    expect(draft.mappings).toEqual([
      { mapping_id: 'm1', cloud_root_id: '0', output_root: '', enabled: true },
    ])
    // 后端 StrmSchedule 的默认值：不定时、每 6 小时、上海时区
    expect(draft.schedule).toEqual({
      enabled: false,
      cron: '0 */6 * * *',
      timezone: 'Asia/Shanghai',
    })
    expect(d.newDraft([LOCKED, A115]).binding_id).toBe('b115')
    expect(d.newDraft([LOCKED]).binding_id).toBe('')
    expect(d.startDir(undefined)).toBe('')
  })

  it('提交的定义：名称、地址、时区去掉首尾空白，超时分钟换成秒，空着是 null', () => {
    const draft = valid()
    draft.name = '  电影  '
    draft.base_url = ' http://10.0.0.2:8000 '
    draft.schedule = { enabled: true, cron: '0 3 * * *', timezone: ' Asia/Tokyo ' }
    draft.mappings[0].output_root = ' /strm/电影 '
    draft.timeout_minutes = 90
    draft.postprocess = { emby_refresh: true, notify: false }
    expect(d.definitionOf(draft)).toEqual({
      name: '电影',
      binding_id: 'b115',
      base_url: 'http://10.0.0.2:8000',
      enabled: true,
      schedule: { enabled: true, cron: '0 3 * * *', timezone: 'Asia/Tokyo' },
      path_mappings: [
        { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/电影', enabled: true },
      ],
      postprocess: { emby_refresh: true, notify: false },
      task_timeout_seconds: 5400,
    })
    draft.timeout_minutes = null
    expect(d.definitionOf(draft).task_timeout_seconds).toBeNull()
  })
})

describe('校验', () => {
  it('填对了没有错误', () => {
    expect(d.validateDraft(valid(), ctx())).toEqual({})
  })

  it('名称：不能空着、最多 256 个字', () => {
    expect(d.validateDraft({ ...valid(), name: '  ' }, ctx()).name).toBe('名称不能空着')
    expect(d.validateDraft({ ...valid(), name: '名'.repeat(257) }, ctx()).name).toContain('256')
    expect(d.validateDraft({ ...valid(), name: '名'.repeat(256) }, ctx()).name).toBeUndefined()
  })

  it('账号：新建时要选、要核验过；修改时不查（不能换）', () => {
    expect(d.validateDraft({ ...valid(), binding_id: '' }, ctx()).binding_id).toBe('选一个网盘账号')
    expect(d.validateDraft({ ...valid(), binding_id: 'b189' }, ctx()).binding_id).toContain('核验')
    expect(
      d.validateDraft({ ...valid(), binding_id: 'gone' }, ctx({ isNew: false })).binding_id,
    ).toBeUndefined()
  })

  it('播放地址：http / https、不带账号密码和参数；空着要看设置里有没有默认的', () => {
    const urlError = (base_url: string, defaultBaseUrl: string | null = 'http://x') =>
      d.validateDraft({ ...valid(), base_url }, ctx({ defaultBaseUrl })).base_url
    expect(urlError('http://192.168.1.10:8000')).toBeUndefined()
    expect(urlError('https://media.example.com/strm')).toBeUndefined()
    expect(urlError('ftp://192.168.1.10')).toContain('http://')
    expect(urlError('192.168.1.10:8000')).toContain('http://')
    expect(urlError('http://admin:pw@192.168.1.10')).toContain('账号密码')
    expect(urlError('http://192.168.1.10/?token=1')).toBeDefined()
    expect(urlError('http://192.168.1.10/#a')).toBeDefined()
    expect(urlError('http://192.168.1.10:99999')).toBeDefined()
    expect(urlError('http://192.168.1.10/a b')).toBe('地址里不能有空格')
    // 空着：设置里有默认的就用默认的；设置里也没有就要填；没读到设置时不拦
    expect(urlError('')).toBeUndefined()
    expect(urlError('', '')).toContain('要填')
    expect(urlError('', null)).toBeUndefined()
  })

  it('时区要认得出', () => {
    const zoneError = (timezone: string) =>
      d.validateDraft({ ...valid(), schedule: { ...valid().schedule, timezone } }, ctx()).timezone
    expect(zoneError('Asia/Tokyo')).toBeUndefined()
    expect(zoneError(' ')).toBe('时区不能空着')
    expect(zoneError('Mars/Base')).toContain('认不出')
  })

  it('超时：空着按全局；填了要大于 0', () => {
    const timeoutError = (timeout_minutes: number | null) =>
      d.validateDraft({ ...valid(), timeout_minutes }, ctx()).timeout
    expect(timeoutError(null)).toBeUndefined()
    expect(timeoutError(1)).toBeUndefined()
    expect(timeoutError(0)).toBe('超时要大于 0 分钟')
    expect(timeoutError(-5)).toBeDefined()
    expect(timeoutError(Number.NaN)).toBeDefined()
  })

  it('映射：要选目录、输出目录是不含 .. 的绝对路径；开着的映射不能用同一个云盘目录', () => {
    const draft = valid()
    draft.mappings = [
      { mapping_id: 'm1', cloud_root_id: '100', output_root: '/strm/a', enabled: true },
      { mapping_id: 'm2', cloud_root_id: '100', output_root: 'strm/b', enabled: true },
      { mapping_id: 'm3', cloud_root_id: '100', output_root: '/strm/../etc', enabled: false },
      { mapping_id: 'm4', cloud_root_id: '', output_root: '  ', enabled: true },
      { mapping_id: 'm5', cloud_root_id: '500', output_root: `/${'a'.repeat(256)}`, enabled: true },
    ]
    const errors = d.validateDraft(draft, ctx())
    expect(errors).toEqual({
      'mapping:m2:dir': '和上面一条开着的映射是同一个云盘目录',
      'mapping:m2:output_root': '要写服务器上的绝对路径，以 / 开头',
      'mapping:m3:output_root': '不能有 .. 这样的上级目录',
      'mapping:m4:dir': '选一个云盘目录',
      'mapping:m4:output_root': '填输出目录',
      'mapping:m5:output_root': '输出目录太长了（最多 256 个字）',
    })
  })

  it('关着的映射不占目录：前面关着、后面开着的同一个目录不算重复', () => {
    const draft = valid()
    draft.mappings = [
      { mapping_id: 'm1', cloud_root_id: '100', output_root: '/strm/a', enabled: false },
      { mapping_id: 'm2', cloud_root_id: '100', output_root: '/strm/b', enabled: true },
    ]
    expect(d.validateDraft(draft, ctx())).toEqual({})
  })

  it('最多 100 条映射', () => {
    const draft = valid()
    draft.mappings = Array.from({ length: 101 }, (_, i) => ({
      mapping_id: `m${i + 1}`,
      cloud_root_id: String(i + 1),
      output_root: `/strm/${i}`,
      enabled: true,
    }))
    expect(d.validateDraft(draft, ctx()).mappings).toBe('最多 100 条映射')
    draft.mappings.pop()
    expect(d.validateDraft(draft, ctx()).mappings).toBeUndefined()
  })
})

describe('修改任务', () => {
  const task = makeStrmTask({
    task_id: 't1',
    binding_id: 'b115',
    task_timeout_seconds: 90,
    path_mappings: [
      { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/movies', enabled: true },
      { mapping_id: 'm2', cloud_root_id: '77', output_root: '/strm/docs', enabled: false },
    ],
  })

  it('打开时的草稿照任务来，秒数换成分钟', () => {
    const draft = d.draftOf(task)
    expect(draft.timeout_minutes).toBe(1.5)
    expect(draft.mappings).toEqual(task.path_mappings)
    // 草稿是副本：改草稿不动任务
    draft.mappings[0].enabled = false
    expect(task.path_mappings?.[0].enabled).toBe(true)
  })

  it('没改就是空的；90 秒显示成 1.5 分钟，原样保存不算改', () => {
    expect(d.changesOf(task, d.draftOf(task))).toEqual({})
  })

  it('只交改过的字段；映射表、定时、收尾改了整个交；清空地址交空字符串、清空超时交 null', () => {
    const draft = d.draftOf(task)
    draft.name = '115 电影（新）'
    draft.base_url = ''
    draft.schedule.cron = '0 3 * * *'
    draft.mappings[1].enabled = true
    draft.timeout_minutes = null
    expect(d.changesOf(task, draft)).toEqual({
      name: '115 电影（新）',
      base_url: '',
      schedule: { enabled: true, cron: '0 3 * * *', timezone: 'Asia/Shanghai' },
      path_mappings: [
        { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/movies', enabled: true },
        { mapping_id: 'm2', cloud_root_id: '77', output_root: '/strm/docs', enabled: true },
      ],
      task_timeout_seconds: null,
    })
    const other = d.draftOf(task)
    other.enabled = false
    other.postprocess.notify = true
    expect(d.changesOf(task, other)).toEqual({
      enabled: false,
      postprocess: { emby_refresh: true, notify: true },
    })
  })

  it('加映射：ID 不复用这次编辑里出现过的，目录从账号默认目录开始', () => {
    const draft = d.draftOf(task)
    draft.mappings = draft.mappings.filter((m) => m.mapping_id !== 'm2')
    d.addMapping(draft, A115, ['m1', 'm2'])
    expect(draft.mappings.at(-1)).toEqual({
      mapping_id: 'm3',
      cloud_root_id: '2345',
      output_root: '',
      enabled: true,
    })
    d.addMapping(draft, undefined, ['m1', 'm2'])
    expect(draft.mappings.at(-1)?.mapping_id).toBe('m4')
    expect(draft.mappings.at(-1)?.cloud_root_id).toBe('')
  })
})

describe('后端报的字段对到表单', () => {
  it('按提交时的顺序找映射；定时、时区、超时各有位置；对不上的放顶部', () => {
    const { errors, general } = d.serverErrors(
      [
        { path: 'path_mappings.1.output_root', message: '格式不对' },
        { path: 'path_mappings.0.cloud_root_id', message: '不能为空' },
        // 同一格报了两条，留第一条
        { path: 'path_mappings.0.mapping_id', message: '太长了' },
        { path: 'schedule.timezone', message: '格式不对' },
        { path: 'schedule.cron', message: '格式不对' },
        { path: 'task_timeout_seconds', message: '要大于 0' },
        { path: 'base_url', message: '格式不对' },
        { path: 'path_mappings.9.output_root', message: '格式不对' },
        { path: '', message: '映射重复' },
      ],
      ['m1', 'm3'],
    )
    expect(errors).toEqual({
      'mapping:m3:output_root': '格式不对',
      'mapping:m1:dir': '不能为空',
      timezone: '格式不对',
      cron: '格式不对',
      timeout: '要大于 0',
      base_url: '格式不对',
      mappings: '格式不对',
    })
    expect(general).toEqual(['映射重复'])
  })

  it('提交的映射顺序：新建看定义，修改看交了的映射表', () => {
    const definition = d.definitionOf(valid())
    expect(d.submittedMappingIds({ kind: 'create', definition })).toEqual(['m1'])
    expect(d.submittedMappingIds({ kind: 'update', changes: { name: 'x' } })).toEqual([])
    expect(
      d.submittedMappingIds({
        kind: 'update',
        changes: { path_mappings: [{ ...definition.path_mappings![0], mapping_id: 'm7' }] },
      }),
    ).toEqual(['m7'])
  })

  it('全局设置：默认播放地址；超时先看 strm.task，再看 strm.generate，最后用通用的', () => {
    const config = (jobs: object | undefined, base_url = 'http://10.0.0.2:8000') =>
      ({ revision: 1, secret_status: {}, values: { strm: { base_url }, jobs } }) as never
    expect(
      d.defaultsOf(
        config({
          default_timeout_seconds: 3600,
          timeout_seconds_by_kind: { 'strm.generate': 10800, 'strm.task': 7200 },
        }),
      ),
    ).toEqual({ base_url: 'http://10.0.0.2:8000', timeout_seconds: 7200 })
    expect(
      d.defaultsOf(
        config({
          default_timeout_seconds: 3600,
          timeout_seconds_by_kind: { 'strm.generate': 9000 },
        }),
      ).timeout_seconds,
    ).toBe(9000)
    expect(
      d.defaultsOf(config({ default_timeout_seconds: 1800, timeout_seconds_by_kind: {} }))
        .timeout_seconds,
    ).toBe(1800)
    expect(d.defaultsOf(config(undefined, '')).base_url).toBe('')
  })

  it('时长写成小时、分钟或秒', () => {
    expect(d.durationText(10800)).toBe('3 小时')
    expect(d.durationText(5400)).toBe('90 分钟')
    expect(d.durationText(45)).toBe('45 秒')
  })
})
