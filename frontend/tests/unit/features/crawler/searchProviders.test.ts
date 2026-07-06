// tests/unit/features/crawler/searchProviders.test.ts — 搜索 provider 校验（P1-B）
// 覆盖 normalizeSearchProviders 的完整规则（镜像后端强校验）+ safeExternalUrl 边界。

import { describe, expect, it } from 'vitest'

import {
  DEFAULT_SEARCH_PROVIDERS,
  normalizeSearchProviders,
  buildSearchUrl,
  safeExternalUrl,
} from '@/features/crawler/searchProviders'

describe('normalizeSearchProviders (P1-B)', () => {
  it('accepts a valid provider list unchanged', () => {
    const input = [{ name: 'JavDB', url: 'https://javdb.com/search?q=%s' }]
    expect(normalizeSearchProviders(input)).toEqual(input)
  })

  it('trims name and url', () => {
    const out = normalizeSearchProviders([{ name: '  JavDB  ', url: '  https://x.test/%s  ' }])
    expect(out).toEqual([{ name: 'JavDB', url: 'https://x.test/%s' }])
  })

  it('rejects empty name', () => {
    expect(normalizeSearchProviders([{ name: '   ', url: 'https://x.test/%s' }])).toEqual([])
  })

  it('rejects name longer than 24 chars', () => {
    const name = 'a'.repeat(25)
    expect(normalizeSearchProviders([{ name, url: 'https://x.test/%s' }])).toEqual([])
  })

  it('accepts name exactly 24 chars', () => {
    const name = 'a'.repeat(24)
    expect(normalizeSearchProviders([{ name, url: 'https://x.test/%s' }])).toHaveLength(1)
  })

  it('rejects url without %s placeholder', () => {
    expect(normalizeSearchProviders([{ name: 'X', url: 'https://x.test/search' }])).toEqual([])
  })

  it('rejects url with more than one %s placeholder', () => {
    expect(normalizeSearchProviders([{ name: 'X', url: 'https://x.test/%s/%s' }])).toEqual([])
  })

  it('rejects non-http(s) protocols', () => {
    expect(normalizeSearchProviders([{ name: 'X', url: 'javascript:alert(%s)' }])).toEqual([])
    expect(normalizeSearchProviders([{ name: 'X', url: 'data:text/html,%s' }])).toEqual([])
    expect(normalizeSearchProviders([{ name: 'X', url: 'file:///etc/%s' }])).toEqual([])
  })

  it('allows http:// as well as https://', () => {
    const out = normalizeSearchProviders([{ name: 'X', url: 'http://x.test/%s' }])
    expect(out).toHaveLength(1)
  })

  it('rejects url longer than 1024 chars', () => {
    const url = 'https://x.test/' + 'a'.repeat(1024) + '%s'
    expect(normalizeSearchProviders([{ name: 'X', url }])).toEqual([])
  })

  it('rejects name or url containing control chars', () => {
    expect(normalizeSearchProviders([{ name: 'A\nB', url: 'https://x.test/%s' }])).toEqual([])
    expect(normalizeSearchProviders([{ name: 'X', url: 'https://x.test/%s\r' }])).toEqual([])
  })

  it('caps the list at 12 providers', () => {
    const many = Array.from({ length: 20 }, (_, i) => ({
      name: `P${i}`,
      url: `https://x.test/${i}/%s`,
    }))
    expect(normalizeSearchProviders(many)).toHaveLength(12)
  })

  it('deduplicates by lowercased name keeping the first occurrence', () => {
    const out = normalizeSearchProviders([
      { name: 'JavDB', url: 'https://first.test/%s' },
      { name: 'javdb', url: 'https://second.test/%s' },
    ])
    expect(out).toEqual([{ name: 'JavDB', url: 'https://first.test/%s' }])
  })

  it('skips invalid entries but keeps valid ones', () => {
    const out = normalizeSearchProviders([
      { name: 'good', url: 'https://x.test/%s' },
      { name: '', url: 'https://bad.test/%s' },
      { name: 'good2', url: 'no-placeholder' },
    ])
    expect(out).toEqual([{ name: 'good', url: 'https://x.test/%s' }])
  })

  it('returns empty array for non-array input', () => {
    expect(normalizeSearchProviders(null)).toEqual([])
    expect(normalizeSearchProviders(undefined)).toEqual([])
    expect(normalizeSearchProviders('nope' as unknown)).toEqual([])
  })

  it('DEFAULT_SEARCH_PROVIDERS itself passes normalization', () => {
    const out = normalizeSearchProviders([...DEFAULT_SEARCH_PROVIDERS])
    expect(out).toHaveLength(DEFAULT_SEARCH_PROVIDERS.length)
  })
})

describe('buildSearchUrl (P1-B)', () => {
  it('replaces the single %s with an encoded term', () => {
    expect(buildSearchUrl('https://x.test/%s', 'SSIS 001')).toBe(
      'https://x.test/' + encodeURIComponent('SSIS 001'),
    )
  })

  it('replaces only the first %s', () => {
    // normalize guarantees single %s upstream; buildSearchUrl still only touches the first.
    expect(buildSearchUrl('https://x.test/%s?dup=%s', 'a')).toBe('https://x.test/a?dup=%s')
  })
})

describe('safeExternalUrl (P1-B)', () => {
  it('allows https urls', () => {
    expect(safeExternalUrl('https://x.test/a')).toBe('https://x.test/a')
  })

  it('allows http urls', () => {
    expect(safeExternalUrl('http://x.test/a')).toBe('http://x.test/a')
  })

  it('rejects javascript: and data: and empty', () => {
    expect(safeExternalUrl('javascript:alert(1)')).toBe('')
    expect(safeExternalUrl('data:text/html,x')).toBe('')
    expect(safeExternalUrl('')).toBe('')
    expect(safeExternalUrl(null)).toBe('')
    expect(safeExternalUrl(undefined)).toBe('')
  })

  it('rejects arbitrary relative paths but allows the BFF crawler prefix', () => {
    expect(safeExternalUrl('/some/other/path')).toBe('')
    expect(safeExternalUrl('/admin/crawler/api/posters/1/cover')).toBe(
      '/admin/crawler/api/posters/1/cover',
    )
  })
})
