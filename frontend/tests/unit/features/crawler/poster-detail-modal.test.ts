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

  // ---- P1-A 样片预览 ----

  it('renders a sample video when externalMeta.sampleVideoUrl is present', () => {
    const wrapper = mountModal({
      ...sampleDetail,
      externalMeta: { status: 'fresh', sampleVideoUrl: 'https://cdn.example.test/sample.mp4' },
    })
    const video = wrapper.get('video')
    expect(video.attributes('src')).toBe('https://cdn.example.test/sample.mp4')
    expect(video.attributes('poster')).toBe(sampleDetail.cover)
  })

  it('does not render a sample video without sampleVideoUrl', () => {
    const wrapper = mountModal({ ...sampleDetail, externalMeta: { status: 'missing' } })
    expect(wrapper.find('video').exists()).toBe(false)
  })

  it('keeps the original link when a sample video is present', () => {
    const wrapper = mountModal({
      ...sampleDetail,
      externalMeta: { status: 'fresh', sampleVideoUrl: 'https://cdn.example.test/sample.mp4' },
    })
    expect(wrapper.find('a[href="https://example.test/t/1"]').exists()).toBe(true)
  })

  it('keeps the deliver button when a sample video is present', () => {
    const wrapper = mountModal({
      ...sampleDetail,
      externalMeta: { status: 'fresh', sampleVideoUrl: 'https://cdn.example.test/sample.mp4' },
    })
    expect(wrapper.find('button[data-test="poster-deliver"]').exists()).toBe(true)
  })

  it('does not render a clickable original link for a javascript: url', () => {
    const wrapper = mountModal({ ...sampleDetail, link: 'javascript:alert(1)' })
    expect(wrapper.findAll('a').every((a) => a.attributes('href') !== 'javascript:alert(1)')).toBe(
      true,
    )
  })

  it('does not render a clickable original link for a data: url', () => {
    const wrapper = mountModal({ ...sampleDetail, link: 'data:text/html,<x>' })
    expect(wrapper.findAll('a').some((a) => String(a.attributes('href')).startsWith('data:'))).toBe(
      false,
    )
  })

  it('enables the deliver button for new/failed status', () => {
    for (const status of ['new', 'failed'] as const) {
      const wrapper = mountModal({ ...sampleDetail, status })
      expect(
        wrapper.get('button[data-test="poster-deliver"]').attributes('disabled'),
      ).toBeUndefined()
    }
  })

  it('disables the deliver button for queued/delivered status', () => {
    for (const status of ['queued', 'delivered'] as const) {
      const wrapper = mountModal({ ...sampleDetail, status })
      expect(
        wrapper.get('button[data-test="poster-deliver"]').attributes('disabled'),
      ).toBeDefined()
    }
  })

  // ---- P1-B 搜索 provider 透传 ----

  it('forwards searchProviders down to the search links', () => {
    const wrapper = mount(PosterDetailModal, {
      props: {
        open: true,
        loading: false,
        detail: sampleDetail,
        searchProviders: [{ name: 'CustomSite', url: 'https://custom.test/find/%s' }],
      },
      global: { stubs: { teleport: true } },
    })
    const link = wrapper.get('a.poster-search-chip')
    expect(link.text()).toContain('CustomSite')
    expect(link.attributes('href')).toBe(
      'https://custom.test/find/' + encodeURIComponent('SSIS-001'),
    )
  })

  it('renders no search links when searchProviders is an explicit empty array', () => {
    const wrapper = mount(PosterDetailModal, {
      props: {
        open: true,
        loading: false,
        detail: sampleDetail,
        searchProviders: [],
      },
      global: { stubs: { teleport: true } },
    })
    expect(wrapper.find('a.poster-search-chip').exists()).toBe(false)
  })
})
