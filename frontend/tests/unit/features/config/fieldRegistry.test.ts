import { describe, it, expect } from 'vitest'
import {
  FIELD_REGISTRY,
  fieldsForService,
  flattenConfig,
  normalizeListFields,
  serviceForFieldId,
  unflattenPayload,
  KNOWN_FIELD_IDS,
} from '@/features/config/fieldRegistry'

describe('FIELD_REGISTRY', () => {
  it('covers all 8 services', () => {
    const services = new Set(Object.values(FIELD_REGISTRY).map((m) => m.service))
    expect(services.has('emby')).toBe(true)
    expect(services.has('tmdb')).toBe(true)
    expect(services.has('webhook')).toBe(true)
    expect(services.has('notifier')).toBe(true)
    expect(services.has('telegram')).toBe(true)
    expect(services.has('cloud115')).toBe(true)
    expect(services.has('forward')).toBe(true)
    expect(services.has('hdhive')).toBe(true)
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

describe('fieldsForService', () => {
  it('lists every emby field', () => {
    const ids = fieldsForService('emby').map((f) => f.id)
    expect(ids).toContain('settings_emby_base_url')
    expect(ids).toContain('settings_emby_api_key')
    expect(ids).toContain('settings_emby_wait_image')
    expect(ids).toContain('settings_emby_wait_image_max')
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

  it('flatten skips groups not present', () => {
    const flat = flattenConfig({})
    expect(Object.keys(flat)).toHaveLength(0)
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

describe('KNOWN_FIELD_IDS', () => {
  it('contains all FIELD_REGISTRY ids + extras', () => {
    expect(KNOWN_FIELD_IDS.has('settings_emby_base_url')).toBe(true)
    expect(KNOWN_FIELD_IDS.has('hdhive_accounts')).toBe(true)
    expect(KNOWN_FIELD_IDS.has('hdhive_checkin_next_run_at')).toBe(true)
    expect(KNOWN_FIELD_IDS.has('not_a_field')).toBe(false)
  })
})
