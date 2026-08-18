// tests/unit/features/crawler/poster-detail-modal.test.ts —— 详情弹层双列影片视图
// 覆盖：预览图画廊、原帖链接、投递动作、番号/Emby、rank 候选、窄屏塌陷。

import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'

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
        magnet: 'magnet:?xt=urn:btih:2',
        reasons: ['subtitle', '1080p'],
      },
      {
        article_id: '3',
        score: 72,
        title: 'SSIS-001 720p',
        magnet: 'magnet:?xt=urn:btih:3',
        reasons: ['720p'],
      },
    ],
  },
}

// 追踪所有挂载的 wrapper，afterEach 统一 unmount：PosterPreviewVideo 的 flush:'post'
// watcher / nextTick 会在测试环境 teardown 后触发，访问已销毁的 document，导致 unhandled error。
const mounted: VueWrapper[] = []

function track<T extends VueWrapper>(wrapper: T): T {
  mounted.push(wrapper)
  return wrapper
}

function mountModal(detail: PosterDetail = sampleDetail) {
  return track(
    mount(PosterDetailModal, {
      props: { open: true, loading: false, detail },
      global: { stubs: { teleport: true } },
    }),
  )
}

afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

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

  it('supplements the preview gallery with externalMeta previewUrls', () => {
    const wrapper = mountModal({
      ...sampleDetail,
      previewUrls: ['https://img.example/local.jpg'],
      externalMeta: {
        status: 'fresh',
        previewUrls: ['https://img.example/local.jpg', 'https://img.example/external-1.jpg'],
      },
    })
    const srcs = wrapper.findAll('img').map((i) => i.attributes('src'))
    expect(srcs).toContain('https://img.example/local.jpg')
    expect(srcs).toContain('https://img.example/external-1.jpg')
  })

  // 封面统一走本地 cover 代理（/posters/{id}/cover）：竖封由后端代理透明返回（认
  // external_metadata_cache 竖封并带 provider referer 绕防盗链）。前端不直连站外 coverUrl，
  // 否则 JavDB 防盗链会 403。故即便 externalMeta.coverUrl 存在，封面 src 仍是代理 URL。
  it('always uses the local cover proxy as the gallery stage cover, even with externalMeta.coverUrl', () => {
    const wrapper = mountModal({
      ...sampleDetail,
      externalMeta: { status: 'fresh', coverUrl: 'https://img.example/portrait.jpg' },
    })
    // 封面进画廊舞台首格：不直连站外 coverUrl，仍是本地代理 URL
    const stageImg = wrapper.get('.poster-gallery-stage img')
    expect(stageImg.attributes('src')).toBe(sampleDetail.cover)
  })

  it('uses the local cover proxy when externalMeta.coverUrl is absent', () => {
    const wrapper = mountModal({ ...sampleDetail, externalMeta: { status: 'missing' } })
    const stageImg = wrapper.get('.poster-gallery-stage img')
    expect(stageImg.attributes('src')).toBe(sampleDetail.cover)
  })

  it('keeps original link with safe target/rel', () => {
    const wrapper = mountModal()
    const link = wrapper.get('a[href="https://example.test/t/1"]')
    expect(link.attributes('target')).toBe('_blank')
    expect(String(link.attributes('rel'))).toContain('noopener')
  })

  it('defaults to the best magnet candidate when the requested row has no magnet', async () => {
    const wrapper = mountModal()
    const btn = wrapper.get('button[data-test="poster-deliver"]')
    await btn.trigger('click')
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['1', '2'])
  })

  it('does not enable delivery or selection for the requested row when it has no magnet', async () => {
    const wrapper = mountModal()
    expect(wrapper.get('button[data-test="candidate-1"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button[data-test="poster-deliver"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('button[data-test="candidate-1"]').trigger('click')
    await wrapper.get('button[data-test="poster-deliver"]').trigger('click')
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['1', '2'])
  })

  it('emits the explicitly selected candidate instead of rank best fallback', async () => {
    const wrapper = mountModal()
    await wrapper.get('[data-test="candidate-3"]').trigger('click')
    await wrapper.get('button[data-test="poster-deliver"]').trigger('click')
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['1', '3'])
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
      expect(wrapper.get('button[data-test="poster-deliver"]').attributes('disabled')).toBeDefined()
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

  // ---- 修正方案 Task A：番号唯一化 + click-to-copy ----

  it('番号只在详情弹层出现一次（顶部身份区），右列不再重复番号徽章', () => {
    const wrapper = mountModal()
    expect(wrapper.get('[data-test="poster-detail-number"]').text()).toContain('SSIS-001')
    // 右列 PosterMetaList 不再有 .poster-meta-number 徽章
    expect(wrapper.findAll('.poster-meta-number')).toHaveLength(0)
    // 右列资料行 <dl> 不再含「番号」行
    expect(wrapper.get('.poster-meta-rows').text()).not.toContain('番号')
  })

  it('Emby 状态只在右列本地状态行出现，顶部身份区不再有 Emby 徽章', () => {
    const wrapper = mountModal()
    expect(wrapper.findAll('.poster-detail-emby')).toHaveLength(0)
    expect(wrapper.get('[data-test="poster-local-status"]').text()).toContain('未入库')
  })

  it('点击番号复制按钮写入剪贴板', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
    const wrapper = mountModal()
    await wrapper.get('[data-test="poster-copy-number"]').trigger('click')
    expect(writeText).toHaveBeenCalledWith('SSIS-001')
  })

  it('番号为空时不渲染复制按钮', () => {
    const wrapper = mountModal({ ...sampleDetail, number: '' })
    expect(wrapper.find('[data-test="poster-copy-number"]').exists()).toBe(false)
  })

  // ---- 番号显示收敛：存量数据仍是逗号双写（HMN-831,HMN-00831），详情页需归一展示 ----

  it('番号眉标对逗号双写做前导零归一，只显示一个干净主番号', () => {
    const wrapper = mountModal({ ...sampleDetail, number: 'HMN-831,HMN-00831' })
    const num = wrapper.get('[data-test="poster-detail-number"]').text()
    expect(num).toContain('HMN-831')
    expect(num).not.toContain('HMN-00831')
    expect(num).not.toContain(',')
  })

  it('复制番号复制的是归一后的主番号（供外部站搜索），不带逗号别名', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
    const wrapper = mountModal({ ...sampleDetail, number: 'HMN-831,HMN-00831' })
    await wrapper.get('[data-test="poster-copy-number"]').trigger('click')
    expect(writeText).toHaveBeenCalledWith('HMN-831')
  })
})
