// tests/unit/features/crawler/poster-detail-footer.test.ts —— 详情页脚：本地状态 + 第三方资料补全状态
// 由旧 poster-meta-external / poster-meta-layout 测试迁移，文案与状态矩阵不变，只是位置挪到页脚。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterDetailFooter from '@/features/crawler/components/PosterDetailFooter.vue'
import type { ExternalMeta, PosterDetail } from '@/features/crawler/api'

const base: PosterDetail = {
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

function mountFoot(over: Partial<PosterDetail> = {}, externalMeta?: ExternalMeta) {
  return mount(PosterDetailFooter, { props: { detail: { ...base, ...over, externalMeta } } })
}

describe('PosterDetailFooter 本地状态', () => {
  it('入库状态 + 来源展示名 + 板块 + TID', () => {
    const status = mountFoot({ source: 'sehuatang' }).get('[data-test="poster-local-status"]').text()
    expect(status).toContain('未入库')
    expect(status).toContain('SHT')
    expect(status).not.toContain('sehuatang')
    expect(status).toContain('高清中文字幕')
    expect(status).toContain('TID 1031190')
  })

  it('已入库显示「已入 Emby」', () => {
    expect(mountFoot({ emby: true }).get('[data-test="poster-local-status"]').text()).toContain('已入 Emby')
  })
})

describe('PosterDetailFooter 第三方资料', () => {
  it('后端还没返回 externalMeta 时不渲染补全状态', () => {
    expect(mountFoot().find('[data-test="external-meta"]').exists()).toBe(false)
  })

  it('missing：提示未补全并提供「补全」', () => {
    const wrapper = mountFoot({}, { status: 'missing' })
    expect(wrapper.text()).toContain('第三方资料未补全')
    expect(wrapper.get('button[data-test="external-meta-refresh"]').text()).toContain('补全')
  })

  it('fresh：显示资料来源展示名，按钮为「刷新」', () => {
    const wrapper = mountFoot({}, { status: 'fresh', provider: 'javdb', fetchedAt: '2026-07-05T10:00:00Z' })
    expect(wrapper.get('[data-test="external-meta"]').text()).toContain('JavDB')
    expect(wrapper.get('button[data-test="external-meta-refresh"]').text()).toContain('刷新')
    expect(wrapper.text()).not.toContain('限流')
  })

  it('provider 展示名：avwiki → AV-Wiki，fc2 → FC2', () => {
    expect(mountFoot({}, { status: 'fresh', provider: 'avwiki' }).text()).toContain('AV-Wiki')
    const fc2 = mountFoot({}, { status: 'fresh', provider: 'fc2' }).text()
    expect(fc2).toContain('FC2')
    expect(fc2).not.toContain('fc2')
  })

  it('stale 且最近刷新失败：保留缓存资料并提示错误', () => {
    expect(mountFoot({}, { status: 'stale', provider: 'javdb', lastRefreshError: 'timeout' }).text()).toContain('timeout')
  })

  it('限流 / 冷却的非阻塞提示用友好文案', () => {
    expect(mountFoot({}, { status: 'fresh', provider: 'javdb', lastRefreshError: 'rate_limited' }).text()).toContain(
      '最近刷新被限流，展示的是缓存资料',
    )
    expect(
      mountFoot({}, { status: 'stale', provider: 'javdb', lastRefreshError: 'failure_cooldown' }).text(),
    ).toContain('最近刷新仍在冷却中，展示的是缓存资料')
  })

  it('failed 的错误码映射为友好文案，原始码不外露，按钮为「重试」', () => {
    const limited = mountFoot({}, { status: 'failed', errorMessage: 'rate_limited' })
    expect(limited.text()).toContain('补全暂被限流，请稍后重试')
    expect(limited.text()).not.toContain('rate_limited')
    expect(limited.get('button[data-test="external-meta-refresh"]').text()).toContain('重试')
    expect(mountFoot({}, { status: 'failed', errorMessage: 'provider_blocked' }).text()).toContain(
      '第三方站点暂时拦截，已尝试其它来源',
    )
    expect(mountFoot({}, { status: 'failed', errorMessage: 'failure_cooldown' }).text()).toContain(
      '补全仍在冷却中，请稍后重试',
    )
  })

  it('补全已关闭：说明原因并禁用按钮', () => {
    const wrapper = mountFoot({}, { status: 'failed', errorMessage: 'external_meta_disabled' })
    expect(wrapper.text()).toContain('第三方资料补全已关闭')
    expect(wrapper.text()).not.toContain('external_meta_disabled')
    expect(wrapper.get('button[data-test="external-meta-refresh"]').attributes('disabled')).toBeDefined()
  })

  it('刷新中禁用按钮；自动 / 手动刷新文案不同', () => {
    const auto = mountFoot({}, { status: 'refreshing', provider: 'javdb', refreshSource: 'auto' })
    expect(auto.get('button[data-test="external-meta-refresh"]').attributes('disabled')).toBeDefined()
    expect(auto.text()).toContain('正在自动补全第三方资料')
    expect(mountFoot({}, { status: 'refreshing', provider: 'javdb', refreshSource: 'manual' }).text()).toContain(
      '正在刷新第三方资料',
    )
  })

  it('没有番号时提示无法补全，不提供刷新入口', () => {
    const wrapper = mountFoot({ number: '' }, { status: 'missing' })
    expect(wrapper.text()).toContain('未识别番号')
    expect(wrapper.find('button[data-test="external-meta-refresh"]').exists()).toBe(false)
  })

  it('点「补全」发出 refresh（带详情 id）', async () => {
    const wrapper = mountFoot({}, { status: 'missing' })
    await wrapper.get('button[data-test="external-meta-refresh"]').trigger('click')
    expect(wrapper.emitted('refresh')?.[0]).toEqual(['1'])
  })
})
