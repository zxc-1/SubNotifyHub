import { describe, it, expect } from 'vitest'
import {
  isPhantom,
  diffKeys,
  dirtyByService,
  parseList,
  joinList,
  relativeTime,
  serviceOf,
} from '@/features/config/utils'

describe('isPhantom', () => {
  it('detects phantom values', () => {
    expect(isPhantom('***')).toBe(true)
    expect(isPhantom('__SECRET_UNCHANGED__')).toBe(true)
    expect(isPhantom('abcd****wxyz')).toBe(true)
    expect(isPhantom('********')).toBe(true)
  })
  it('non-phantom strings / non-strings', () => {
    expect(isPhantom('foo')).toBe(false)
    expect(isPhantom('')).toBe(false)
    expect(isPhantom(null)).toBe(false)
    expect(isPhantom(123)).toBe(false)
  })
})

describe('diffKeys', () => {
  it('returns empty when equal', () => {
    expect(diffKeys({ a: 1 }, { a: 1 })).toEqual([])
  })

  it('returns changed keys', () => {
    expect(diffKeys({ a: 1, b: 2 }, { a: 1, b: 3 })).toEqual(['b'])
  })

  it('treats untouched masked sensitive fields as unchanged', () => {
    expect(diffKeys({ settings_emby_api_key: 'abcd****wxyz' }, { settings_emby_api_key: 'abcd****wxyz' })).toEqual([])
    expect(diffKeys({ settings_emby_api_key: 'real_secret' }, { settings_emby_api_key: '****' })).toEqual([])
  })

  it('flags masked sensitive fields when user enters a new value or clears it', () => {
    expect(diffKeys({ settings_emby_api_key: 'abcd****wxyz' }, { settings_emby_api_key: 'new_secret' })).toEqual([
      'settings_emby_api_key',
    ])
    expect(diffKeys({ settings_emby_api_key: 'abcd****wxyz' }, { settings_emby_api_key: '' })).toEqual([
      'settings_emby_api_key',
    ])
  })

  it('flags masked sensitive fields when the visible masked text itself was edited', () => {
    expect(
      diffKeys(
        { settings_emby_api_key: 'abcd****wxyz' },
        { settings_emby_api_key: 'abcd****wxyz1' },
      ),
    ).toEqual(['settings_emby_api_key'])
    expect(diffKeys({ settings_emby_api_key: 'abcd****wxyz' }, { settings_emby_api_key: '****' })).toEqual([
      'settings_emby_api_key',
    ])
  })

  it('flags phantom ↔ null as changed', () => {
    expect(diffKeys({ token: null }, { token: '***' })).toEqual(['token'])
  })

  it('treats equal arrays as same', () => {
    expect(diffKeys({ ips: ['1', '2'] }, { ips: ['1', '2'] })).toEqual([])
    expect(diffKeys({ ips: ['1', '2'] }, { ips: ['1', '3'] })).toEqual(['ips'])
  })

  it('captures added / removed keys', () => {
    expect(diffKeys({ a: 1 }, { a: 1, b: 2 })).toEqual(['b'])
    expect(diffKeys({ a: 1, b: 2 }, { a: 1 })).toEqual(['b'])
  })
})

describe('serviceOf', () => {
  it('maps known field ids to service', () => {
    expect(serviceOf('settings_emby_base_url')).toBe('emby')
    expect(serviceOf('telegram_bot_token')).toBe('telegram')
    expect(serviceOf('cloud115_cookie')).toBe('cloud115')
    expect(serviceOf('hdhive_checkin_enabled')).toBe('hdhive')
    expect(serviceOf('forward_token')).toBe('forward')
  })

  it('returns null for unknown ids', () => {
    expect(serviceOf('unknown_field')).toBeNull()
  })
})

describe('dirtyByService', () => {
  it('groups by service via FIELD_REGISTRY', () => {
    const m = dirtyByService(
      { settings_emby_base_url: 'a', telegram_bot_token: 'x' },
      { settings_emby_base_url: 'b', telegram_bot_token: 'y' },
    )
    expect(m.get('emby')).toBe(1)
    expect(m.get('telegram')).toBe(1)
  })

  it('skips unknown field ids', () => {
    const m = dirtyByService({ random: 1 }, { random: 2 })
    expect(m.size).toBe(0)
  })
})

describe('parseList / joinList', () => {
  it('parses comma + whitespace separated', () => {
    expect(parseList('foo, bar, baz')).toEqual(['foo', 'bar', 'baz'])
    expect(parseList('foo bar baz')).toEqual(['foo', 'bar', 'baz'])
    expect(parseList('')).toEqual([])
  })
  it('joins back with ", "', () => {
    expect(joinList(['a', 'b'])).toBe('a, b')
    expect(joinList(undefined)).toBe('')
  })
})

describe('relativeTime', () => {
  it('falls back for null', () => {
    expect(relativeTime(null)).toBe('从未')
    expect(relativeTime(undefined)).toBe('从未')
  })

  it('formats seconds / minutes / hours', () => {
    const now = Date.now()
    expect(relativeTime(now - 10_000)).toBe('刚刚')
    expect(relativeTime(now - 2 * 60_000)).toMatch(/分钟前/)
    expect(relativeTime(now - 5 * 3_600_000)).toMatch(/小时前/)
  })

  it('handles second-precision timestamps (<1e12)', () => {
    const tsSec = Math.floor(Date.now() / 1000) - 60
    expect(relativeTime(tsSec)).toMatch(/分钟前|刚刚/)
  })
})
