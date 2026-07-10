// tests/unit/features/crawler/poster-meta-external.test.ts — 第三方资料补全展示（Task 8）
// 覆盖：missing/fresh/stale 状态行、番号缺失禁用刷新、补全字段并入右列资料。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterMetaList from '@/features/crawler/components/PosterMetaList.vue'
import type { PosterDetail } from '@/features/crawler/api'

const sampleDetail: PosterDetail = {
  id: '1',
  tid: '1031190',
  title: '本地采集标题',
  cover: '/cover.jpg',
  source: 'sht',
  section: '高清中文字幕',
  status: 'new',
  ts: 1_780_000_000_000,
  number: 'SSIS-001',
  emby: false,
}

describe('PosterMetaList external metadata (Task 8)', () => {
  it('renders missing external metadata with 补全 action when number exists', () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail, externalMeta: { status: 'missing' } } },
    })
    expect(wrapper.text()).toContain('第三方资料未补全')
    expect(wrapper.get('button[data-test="external-meta-refresh"]').text()).toContain('补全')
  })

  it('renders fresh external metadata fields merged into meta list', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: {
            status: 'fresh',
            provider: 'javdb',
            releaseDate: '2024-01-01',
            runtime: '171分鐘',
            director: '导演A',
            studio: '示例片商',
            label: '发行商A',
            series: '系列A',
            actors: ['演员A', '演员B'],
            tags: ['高清'],
            fetchedAt: '2026-07-05T10:00:00Z',
          },
        },
      },
    })
    expect(wrapper.text()).toContain('2024-01-01')
    expect(wrapper.text()).toContain('171分鐘')
    expect(wrapper.text()).toContain('导演A')
    expect(wrapper.text()).toContain('示例片商')
    expect(wrapper.text()).toContain('发行商A')
    expect(wrapper.text()).toContain('系列A')
    expect(wrapper.text()).toContain('演员A')
    expect(wrapper.text()).toContain('JavDB')
  })

  it('merges external tags even when local tags already exist', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          tags: ['BT'],
          externalMeta: {
            status: 'fresh',
            provider: 'javbus',
            tags: ['SM', '連褲襪'],
          },
        },
      },
    })
    expect(wrapper.get('.poster-meta-rows').text()).toContain('BT')
    expect(wrapper.get('.poster-meta-rows').text()).toContain('SM')
    expect(wrapper.get('.poster-meta-rows').text()).toContain('連褲襪')
  })

  it('renders external summary and provider detail link when present', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: {
            status: 'fresh',
            provider: 'javbus',
            summary: '第三方简介内容',
            providerUrl: 'https://www.javbus.com/SSIS-001',
          },
        },
      },
    })
    expect(wrapper.get('.poster-meta-rows').text()).toContain('简介')
    expect(wrapper.get('.poster-meta-rows').text()).toContain('第三方简介内容')
    const link = wrapper.get('a[href="https://www.javbus.com/SSIS-001"]')
    expect(link.text()).toContain('JavBus')
  })

  it('renders avwiki provider as AV-Wiki', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'fresh', provider: 'avwiki' },
        },
      },
    })
    expect(wrapper.text()).toContain('AV-Wiki')
    expect(wrapper.text()).not.toContain('avwiki')
  })

  it('renders fc2 provider as FC2', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'fresh', provider: 'fc2' },
        },
      },
    })
    expect(wrapper.text()).toContain('FC2')
    expect(wrapper.text()).not.toContain('fc2')
  })

  it('renders the source row using the centralized sourceLabel (SHT), not raw sehuatang', () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail, source: 'sehuatang' } },
    })
    // 来源行展示集中 label，不裸显示 canonical id。
    expect(wrapper.text()).toContain('SHT')
    expect(wrapper.text()).not.toContain('sehuatang')
  })

  it('keeps stale cached metadata visible with lastRefreshError', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'stale', provider: 'javdb', studio: '旧片商', lastRefreshError: 'timeout' },
        },
      },
    })
    expect(wrapper.text()).toContain('旧片商')
    expect(wrapper.text()).toContain('timeout')
  })

  it('does not render refresh action when number is missing', () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail, number: '', externalMeta: { status: 'missing' } } },
    })
    expect(wrapper.text()).toContain('未识别番号')
    expect(wrapper.find('button[data-test="external-meta-refresh"]').exists()).toBe(false)
  })

  it('does not render the external metadata row before the backend returns externalMeta', () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail, externalMeta: undefined } },
    })
    expect(wrapper.find('[data-test="external-meta"]').exists()).toBe(false)
  })

  it('emits refresh with detail id when 补全 clicked', async () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail, externalMeta: { status: 'missing' } } },
    })
    await wrapper.get('button[data-test="external-meta-refresh"]').trigger('click')
    expect(wrapper.emitted('refresh')).toBeTruthy()
    expect(wrapper.emitted('refresh')?.[0]).toEqual(['1'])
  })

  it('does not render the external-meta row when externalMeta is absent', () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail } },
    })
    expect(wrapper.find('[data-test="external-meta"]').exists()).toBe(false)
  })

  // ---- P0 状态矩阵：错误码文案友好化（不新增 status 枚举） ----

  it('shows a rate-limited hint while keeping fresh cached metadata visible', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: {
            status: 'fresh',
            provider: 'javdb',
            studio: '缓存片商',
            lastRefreshError: 'rate_limited',
          },
        },
      },
    })
    expect(wrapper.text()).toContain('缓存片商')
    expect(wrapper.text()).toContain('最近刷新被限流，展示的是缓存资料')
    // 主状态行仍为 fresh 来源，刷新按钮仍可点。
    const btn = wrapper.get('button[data-test="external-meta-refresh"]')
    expect(btn.attributes('disabled')).toBeUndefined()
  })

  it('shows a failure-cooldown hint while keeping stale cached metadata visible', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: {
            status: 'stale',
            provider: 'javdb',
            studio: '缓存片商',
            lastRefreshError: 'failure_cooldown',
          },
        },
      },
    })
    expect(wrapper.text()).toContain('最近刷新仍在冷却中，展示的是缓存资料')
  })

  it('maps a rate_limited failure to a friendly retry message with 重试 button', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'failed', errorMessage: 'rate_limited' },
        },
      },
    })
    expect(wrapper.text()).toContain('补全暂被限流，请稍后重试')
    // 原始错误码不直接暴露给用户。
    expect(wrapper.text()).not.toContain('rate_limited')
    const btn = wrapper.get('button[data-test="external-meta-refresh"]')
    expect(btn.text()).toContain('重试')
    expect(btn.attributes('disabled')).toBeUndefined()
  })

  it('maps a provider_blocked failure to a friendly retry message', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'failed', errorMessage: 'provider_blocked' },
        },
      },
    })
    expect(wrapper.text()).toContain('第三方站点暂时拦截，已尝试其它来源')
    expect(wrapper.text()).not.toContain('provider_blocked')
  })

  it('maps a failure_cooldown failure to a friendly retry message', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'failed', errorMessage: 'failure_cooldown' },
        },
      },
    })
    expect(wrapper.text()).toContain('补全仍在冷却中，请稍后重试')
    expect(wrapper.text()).not.toContain('failure_cooldown')
  })

  it('shows a disabled message and disables the button when external meta is off', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'failed', errorMessage: 'external_meta_disabled' },
        },
      },
    })
    expect(wrapper.text()).toContain('第三方资料补全已关闭')
    expect(wrapper.text()).not.toContain('external_meta_disabled')
    const btn = wrapper.get('button[data-test="external-meta-refresh"]')
    expect(btn.attributes('disabled')).toBeDefined()
  })

  it('disables the refresh button while refreshing', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'refreshing', provider: 'javdb' },
        },
      },
    })
    const btn = wrapper.get('button[data-test="external-meta-refresh"]')
    expect(btn.attributes('disabled')).toBeDefined()
  })

  it('shows automatic refresh copy while external metadata is auto refreshing', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'refreshing', provider: 'javdb', refreshSource: 'auto' },
        },
      },
    })

    expect(wrapper.text()).toContain('正在自动补全第三方资料')
  })

  it('keeps manual refresh copy while external metadata is manually refreshing', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'refreshing', provider: 'javdb', refreshSource: 'manual' },
        },
      },
    })

    expect(wrapper.text()).toContain('正在刷新第三方资料')
  })

  it('does not surface disabled hint for fresh status when there is no lastRefreshError', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'fresh', provider: 'javdb', fetchedAt: '2026-07-05T10:00:00Z' },
        },
      },
    })
    expect(wrapper.text()).not.toContain('限流')
    expect(wrapper.text()).not.toContain('冷却')
  })
})
