import { describe, it, expect } from 'vitest'
import {
  FIELD_REGISTRY,
  fieldIdFor,
  fieldsForService,
  flattenConfig,
  normalizeListFields,
  serviceForFieldId,
  unflattenPayload,
  KNOWN_FIELD_IDS,
} from '@/features/config/fieldRegistry'

describe('FIELD_REGISTRY', () => {
  it('covers all 9 rail services', () => {
    const services = new Set(Object.values(FIELD_REGISTRY).map((m) => m.service))
    expect(services.has('emby')).toBe(true)
    expect(services.has('tmdb')).toBe(true)
    expect(services.has('webhook')).toBe(true)
    expect(services.has('notifier')).toBe(true)
    expect(services.has('telegram')).toBe(true)
    expect(services.has('cloud115')).toBe(true)
    expect(services.has('rapid')).toBe(true)
    expect(services.has('forward')).toBe(true)
    expect(services.has('hdhive')).toBe(true)
  })

  it('exposes rapid fields as the rapid service but keeps them in the cloud115 group', () => {
    // Rapid 转存在 rail 上独立成页（service=rapid），保存/加载 payload 仍走 cloud115 group，
    // 后端契约不变。group 与 service 解耦是这次拆分的核心不变量，回归时不得破坏。
    const rapidIds = Object.keys(FIELD_REGISTRY).filter((id) => id.startsWith('cloud115_rapid_'))
    expect(rapidIds.sort()).toEqual(
      [
        'cloud115_rapid_batch_max_concurrency',
        'cloud115_rapid_cleanup_batch_size',
        'cloud115_rapid_cleanup_interval_seconds',
        'cloud115_rapid_enabled',
        'cloud115_rapid_spool_max_bytes',
        'cloud115_rapid_spool_min_free_bytes',
        'cloud115_rapid_temp_resource_ttl_seconds',
      ].sort(),
    )
    for (const id of rapidIds) {
      expect(FIELD_REGISTRY[id]?.service).toBe('rapid')
      expect(FIELD_REGISTRY[id]?.group).toBe('cloud115')
    }
    expect(FIELD_REGISTRY['cloud115_rapid_spool_max_bytes']).toMatchObject({
      field: 'rapid_spool_max_bytes',
      type: 'number',
    })
  })

  it('marks sensitive fields', () => {
    expect(FIELD_REGISTRY['settings_emby_api_key']?.sensitive).toBe(true)
    expect(FIELD_REGISTRY['telegram_bot_token']?.sensitive).toBe(true)
    expect(FIELD_REGISTRY['cloud115_cookie']?.sensitive).toBe(true)
    expect(FIELD_REGISTRY['forward_token']?.sensitive).toBe(true)
  })
})

describe('serviceForFieldId', () => {
  it('returns matching service', () => {
    expect(serviceForFieldId('cloud115_dup_window')).toBe('cloud115')
    expect(serviceForFieldId('hdhive_accounts')).toBe('hdhive') // extra field
    expect(serviceForFieldId('hdhive_checkin_next_run_at')).toBe('hdhive') // extra read-only
  })
  it('returns null for unknown', () => {
    expect(serviceForFieldId('no_such_field')).toBeNull()
  })
})

describe('fieldIdFor', () => {
  it('maps a backend (group, field) pair to the flat id', () => {
    // rapid 字段在 rail 上独立，但后端 group 仍是 cloud115
    expect(fieldIdFor('cloud115', 'rapid_enabled')).toBe('cloud115_rapid_enabled')
    expect(fieldIdFor('hdhive', 'checkin_random_window_start')).toBe(
      'hdhive_checkin_random_window_start',
    )
    expect(fieldIdFor('hdhive', 'hdhive_accounts')).toBe('hdhive_accounts')
  })
  it('returns null for unknown pairs', () => {
    expect(fieldIdFor('hdhive', 'no_such_field')).toBeNull()
    expect(fieldIdFor('settings', 'checkin_cron')).toBeNull()
  })
})

describe('fieldsForService', () => {
  it('lists every emby field', () => {
    const ids = fieldsForService('emby').map((f) => f.id)
    expect(ids).toContain('settings_emby_base_url')
    expect(ids).toContain('settings_emby_api_key')
    expect(ids).toContain('settings_emby_wait_image')
    expect(ids).toContain('settings_emby_wait_image_max')
    expect(ids).toContain('settings_emby_wait_image_interval')
  })
})

describe('flattenConfig / unflattenPayload', () => {
  it('flattens nested → flat ids', () => {
    const nested = {
      settings: { emby_base_url: 'http://a', emby_api_key: 'k' },
      telegram: { bot_token: 't', chat_id: '123' },
      cloud115: { cookie: 'c', dup_window: 30 },
      hdhive: { hdhive_accounts: [{ username: 'u' }], checkin_enabled: true },
    }
    const flat = flattenConfig(nested)
    expect(flat['settings_emby_base_url']).toBe('http://a')
    expect(flat['telegram_bot_token']).toBe('t')
    expect(flat['cloud115_dup_window']).toBe(30)
    expect(flat['hdhive_accounts']).toEqual([{ username: 'u' }])
    expect(flat['hdhive_checkin_enabled']).toBe(true)
  })

  it('unflattens flat → nested groups', () => {
    const nested = unflattenPayload({
      settings_emby_base_url: 'x',
      telegram_chat_id: '999',
      hdhive_accounts: [{ username: 'u' }],
    })
    expect(nested['settings']).toEqual({ emby_base_url: 'x' })
    expect(nested['telegram']).toEqual({ chat_id: '999' })
    expect(nested['hdhive']).toEqual({ hdhive_accounts: [{ username: 'u' }] })
  })

  it('skips unknown ids in unflatten', () => {
    const nested = unflattenPayload({ unknown_key: 1, telegram_bot_token: 't' })
    expect(nested['telegram']).toEqual({ bot_token: 't' })
    expect(Object.keys(nested)).toHaveLength(1)
  })

  it('retired OpenList fields are excluded from saving and known fields', () => {
    const retired = {
      cloud115_rapid_openlist_base_url: 'https://old.test',
      cloud115_rapid_openlist_token: 'old',
    }
    expect(
      unflattenPayload({
        ...retired,
        cloud115_rapid_batch_max_concurrency: 4,
        cloud115_cookie: 'c',
      }),
    ).toEqual({ cloud115: { rapid_batch_max_concurrency: 4, cookie: 'c' } })
    for (const id of Object.keys(retired)) {
      expect(FIELD_REGISTRY[id]).toBeUndefined()
      expect(KNOWN_FIELD_IDS.has(id)).toBe(false)
    }
  })

  it('round-trips current batch config unchanged', () => {
    const serverConfig = { cloud115: { rapid_batch_max_concurrency: 4 } }
    const flat = flattenConfig(serverConfig)
    expect(flat['cloud115_rapid_batch_max_concurrency']).toBe(4)
    expect(unflattenPayload(flat)['cloud115']).toEqual(serverConfig.cloud115)
  })

  it('flatten skips groups not present', () => {
    const flat = flattenConfig({})
    expect(Object.keys(flat)).toHaveLength(0)
  })

  it('maps crawler_cd2 group to crawler_cd2_* ids matching the cd2 panel bindings', () => {
    // Cd2Panel.vue 用 id="crawler_cd2_*" 绑定字段；registry key 必须同名，
    // 否则后端 crawler_cd2 段的值 flatten 后落不到面板输入框上（迁移后看似空）。
    const serverConfig = {
      crawler_cd2: {
        enabled: true,
        base_url: 'http://migrated-cd2:19798',
        save_path: '/migrated/movies',
        mode: 'grpc',
        username: 'carol',
        cloud_name: 'freshcloud',
      },
    }
    const flat = flattenConfig(serverConfig)
    expect(flat['crawler_cd2_enabled']).toBe(true)
    expect(flat['crawler_cd2_base_url']).toBe('http://migrated-cd2:19798')
    expect(flat['crawler_cd2_save_path']).toBe('/migrated/movies')
    expect(flat['crawler_cd2_mode']).toBe('grpc')
    expect(flat['crawler_cd2_username']).toBe('carol')
    expect(flat['crawler_cd2_cloud_name']).toBe('freshcloud')
    // 写回也要还原成 crawler_cd2 group。
    expect(unflattenPayload(flat)['crawler_cd2']).toMatchObject(serverConfig.crawler_cd2)
  })
})

describe('normalizeListFields', () => {
  it('splits string → array for list-type fields', () => {
    const flat: Record<string, unknown> = {
      settings_webhook_allowed_ips: '1.2.3.4, 5.6.7.8',
      telegram_allowed_user_ids: '',
    }
    normalizeListFields(flat)
    expect(flat['settings_webhook_allowed_ips']).toEqual(['1.2.3.4', '5.6.7.8'])
    expect(flat['telegram_allowed_user_ids']).toEqual([])
  })

  it('keeps existing arrays as-is', () => {
    const flat: Record<string, unknown> = { telegram_allowed_user_ids: ['a', 'b'] }
    normalizeListFields(flat)
    expect(flat['telegram_allowed_user_ids']).toEqual(['a', 'b'])
  })

  it('does not touch non-list types', () => {
    const flat: Record<string, unknown> = { settings_emby_base_url: 'http://x' }
    normalizeListFields(flat)
    expect(flat['settings_emby_base_url']).toBe('http://x')
  })
})

describe('submit formats follow backend Settings types', () => {
  it('submits notifier_types as a comma-separated string because NOTIFIER_TYPES is str', () => {
    // 提交数组会被 codec 写成字面量 ["telegram"]，严格重载失败后整体回滚。
    expect(unflattenPayload({ notifier_notifier_types: ['telegram', 'dummy'] })).toEqual({
      notifier: { notifier_types: 'telegram,dummy' },
    })
    expect(unflattenPayload({ notifier_notifier_types: [] })).toEqual({
      notifier: { notifier_types: '' },
    })
  })

  it('registers the backend-projected TMDB matching fields; providers stay a string', () => {
    expect(FIELD_REGISTRY['settings_tmdb_safe_early_stop']?.service).toBe('tmdb')
    expect(FIELD_REGISTRY['settings_tmdb_enable_external_id_recall']?.type).toBe('checkbox')
    expect(FIELD_REGISTRY['settings_tmdb_external_id_recall_timeout_sec']?.type).toBe('number')
    const flat = flattenConfig({
      settings: { tmdb_external_id_recall_providers: 'imdb_suggest,douban_suggest' },
    })
    normalizeListFields(flat)
    expect(flat['settings_tmdb_external_id_recall_providers']).toBe('imdb_suggest,douban_suggest')
    expect(
      unflattenPayload({ settings_tmdb_external_id_recall_providers: 'douban_suggest' }),
    ).toEqual({ settings: { tmdb_external_id_recall_providers: 'douban_suggest' } })
  })

  it('registers webhook trusted proxy IPs as a list field of the webhook service', () => {
    const flat = flattenConfig({ settings: { webhook_trusted_proxy_ips: '172.17.0.1' } })
    normalizeListFields(flat)
    expect(flat['settings_webhook_trusted_proxy_ips']).toEqual(['172.17.0.1'])
    expect(serviceForFieldId('settings_webhook_trusted_proxy_ips')).toBe('webhook')
    expect(unflattenPayload({ settings_webhook_trusted_proxy_ips: ['10.0.0.0/8'] })).toEqual({
      settings: { webhook_trusted_proxy_ips: ['10.0.0.0/8'] },
    })
  })
})

describe('KNOWN_FIELD_IDS', () => {
  it('contains all FIELD_REGISTRY ids + extras', () => {
    expect(KNOWN_FIELD_IDS.has('settings_emby_base_url')).toBe(true)
    expect(KNOWN_FIELD_IDS.has('hdhive_accounts')).toBe(true)
    expect(KNOWN_FIELD_IDS.has('hdhive_checkin_next_run_at')).toBe(true)
    expect(KNOWN_FIELD_IDS.has('not_a_field')).toBe(false)
    const removedId = ['cloud115', 'rapid', 'dynamic', 'openlist', 'providers'].join('_')
    expect(KNOWN_FIELD_IDS.has(removedId)).toBe(false)
  })
})
