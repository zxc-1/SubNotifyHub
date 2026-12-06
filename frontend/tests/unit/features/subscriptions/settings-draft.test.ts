import { describe, expect, it } from 'vitest'
import {
  buildPatch,
  changedPaths,
  conflictingPaths,
  defaultDraft,
  draftFromConfig,
  fieldLabel,
  sectionOfPath,
  validateSettings,
  withChanges,
} from '@/features/subscriptions/settings/settingsDraft'
import { makeMediaConfig, makeSubscriptionDefaults } from '../../../fixtures/media/settings'

describe('订阅设置的草稿', () => {
  it('从全局配置取：默认目标、定时、搜索、文件、质量、空间、整理、清理；没写的验链覆盖是空（按全局）', () => {
    const d = draftFromConfig(makeMediaConfig())
    expect(d.target).toEqual({ binding_id: 'binding_115', root_id: '2345' })
    expect([d.cron, d.timezone]).toEqual(['0 */6 * * *', 'Asia/Shanghai'])
    expect(d.search_sources).toBeNull()
    expect(d.validation).toEqual({
      max_attempted: null,
      max_valid_discovered: null,
      interval_seconds: null,
    })
    expect(d.files).toEqual({ extensions: null, min_bytes: null, max_bytes: null })
    expect(d.quality.min_resolution).toBe('1080p')
    expect(d.space).toEqual({ enabled: false, min_free_bytes: 0 })
    expect([d.season_directory_format, d.year_strategy]).toEqual([
      'season_padded',
      'first_air_date',
    ])
    expect(d.cleanup.mode).toBe('global')
    // 草稿是拷贝：改草稿不动原配置
    const config = makeMediaConfig({
      subscription_defaults: makeSubscriptionDefaults({ search_keywords: ['老白'] }),
    })
    const copy = draftFromConfig(config)
    copy.search_keywords.push('杰西')
    expect(config.subscription_defaults?.search_keywords).toEqual(['老白'])
  })

  it('只提交改过的字段，按后端深合并拼补丁：目录成对提交，按账号清理整个替换，验链按项', () => {
    const base = draftFromConfig(
      makeMediaConfig({
        subscription_defaults: makeSubscriptionDefaults({
          cleanup: {
            ...makeSubscriptionDefaults().cleanup!,
            mode: 'per_account',
            accounts: { binding_115: true, binding_quark: false },
          },
        }),
      }),
    )
    expect(base.cleanup.accounts).toEqual({ binding_115: true, binding_quark: false })
    const draft = structuredClone(base)
    draft.cron = '0 3 * * *'
    draft.target = { binding_id: 'binding_quark', root_id: '0' }
    draft.validation.max_attempted = 30
    draft.cleanup.accounts = { binding_115: true }
    draft.season_directory_format = 'chinese_season'
    expect(changedPaths(base, draft).map((p) => p.join('.'))).toEqual([
      'cron',
      'subscription_defaults.target',
      'subscription_defaults.validation_budget.max_attempted',
      'organization.season_directory_format',
      'subscription_defaults.cleanup.accounts',
    ])
    expect(buildPatch(base, draft)).toEqual({
      cron: '0 3 * * *',
      subscription_defaults: {
        target: { binding_id: 'binding_quark', root_id: '0' },
        validation_budget: { max_attempted: 30 },
        cleanup: { accounts: { binding_115: true } },
      },
      organization: { season_directory_format: 'chinese_season' },
    })
    expect(buildPatch(base, structuredClone(base))).toEqual({})
  })

  it('清空默认目录、关掉验链覆盖都按显式 null 提交', () => {
    const base = draftFromConfig(
      makeMediaConfig({
        subscription_defaults: makeSubscriptionDefaults({
          validation_budget: {
            max_attempted: 10,
            max_valid_discovered: null,
            interval_seconds: 0.5,
          },
        }),
      }),
    )
    expect(base.validation.interval_seconds).toBe(0.5)
    const draft = structuredClone(base)
    draft.target = null
    draft.validation.max_attempted = null
    expect(buildPatch(base, draft)).toEqual({
      subscription_defaults: { target: null, validation_budget: { max_attempted: null } },
    })
  })

  it('409 以后：自己改过、服务端也改了的才算冲突；没冲突的改动搬到服务端新版本上', () => {
    const base = draftFromConfig(makeMediaConfig())
    const mine = structuredClone(base)
    mine.cron = '0 3 * * *'
    mine.space = { enabled: true, min_free_bytes: 50 * 2 ** 30 }
    const latest = draftFromConfig(
      makeMediaConfig({
        cron: '0 */12 * * *',
        timezone: 'UTC',
      }),
    )
    const dirty = changedPaths(base, mine)
    expect(conflictingPaths(base, latest, dirty).map((p) => p.join('.'))).toEqual(['cron'])
    const moved = withChanges(latest, mine, dirty)
    expect(moved.cron).toBe('0 3 * * *')
    expect(moved.timezone).toBe('UTC')
    expect(moved.space).toEqual({ enabled: true, min_free_bytes: 50 * 2 ** 30 })
    // 搬过去的是拷贝（字典、对象类的字段也一样）
    mine.cleanup.accounts = { binding_115: true }
    const withAccounts = withChanges(latest, mine, changedPaths(base, mine))
    mine.cleanup.accounts.binding_115 = false
    expect(withAccounts.cleanup.accounts).toEqual({ binding_115: true })
  })

  it('校验范围照后端：按分区给错误', () => {
    const d = draftFromConfig(makeMediaConfig())
    expect(validateSettings(d)).toEqual({})
    const bad = structuredClone(d)
    bad.cron = '  '
    bad.timezone = 'Mars/Olympus'
    bad.validation = { max_attempted: 0, max_valid_discovered: 2.5, interval_seconds: -1 }
    bad.files = { extensions: ['.mkv'], min_bytes: 10, max_bytes: 5 }
    bad.space = { enabled: true, min_free_bytes: -1 }
    bad.cleanup.inactive_days = 4000
    expect(validateSettings(bad)).toEqual({
      schedule: '定时要填 Cron 表达式；时区要用 IANA 名字，例如 Asia/Shanghai',
      search: '验链次数要填正整数，间隔要填不小于 0 的秒数（空着按全局）',
      files: '最小文件不能比最大文件还大',
      space: '最小剩余空间不能是负数',
      cleanup: '自动删除的天数填 1～3650（空着是不自动删除）',
    })
    const integer = structuredClone(d)
    integer.cleanup.inactive_days = 7.5
    expect(validateSettings(integer).cleanup).toBeDefined()
    const zone = structuredClone(d)
    zone.timezone = 'Mars/Olympus'
    expect(validateSettings(zone).schedule).toBeDefined()
    zone.timezone = 'UTC'
    expect(validateSettings(zone)).toEqual({})
  })

  it('恢复默认：后端的默认值（没有默认目录、不按账号清理、验链按全局）', () => {
    const d = defaultDraft()
    expect(d.target).toBeNull()
    expect([d.cron, d.timezone]).toEqual(['0 */6 * * *', 'Asia/Shanghai'])
    expect(d.search_sources).toBeNull()
    expect(d.enable_rapid).toBe(false)
    expect(d.quality).toEqual({
      min_resolution: null,
      excluded_keywords: [],
      preferred_hdr: [],
      preferred_video_codecs: [],
      legacy_scoring: null,
    })
    expect(d.cleanup).toEqual({
      archive_cloud: false,
      archive_strm: false,
      mode: 'global',
      accounts: {},
      upgrade_cloud: false,
      upgrade_strm: false,
      upgrade_accounts: {},
      inactive_days: null,
    })
    expect([d.season_directory_format, d.year_strategy]).toEqual([
      'season_padded',
      'first_air_date',
    ])
  })

  it('后端 422 的字段路径对到分区；字段写中文名', () => {
    expect(sectionOfPath('subscription_defaults.validation_budget.max_attempted')).toBe('search')
    expect(sectionOfPath('subscription_defaults.file_filter.extensions.0')).toBe('files')
    expect(sectionOfPath('subscription_defaults.cleanup.inactive_days')).toBe('cleanup')
    expect(sectionOfPath('subscription_defaults.cleanup.upgrade_accounts')).toBe('quality')
    expect(sectionOfPath('organization.season_directory_format')).toBe('organize')
    expect(sectionOfPath('cron')).toBe('schedule')
    expect(sectionOfPath('subscription_defaults.target.root_id')).toBe('target')
    expect(sectionOfPath('something_else')).toBe('other')
    expect(fieldLabel(['subscription_defaults', 'cleanup', 'accounts'])).toBe('按账号删除文件')
    expect(fieldLabel(['cron'])).toBe('默认定时')
    expect(fieldLabel(['subscription_defaults', 'validation_budget', 'interval_seconds'])).toBe(
      '验链间隔',
    )
  })
})
