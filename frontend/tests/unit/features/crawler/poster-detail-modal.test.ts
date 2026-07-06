// tests/unit/features/crawler/poster-detail-modal.test.ts —— 详情弹层双列影片视图
// 覆盖：预览图画廊、原帖链接、投递动作、番号/Emby、rank 候选、窄屏塌陷。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterDetailModal from '@/features/crawler/components/PosterDetailModal.vue'
import type { PosterDetail } from '@/features/crawler/api'

const sampleDetail: PosterDetail = {
  id: '1',
  tid: '1031190',
  title: '本地采集标题',
  cover: '/admin/crawler/api/posters/1/cover',
  source: 'sht',
  section: '高清中文字幕',
  link: 'https://example.test/t/1',
  status: 'new',
  ts: 1_780_000_000_000,
  desc: '本地摘要',
  tags: ['中文字幕'],
  number: 'SSIS-001',
  emby: false,
  previewUrls: ['https://img.example/1.jpg', 'https://img.example/2.jpg'],
  rank: {
    groupKey: 'n:ssis-001',
    bestArticleId: '2',
    candidates: [
      {
        article_id: '2',
        score: 86,
        title: 'SSIS-001 中文字幕 1080p',
        reasons: ['subtitle', '1080p'],
      },
    ],
  },
}

function mountModal(detail: PosterDetail = sampleDetail) {
  return mount(PosterDetailModal, {
    props: { open: true, loading: false, detail },
    global: { stubs: { teleport: true } },
  })
}

describe('PosterDetailModal', () => {
  it('renders number, title and emby state', () => {
    const wrapper = mountModal()
    expect(wrapper.text()).toContain('SSIS-001')
    expect(wrapper.text()).toContain('本地采集标题')
    expect(wrapper.text()).toContain('未入库')
  })

  it('renders preview gallery images sourced from previewUrls', () => {
    const wrapper = mountModal()
    const imgs = wrapper.findAll('img')
    const srcs = imgs.map((i) => i.attributes('src'))
    expect(srcs).toContain('https://img.example/1.jpg')
    expect(srcs).toContain('https://img.example/2.jpg')
  })

  it('keeps original link with safe target/rel', () => {
    const wrapper = mountModal()
    const link = wrapper.get('a[href="https://example.test/t/1"]')
    expect(link.attributes('target')).toBe('_blank')
    expect(String(link.attributes('rel'))).toContain('noopener')
  })

  it('exposes a deliver action button and emits deliver on click', async () => {
    const wrapper = mountModal()
    const btn = wrapper.get('button[data-test="poster-deliver"]')
    await btn.trigger('click')
    expect(wrapper.emitted('deliver')).toBeTruthy()
  })

  it('emits close when close is requested', async () => {
    const wrapper = mountModal()
    await wrapper.get('button[data-test="poster-close"]').trigger('click')
    expect(wrapper.emitted('close')).toBeTruthy()
  })

  it('renders rank candidate score', () => {
    const wrapper = mountModal()
    expect(wrapper.text()).toContain('86')
  })

  it('shows 番号未知 when number is empty', () => {
    const wrapper = mountModal({ ...sampleDetail, number: '' })
    expect(wrapper.text()).toContain('番号未知')
  })

  it('shows 已入 Emby when emby is true', () => {
    const wrapper = mountModal({ ...sampleDetail, emby: true })
    expect(wrapper.text()).toContain('已入 Emby')
  })

  it('forwards refresh from the meta list up to the page with detail id', async () => {
    const wrapper = mountModal({ ...sampleDetail, externalMeta: { status: 'missing' } })
    await wrapper.get('button[data-test="external-meta-refresh"]').trigger('click')
    expect(wrapper.emitted('refresh')).toBeTruthy()
    expect(wrapper.emitted('refresh')?.[0]).toEqual(['1'])
  })
})
