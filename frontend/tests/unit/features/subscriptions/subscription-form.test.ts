import { describe, expect, it } from 'vitest'
import {
  changedSections,
  COMMON_EXTENSIONS,
  createBody,
  defaultSummary,
  draftFromDefaults,
  draftFromSubscription,
  errorSections,
  patchBody,
  serverErrors,
  sourceOptions,
  validateDraft,
  type FormContext,
} from '@/features/subscriptions/subscriptionForm'
import { ALL_SEASONS } from '@/features/subscriptions/selection'
import {
  ALL_INHERITED,
  makeDefaults,
  makePolicy,
  makeStrmProfile,
  makeSubscription,
} from '../../../fixtures/media/subscriptions'

const ctx: FormContext = {
  defaults: makeDefaults(),
  sources: [
    { id: 'tg_public', available: true, reason: null },
    { id: 'pansou', available: true, reason: null },
    { id: 're0', available: false, reason: 'SEARCH_AUTH_REQUIRED' },
  ],
}
const work = { media_type: 'tv' as const, tmdb_id: 1396, title: '绝命毒师' }

describe('新建表单的初始值', () => {
  it('策略各分组都跟随默认，编辑器里先放默认值；目标、STRM、定时、追更取默认值', () => {
    const d = draftFromDefaults(ctx)
    expect(d.target).toEqual({ binding_id: 'binding_115', root_id: '2345' })
    expect(d.generate_strm).toBe(true)
    expect(d.strm_profile_id).toBeNull()
    expect(d.schedule).toEqual({ enabled: false, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' })
    expect([d.continue_ongoing, d.pause_when_complete, d.organize]).toEqual([true, true, null])
    expect([
      d.quality.mode,
      d.files.mode,
      d.sources.mode,
      d.keywords.mode,
      d.rapid,
      d.validation.mode,
      d.space.mode,
      d.postprocess.mode,
    ]).toEqual(Array(8).fill('default'))
    expect(d.quality.value.min_resolution).toBe('1080p')
    expect(d.postprocess).toMatchObject({ emby_refresh: true, notify: false })
    // 全局没定来源顺序：按能力表的顺序，全局停用的关着并写原因
    expect(d.sources.items.map((i) => [i.id, i.enabled])).toEqual([
      ['tg_public', true],
      ['pansou', true],
      ['re0', false],
    ])
    // 原因码写成中文（搜索来源的原因码不在错误表里）
    expect(d.sources.items[2].hint).toBe('全局停用：要先登录')
  })

  it('默认值里定了来源顺序：按它排、打开；没列到的关着放后面', () => {
    const d = draftFromDefaults({
      ...ctx,
      // 自选链接不在顺序里排（有自选链接时后端总把它放第一）
      defaults: makeDefaults({ policy: makePolicy({ search_sources: ['manual', 'pansou'] }) }),
    })
    expect(d.sources.items.map((i) => [i.id, i.enabled])).toEqual([
      ['pansou', true],
      ['tg_public', false],
      ['re0', false],
    ])
  })

  it('顺序里有能力表没列的来源（例如已移除）：照样列出，写明不可用', () => {
    const d = draftFromDefaults({
      ...ctx,
      defaults: makeDefaults({ policy: makePolicy({ search_sources: ['gone', 'pansou'] }) }),
    })
    expect(d.sources.items[0]).toMatchObject({
      id: 'gone',
      enabled: true,
      hint: '全局停用：不可用',
    })
  })
})

describe('新建请求体', () => {
  it('全部跟随默认时 policy 只带不可继承的几项；名称空着不带', () => {
    const draft = { ...draftFromDefaults(ctx), strm_profile_id: 'profile_1', display_name: '  ' }
    expect(createBody(draft, work, ALL_SEASONS, { active: true, run_immediately: true })).toEqual({
      media_type: 'tv',
      tmdb_id: 1396,
      title: '绝命毒师',
      target: { binding_id: 'binding_115', root_id: '2345' },
      selection: ALL_SEASONS,
      schedule: { enabled: false, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' },
      lifecycle: 'active',
      run_immediately: true,
      strm_profile_id: 'profile_1',
      policy: {
        generate_strm: true,
        continue_ongoing: true,
        pause_when_complete: true,
        organize: null,
      },
    })
  })

  it('自定义的分组带上整组的值；不搜索是空数组；秒传选关是 false；先暂停时不立即运行', () => {
    const base = draftFromDefaults(ctx)
    const draft = {
      ...base,
      display_name: '老白',
      generate_strm: false,
      quality: {
        mode: 'custom' as const,
        value: { ...base.quality.value, min_resolution: '2160p' },
      },
      files: { mode: 'custom' as const, extensions: ['.mkv'], min_bytes: 1024, max_bytes: null },
      sources: { ...base.sources, mode: 'off' as const },
      keywords: { mode: 'custom' as const, value: ['Breaking Bad'] },
      rapid: 'off' as const,
      validation: {
        mode: 'custom' as const,
        max_attempted: 20,
        max_valid_discovered: 3,
        interval_seconds: 0.5,
      },
      space: { mode: 'custom' as const, enabled: true, min_free_bytes: 10 * 2 ** 30 },
      postprocess: { mode: 'custom' as const, emby_refresh: false, notify: true },
    }
    const body = createBody(draft, work, ALL_SEASONS, { active: false, run_immediately: true })
    expect(body.display_name).toBe('老白')
    expect(body.lifecycle).toBe('paused')
    expect(body.run_immediately).toBe(false)
    expect(body.strm_profile_id).toBeNull()
    expect(body.policy).toEqual({
      generate_strm: false,
      continue_ongoing: true,
      pause_when_complete: true,
      organize: null,
      quality: { ...base.quality.value, min_resolution: '2160p' },
      file_filter: { extensions: ['.mkv'], min_bytes: 1024, max_bytes: null },
      search_sources: [],
      search_keywords: ['Breaking Bad'],
      enable_rapid: false,
      validation_budget: { max_attempted: 20, max_valid_discovered: 3, interval_seconds: 0.5 },
      space_guard: { enabled: true, min_free_bytes: 10 * 2 ** 30 },
      postprocess: { emby_refresh: false, notify: true },
    })
    const custom = createBody(
      { ...base, sources: { ...base.sources, mode: 'custom' } },
      work,
      ALL_SEASONS,
      { active: true, run_immediately: false },
    )
    // 自定义来源只发打开的，按界面上的顺序
    expect(custom.policy?.search_sources).toEqual(['tg_public', 'pansou'])
  })
})

describe('编辑：从订阅读出各分组', () => {
  it('分组里的路径都在 inherit_defaults 里才算跟随默认；不搜索、秒传开关按显式值读', () => {
    const inherited = draftFromSubscription(makeSubscription(), ctx)
    expect(inherited.quality.mode).toBe('default')
    expect(inherited.files.mode).toBe('default')
    expect(inherited.strm_profile_id).toBe('profile_1')

    const explicit = makeSubscription({
      policy: makePolicy({
        inherit_defaults: ALL_INHERITED.filter(
          (p) =>
            !['quality', 'file_filter.min_bytes', 'search_sources', 'enable_rapid'].includes(p),
        ),
        quality: {
          min_resolution: '720p',
          excluded_keywords: [],
          preferred_hdr: [],
          preferred_video_codecs: [],
          legacy_scoring: null,
        },
        file_filter: { extensions: null, min_bytes: 2048, max_bytes: null },
        search_sources: [],
        enable_rapid: true,
      }) as never,
    })
    const d = draftFromSubscription(explicit, ctx)
    expect(d.quality).toMatchObject({ mode: 'custom', value: { min_resolution: '720p' } })
    // 一组里只要有一项是显式的，整组按自定义显示，三项都放生效值
    expect(d.files).toEqual({ mode: 'custom', extensions: null, min_bytes: 2048, max_bytes: null })
    expect(d.sources.mode).toBe('off')
    expect(d.rapid).toBe('custom')
    expect(d.keywords.mode).toBe('default')
  })
})

describe('编辑：只发改动', () => {
  it('没改就是 null；分组切回跟随默认发 null；改了定时、目标、名称各发各的', () => {
    const sub = makeSubscription({ display_name: '老白' })
    const base = draftFromSubscription(sub, ctx)
    expect(patchBody(base, base)).toBeNull()

    const quality = { ...base, quality: { ...base.quality, mode: 'custom' as const } }
    const back = draftFromSubscription(
      makeSubscription({
        policy: makePolicy({
          inherit_defaults: ALL_INHERITED.filter((p) => p !== 'quality'),
        }) as never,
      }),
      ctx,
    )
    expect(patchBody({ ...back, quality: { ...back.quality, mode: 'default' } }, back)).toEqual({
      policy: { quality: null },
    })
    expect(patchBody(quality, base)).toEqual({ policy: { quality: base.quality.value } })

    const changed = {
      ...base,
      display_name: '',
      schedule: { ...base.schedule, cron: '0 3 * * *' },
      target: { binding_id: 'binding_115', root_id: '999' },
    }
    expect(patchBody(changed, base)).toEqual({
      display_name: null,
      schedule: { enabled: true, cron: '0 3 * * *', timezone: 'Asia/Shanghai' },
      target: { binding_id: 'binding_115', root_id: '999' },
    })
  })

  it('选集和不可继承的开关改了也带上', () => {
    const base = draftFromSubscription(makeSubscription(), ctx)
    expect(
      patchBody({ ...base, pause_when_complete: false, generate_strm: false }, base, {
        selection: ALL_SEASONS,
        baseSelection: { mode: 'explicit', seasons: [1, 2], include_specials: false },
      }),
    ).toEqual({
      selection: ALL_SEASONS,
      policy: { pause_when_complete: false, generate_strm: false },
    })
  })
})

describe('版本冲突：别处改了哪些分区', () => {
  it('按表单分区的名字列出来，顺序同表单；没改是空的', () => {
    const base = draftFromSubscription(makeSubscription(), ctx)
    const server = {
      ...base,
      display_name: '老白',
      schedule: { ...base.schedule, cron: '0 3 * * *' },
      strm_profile_id: 'profile_2',
      pause_when_complete: false,
      quality: { ...base.quality, mode: 'custom' as const },
      rapid: 'off' as const,
    }
    const patch = patchBody(server, base, {
      selection: { mode: 'explicit', seasons: [1], include_specials: false },
      baseSelection: ALL_SEASONS,
    })
    expect(changedSections(patch)).toEqual([
      '显示名称',
      '选集',
      'STRM',
      '定时运行',
      '追新、暂停和整理',
      '质量',
      '秒传',
    ])
    expect(changedSections(null)).toEqual([])
  })
})

describe('校验', () => {
  it('没选目录、要生成 STRM 却没配置、大小上下限反了、自定义来源一个都没开、验链数字不对', () => {
    const base = { ...draftFromDefaults(ctx), strm_profile_id: 'profile_1' }
    const profiles = [makeStrmProfile()]
    expect(validateDraft(base, profiles)).toEqual({})
    expect(validateDraft({ ...base, target: null }, profiles).target).toBeTruthy()
    expect(validateDraft({ ...base, strm_profile_id: null }, profiles).strm).toContain('STRM 配置')
    expect(validateDraft(base, []).strm).toContain('这个账号还没有可用的 STRM 配置')
    expect(validateDraft(base, [makeStrmProfile({ enabled: false })]).strm).toBeTruthy()
    expect(
      validateDraft(
        { ...base, files: { mode: 'custom', extensions: null, min_bytes: 10, max_bytes: 5 } },
        profiles,
      ).files,
    ).toBeTruthy()
    expect(
      validateDraft(
        {
          ...base,
          sources: {
            mode: 'custom',
            items: base.sources.items.map((i) => ({ ...i, enabled: false })),
          },
        },
        profiles,
      ).sources,
    ).toContain('不搜索')
    expect(
      validateDraft(
        {
          ...base,
          validation: {
            mode: 'custom',
            max_attempted: 0,
            max_valid_discovered: null,
            interval_seconds: -1,
          },
        },
        profiles,
      ).validation,
    ).toBeTruthy()
    // 别的账号的 STRM 配置不算
    expect(validateDraft(base, [makeStrmProfile({ binding_id: 'binding_q' })]).strm).toBeTruthy()
  })
})

describe('后端报的字段错误对到表单分区', () => {
  it('按字段路径的第一段（policy 下看第二段）', () => {
    expect(
      errorSections([
        { path: 'policy.file_filter.min_bytes', message: '' },
        { path: 'schedule.cron', message: '' },
        { path: 'target.root_id', message: '' },
        { path: 'policy.quality', message: '' },
        { path: 'selection', message: '' },
        { path: 'whatever', message: '' },
      ]),
    ).toEqual(['files', 'schedule', 'target', 'quality', 'selection', 'other'])
    expect(
      serverErrors([
        { path: 'policy.file_filter.min_bytes', message: '格式不对' },
        { path: 'policy.file_filter.max_bytes', message: '不能小于 0' },
      ]),
    ).toEqual({
      files: 'policy.file_filter.min_bytes：格式不对；policy.file_filter.max_bytes：不能小于 0',
    })
  })
})

describe('跟随默认时写一句默认是什么', () => {
  it('质量、文件、来源、关键词、秒传、验链、空间、完成后', () => {
    const policy = makePolicy({
      file_filter: { extensions: ['.mkv', '.mp4'], min_bytes: 2 ** 30, max_bytes: null },
      validation_budget: { max_attempted: 20, max_valid_discovered: null, interval_seconds: 0.5 },
      space_guard: { enabled: true, min_free_bytes: 10 * 2 ** 30 },
    })
    const s = (group: Parameters<typeof defaultSummary>[0]) =>
      defaultSummary(group, policy, ctx.sources)
    expect(s('quality')).toBe('最低 1080p，排除 0 项')
    expect(s('files')).toBe('2 种格式，至少 1 GiB')
    expect(s('sources')).toBe('按全局：TG 公开频道、盘搜')
    expect(s('keywords')).toBe('没有额外搜索词')
    expect(s('rapid')).toBe('关')
    expect(s('validation')).toBe('最多试 20 个，有效数按全局，间隔 0.5 秒')
    expect(s('space')).toBe('剩余不到 10 GiB 时不转存')
    expect(s('postprocess')).toBe('刷新 Emby，不发通知')
    expect(defaultSummary('sources', makePolicy({ search_sources: [] }), ctx.sources)).toBe(
      '不搜索',
    )
    expect(defaultSummary('files', makePolicy(), ctx.sources)).toBe('格式和大小都不限')
    expect(defaultSummary('validation', makePolicy(), ctx.sources)).toBe('按全局')
  })

  it('能力表的搜索来源去掉自选链接；常用后缀只取后端列表里有的', () => {
    expect(
      sourceOptions({
        tg_public: { available: true, reason: null, actions: ['search'] },
        manual: { available: true, reason: null, actions: [] },
        re0: { available: false, reason: 'SEARCH_AUTH_REQUIRED', actions: [] },
      }),
    ).toEqual([
      { id: 'tg_public', available: true, reason: null },
      { id: 're0', available: false, reason: 'SEARCH_AUTH_REQUIRED' },
    ])
    expect(COMMON_EXTENSIONS).toContain('.mkv')
  })
})
