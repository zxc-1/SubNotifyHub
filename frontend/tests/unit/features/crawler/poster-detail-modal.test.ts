// tests/unit/features/crawler/poster-detail-modal.test.ts —— 影院式详情弹层
// 覆盖：hero（封面 / 眉标 / 标题 / facts / CTA）、版本选择、预览条与查看器、页脚、安全外链、番号复制。
// 合并了旧 poster-detail-cinematic.test.ts（氛围背景层 / 眉标 / 数据条→facts 行）。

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
      { article_id: '2', score: 86, title: 'SSIS-001 中文字幕 1080p', magnet: 'magnet:?xt=urn:btih:2', reasons: ['subtitle', '1080p'] },
      { article_id: '3', score: 72, title: 'SSIS-001 720p', magnet: 'magnet:?xt=urn:btih:3', reasons: ['720p'] },
    ],
  },
}

const richMeta = {
  status: 'fresh',
  provider: 'javdb',
  releaseDate: '2024-01-15',
  runtime: '120分钟',
  studio: '示例片商',
  rating: 8.5,
} as const

// PosterPreviewVideo 的 flush:'post' watcher / nextTick 会在 teardown 后触发，统一 afterEach unmount。
const mounted: VueWrapper[] = []
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

function mountModal(detail: PosterDetail = sampleDetail, extra: Record<string, unknown> = {}) {
  const w = mount(PosterDetailModal, {
    props: { open: true, loading: false, detail, ...extra },
    global: { stubs: { teleport: true } },
  })
  mounted.push(w)
  return w
}

async function openPicker(wrapper: VueWrapper) {
  await wrapper.get('[data-test="version-toggle"]').trigger('click')
}

describe('PosterDetailModal hero', () => {
  it('显示番号、标题与页脚的入库状态', () => {
    const text = mountModal().text()
    expect(text).toContain('SSIS-001')
    expect(text).toContain('本地采集标题')
    expect(text).toContain('未入库')
  })

  it('眉标同时展示番号与 provider 展示名，保留 data-test 与复制按钮', () => {
    const wrapper = mountModal({ ...sampleDetail, externalMeta: { ...richMeta } })
    const kicker = wrapper.get('.poster-detail-kicker')
    expect(kicker.text()).toContain('SSIS-001')
    expect(kicker.text()).toContain('JavDB')
    expect(wrapper.get('[data-test="poster-detail-number"]').text()).toBe('SSIS-001')
    expect(wrapper.find('[data-test="poster-copy-number"]').exists()).toBe(true)
  })

  // BFF 在未补全时也会带上默认 provider（status=missing 时 provider='javbus'），此时不能写来源
  it('第三方资料未补全 / 失败 / 刷新中时眉标不写 provider；stale 仍是已取到的资料，照常显示', () => {
    for (const status of ['missing', 'failed', 'refreshing']) {
      const kicker = mountModal({ ...sampleDetail, externalMeta: { status, provider: 'javbus' } }).get('.poster-detail-kicker')
      expect(kicker.text()).not.toContain('JavBus')
    }
    const stale = mountModal({ ...sampleDetail, externalMeta: { status: 'stale', provider: 'javbus' } })
    expect(stale.get('.poster-detail-kicker').text()).toContain('JavBus')
  })

  it('番号只出现一次：标题开头重复的番号被剥掉', () => {
    const wrapper = mountModal({ ...sampleDetail, title: 'SSIS-001 中文字幕 1080p' })
    expect(wrapper.get('.poster-detail-title').text()).toBe('中文字幕 1080p')
    expect(wrapper.text().split('SSIS-001').length - 1).toBe(1)
  })

  it('无番号时眉标显示板块，不再用醒目色写「番号未知」，也不提供复制', () => {
    const wrapper = mountModal({ ...sampleDetail, number: '' })
    expect(wrapper.get('.poster-detail-kicker').text()).toContain('高清中文字幕')
    expect(wrapper.text()).not.toContain('番号未知')
    expect(wrapper.find('[data-test="poster-copy-number"]').exists()).toBe(false)
  })

  it('逗号双写番号只显示一个归一后的主番号', () => {
    const num = mountModal({ ...sampleDetail, number: 'HMN-831,HMN-00831' })
      .get('[data-test="poster-detail-number"]')
      .text()
    expect(num).toBe('HMN-831')
  })

  it('点复制写入归一后的主番号', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
    const wrapper = mountModal({ ...sampleDetail, number: 'HMN-831,HMN-00831' })
    await wrapper.get('[data-test="poster-copy-number"]').trigger('click')
    expect(writeText).toHaveBeenCalledWith('HMN-831')
  })

  it('facts 行：★ 评分 · 发行 · 时长，取代旧的评分块与数据条（片商只在资料栏出现一次）', () => {
    const facts = mountModal({ ...sampleDetail, externalMeta: { ...richMeta } }).get('.poster-facts')
    expect(facts.text()).toContain('★ 8.5')
    expect(facts.text()).toContain('2024-01-15')
    expect(facts.text()).toContain('120分钟')
    expect(facts.text()).not.toContain('示例片商')
  })

  it('没有第三方资料时不渲染 facts 行', () => {
    expect(mountModal().find('.poster-facts').exists()).toBe(false)
  })

  it('氛围背景层用本地 cover 代理；无封面时不渲染', () => {
    expect(mountModal().get('.poster-detail-backdrop img').attributes('src')).toBe(sampleDetail.cover)
    expect(mountModal({ ...sampleDetail, cover: '' }).find('.poster-detail-backdrop').exists()).toBe(false)
  })

  // 竖封由后端 cover 代理透明返回（带 provider referer 绕防盗链），前端不直连站外 coverUrl（必 403）。
  it('hero 封面始终走本地 cover 代理，即使有 externalMeta.coverUrl', () => {
    const wrapper = mountModal({
      ...sampleDetail,
      externalMeta: { status: 'fresh', coverUrl: 'https://img.example/portrait.jpg' },
    })
    expect(wrapper.get('.poster-detail-poster img').attributes('src')).toBe(sampleDetail.cover)
  })
})

describe('PosterDetailModal CTA 与投递', () => {
  it('主按钮写明投递目标，按钮下写保存位置', () => {
    const wrapper = mountModal(sampleDetail, { deliverTarget: '115', deliverNote: '保存至 115 · /云下载/NSFW' })
    expect(wrapper.get('button[data-test="poster-deliver"]').text()).toBe('投递到 115')
    expect(wrapper.get('.poster-cta-note').text()).toBe('保存至 115 · /云下载/NSFW')
  })

  it('已投递 / 投递中时不再显示保存位置（按钮已不可点，那行说明没有意义）', () => {
    for (const status of ['delivered', 'queued'] as const) {
      const wrapper = mountModal({ ...sampleDetail, status }, { deliverTarget: '115', deliverNote: '保存至 115 · /x' })
      expect(wrapper.find('.poster-cta-note').exists()).toBe(false)
    }
  })

  it('目标未知时主按钮退回「投递」；失败条目为「重新投递」', () => {
    expect(mountModal().get('button[data-test="poster-deliver"]').text()).toBe('投递')
    expect(
      mountModal({ ...sampleDetail, status: 'failed' }, { deliverTarget: 'CloudDrive2' })
        .get('button[data-test="poster-deliver"]')
        .text(),
    ).toBe('重新投递到 CloudDrive2')
  })

  it('new / failed 可投递；queued / delivered 禁用', () => {
    for (const status of ['new', 'failed'] as const) {
      expect(mountModal({ ...sampleDetail, status }).get('button[data-test="poster-deliver"]').attributes('disabled')).toBeUndefined()
    }
    for (const status of ['queued', 'delivered'] as const) {
      expect(mountModal({ ...sampleDetail, status }).get('button[data-test="poster-deliver"]').attributes('disabled')).toBeDefined()
    }
  })

  it('当前行没有磁力时默认投递评分最佳的候选', async () => {
    const wrapper = mountModal()
    await wrapper.get('button[data-test="poster-deliver"]').trigger('click')
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['1', '2'])
  })

  it('没有磁力的当前行在版本里禁用，点它不改变投递对象', async () => {
    const wrapper = mountModal()
    await openPicker(wrapper)
    expect(wrapper.get('button[data-test="candidate-1"]').attributes('disabled')).toBeDefined()
    await wrapper.get('button[data-test="candidate-1"]').trigger('click')
    await wrapper.get('button[data-test="poster-deliver"]').trigger('click')
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['1', '2'])
  })

  it('投递用户在版本里明确选中的候选', async () => {
    const wrapper = mountModal()
    await openPicker(wrapper)
    await wrapper.get('[data-test="candidate-3"]').trigger('click')
    await wrapper.get('button[data-test="poster-deliver"]').trigger('click')
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['1', '3'])
  })

  it('版本里显示候选评分', async () => {
    const wrapper = mountModal()
    await openPicker(wrapper)
    expect(wrapper.get('[data-test="candidate-picker"]').text()).toContain('86')
  })

  it('只有一个版本时不显示版本按钮', () => {
    const wrapper = mountModal({
      ...sampleDetail,
      rank: {
        groupKey: 'n:ssis-001',
        bestArticleId: '1',
        candidates: [{ article_id: '1', score: 80, title: '自身', magnet: 'magnet:?xt=urn:btih:self', reasons: [] }],
      },
    })
    expect(wrapper.find('[data-test="version-toggle"]').exists()).toBe(false)
    expect(wrapper.get('button[data-test="poster-deliver"]').attributes('disabled')).toBeUndefined()
  })

  it('同标题候选按 article id 保留，不会被去重掉', async () => {
    const wrapper = mountModal({
      ...sampleDetail,
      title: 'SIRO-5646 同款长标题',
      rank: {
        groupKey: 'n:siro-5646',
        bestArticleId: '2',
        candidates: [{ article_id: '2', score: 5, title: 'SIRO-5646 同款长标题', magnet: 'magnet:?xt=urn:btih:2', reasons: ['size'] }],
      },
    })
    await openPicker(wrapper)
    expect(wrapper.find('[data-test="candidate-2"]').exists()).toBe(true)
  })

  it('当前条目及候选都没有磁力时禁用投递并说明原因', () => {
    const wrapper = mountModal({
      ...sampleDetail,
      rank: { groupKey: 'x', bestArticleId: '', candidates: [] },
    })
    expect(wrapper.get('button[data-test="poster-deliver"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.poster-cta-note').text()).toContain('当前条目及同番号候选没有可投递磁力')
  })

  it('原帖是安全外链；javascript: / data: 不渲染成可点链接', () => {
    const link = mountModal().get('a[href="https://example.test/t/1"]')
    expect(link.attributes('target')).toBe('_blank')
    expect(String(link.attributes('rel'))).toContain('noopener')
    const js = mountModal({ ...sampleDetail, link: 'javascript:alert(1)' })
    expect(js.findAll('a').every((a) => a.attributes('href') !== 'javascript:alert(1)')).toBe(true)
    const data = mountModal({ ...sampleDetail, link: 'data:text/html,<x>' })
    expect(data.findAll('a').some((a) => String(a.attributes('href')).startsWith('data:'))).toBe(false)
  })
})

describe('PosterDetailModal 预览条与查看器', () => {
  it('预览条展示 previewUrls（封面已在 hero，不再重复）', () => {
    const srcs = mountModal()
      .findAll('.poster-preview-thumb img')
      .map((i) => i.attributes('src'))
    expect(srcs).toEqual(['https://img.example/1.jpg', 'https://img.example/2.jpg'])
  })

  it('合并 externalMeta.previewUrls 并去重', () => {
    const srcs = mountModal({
      ...sampleDetail,
      previewUrls: ['https://img.example/local.jpg'],
      externalMeta: { status: 'fresh', previewUrls: ['https://img.example/local.jpg', 'https://img.example/external-1.jpg'] },
    })
      .findAll('.poster-preview-thumb img')
      .map((i) => i.attributes('src'))
    expect(srcs).toEqual(['https://img.example/local.jpg', 'https://img.example/external-1.jpg'])
  })

  it('有样片时预览条首格为「样片」，点开在查看器里播放（poster 用本地封面）', async () => {
    const wrapper = mountModal({
      ...sampleDetail,
      externalMeta: { status: 'fresh', sampleVideoUrl: 'https://cdn.example.test/sample.mp4' },
    })
    const first = wrapper.findAll('.poster-preview-thumb')[0]
    expect(first.text()).toContain('样片')
    expect(wrapper.find('video').exists()).toBe(false)
    await first.trigger('click')
    const video = wrapper.get('.poster-gallery-stage video')
    expect(video.attributes('src')).toBe('https://cdn.example.test/sample.mp4')
    expect(video.attributes('poster')).toBe(sampleDetail.cover)
  })

  // 站外预览图常有防盗链（403 / CORP same-origin），加载失败的格子直接移出预览条与查看器，计数同步
  it('加载失败的预览图从预览条和查看器里移除，计数同步', async () => {
    const wrapper = mountModal()
    await wrapper.findAll('.poster-preview-thumb img')[0].trigger('error')
    const srcs = wrapper.findAll('.poster-preview-thumb img').map((i) => i.attributes('src'))
    expect(srcs).toEqual(['https://img.example/2.jpg'])
    expect(wrapper.get('.poster-cap-row').text()).toContain('1 张')
    await wrapper.findAll('.poster-preview-thumb')[0].trigger('click')
    // 查看器：封面 + 剩下的一张
    expect(wrapper.findAll('.poster-gallery-thumb')).toHaveLength(2)
  })

  it('预览图全部加载失败时整个预览区不出现', async () => {
    const wrapper = mountModal()
    for (const img of wrapper.findAll('.poster-preview-thumb img')) await img.trigger('error')
    expect(wrapper.find('.poster-previews').exists()).toBe(false)
  })

  it('换一部片时失败记录清空', async () => {
    const wrapper = mountModal()
    await wrapper.findAll('.poster-preview-thumb img')[0].trigger('error')
    await wrapper.setProps({ detail: { ...sampleDetail, id: '9' } })
    expect(wrapper.findAll('.poster-preview-thumb img')).toHaveLength(2)
  })

  it('没有样片地址时预览条不出现样片格', () => {
    const wrapper = mountModal({ ...sampleDetail, externalMeta: { status: 'missing' } })
    expect(wrapper.text()).not.toContain('样片')
  })

  it('点 hero 封面打开查看器（停在封面），「返回详情」回到详情', async () => {
    const wrapper = mountModal()
    await wrapper.get('.poster-detail-poster').trigger('click')
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(sampleDetail.cover)
    expect(wrapper.find('.poster-detail-hero').exists()).toBe(false)
    await wrapper.get('[data-test="gallery-back"]').trigger('click')
    expect(wrapper.find('.poster-gallery').exists()).toBe(false)
    expect(wrapper.find('.poster-detail-hero').exists()).toBe(true)
  })

  it('查看器里按 Esc 先回到详情，不关闭整个弹层', async () => {
    const wrapper = mountModal()
    await wrapper.findAll('.poster-preview-thumb')[1].trigger('click')
    expect(wrapper.find('.poster-gallery').exists()).toBe(true)
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.poster-gallery').exists()).toBe(false)
    expect(wrapper.emitted('close')).toBeUndefined()
  })
})

describe('PosterDetailModal 页脚与透传', () => {
  it('入库状态只在页脚出现', () => {
    const wrapper = mountModal({ ...sampleDetail, emby: true })
    expect(wrapper.get('[data-test="poster-local-status"]').text()).toContain('已入 Emby')
    expect(wrapper.text().split('已入 Emby').length - 1).toBe(1)
  })

  it('页脚的补全 / 刷新带详情 id 发给页面', async () => {
    const wrapper = mountModal({ ...sampleDetail, externalMeta: { status: 'missing' } })
    await wrapper.get('button[data-test="external-meta-refresh"]').trigger('click')
    expect(wrapper.emitted('refresh')?.[0]).toEqual(['1'])
  })

  it('searchProviders 透传给外部查找链接；显式空数组时不渲染', () => {
    const custom = mountModal(sampleDetail, {
      searchProviders: [{ name: 'CustomSite', url: 'https://custom.test/find/%s' }],
    })
    const link = custom.get('a.poster-search-link')
    expect(link.text()).toContain('CustomSite')
    expect(link.attributes('href')).toBe('https://custom.test/find/' + encodeURIComponent('SSIS-001'))
    expect(mountModal(sampleDetail, { searchProviders: [] }).find('a.poster-search-link').exists()).toBe(false)
  })

  it('点关闭发出 close', async () => {
    const wrapper = mountModal()
    await wrapper.get('button[data-test="poster-close"]').trigger('click')
    expect(wrapper.emitted('close')).toBeTruthy()
  })
})

describe('PosterDetailModal 前后切换与氛围底', () => {
  function press(key: string, init: KeyboardEventInit = {}, target: EventTarget = window) {
    target.dispatchEvent(
      new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...init }),
    )
  }

  it('← → 发 step 事件，到头的方向不发', async () => {
    const wrapper = mountModal(sampleDetail, { canPrev: false, canNext: true })
    press('ArrowLeft')
    press('ArrowRight')
    expect(wrapper.emitted('step')).toEqual([[1]])
  })

  it('上下张按钮可用状态跟 prop 走', async () => {
    const wrapper = mountModal(sampleDetail, { canPrev: false, canNext: true })
    expect(wrapper.get('[data-test="poster-prev"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-test="poster-next"]').trigger('click')
    expect(wrapper.emitted('step')).toEqual([[1]])
  })

  it('弹层没开、查看器打开、输入框聚焦、带修饰键时不切换', async () => {
    const closed = mountModal(sampleDetail, { canPrev: true, canNext: true, open: false })
    press('ArrowRight')
    expect(closed.emitted('step')).toBeUndefined()

    const wrapper = mountModal(sampleDetail, { canPrev: true, canNext: true })
    press('ArrowRight', { metaKey: true })
    const input = document.createElement('input')
    document.body.appendChild(input)
    press('ArrowRight', {}, input)
    input.remove()
    expect(wrapper.emitted('step')).toBeUndefined()

    await wrapper.get('.poster-detail-poster').trigger('click')
    press('ArrowRight')
    expect(wrapper.emitted('step')).toBeUndefined()
  })

  it('关闭后卸掉键盘监听', () => {
    const wrapper = mountModal(sampleDetail, { canPrev: true, canNext: true })
    wrapper.unmount()
    mounted.length = 0
    press('ArrowRight')
    expect(wrapper.emitted('step')).toBeUndefined()
  })

  it('封面加载失败时不留氛围底（否则露出破图图标），换片后重新尝试', async () => {
    const wrapper = mountModal()
    await wrapper.get('.poster-detail-backdrop img').trigger('error')
    expect(wrapper.find('.poster-detail-backdrop').exists()).toBe(false)
    await wrapper.setProps({
      detail: { ...sampleDetail, id: '9', cover: '/admin/crawler/api/posters/9/cover' },
    })
    expect(wrapper.find('.poster-detail-backdrop').exists()).toBe(true)
  })
})

describe('PosterDetailModal 重设计布局', () => {
  function press(key: string) {
    window.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }))
  }

  it('投递、版本、原帖、搜索和入库状态都集中在右侧操作面板', () => {
    const wrapper = mountModal(sampleDetail, { deliverNote: '保存至 115 · /云下载/NSFW' })
    const rail = wrapper.get('.pd-rail')
    expect(rail.find('[data-test="poster-deliver"]').exists()).toBe(true)
    expect(rail.find('.poster-cta-note').exists()).toBe(true)
    expect(rail.find('[data-test="version-toggle"]').exists()).toBe(true)
    expect(rail.find('a.poster-ghost').attributes('href')).toBe(sampleDetail.link)
    expect(rail.find('[data-test="poster-local-status"]').exists()).toBe(true)
    // 简介 / 预览在左栏，不进操作面板
    expect(rail.find('.poster-previews').exists()).toBe(false)
    expect(wrapper.get('.pd-main').find('.poster-previews').exists()).toBe(true)
  })

  it('切换上一张 / 下一张时把弹层的滚动容器拉回顶部', async () => {
    const wrapper = mountModal(sampleDetail, { canPrev: true, canNext: true })
    const body = wrapper.get('.modal-body').element as HTMLElement
    const scrollTo = vi.fn()
    body.scrollTo = scrollTo as unknown as HTMLElement['scrollTo']
    press('ArrowRight')
    expect(wrapper.emitted('step')).toEqual([[1]])
    expect(scrollTo).toHaveBeenCalledWith({ top: 0 })
  })

  it('预览拼贴最多 9 格，多出来的在最后一格标 +N，点它从那一张打开查看器', async () => {
    const urls = Array.from({ length: 12 }, (_, i) => `https://img.example/p${i + 1}.jpg`)
    const wrapper = mountModal({ ...sampleDetail, previewUrls: urls })
    const thumbs = wrapper.findAll('.poster-preview-thumb')
    expect(thumbs).toHaveLength(9)
    expect(thumbs[8].get('.poster-preview-more').text()).toBe('+3')
    expect(wrapper.get('.poster-cap-row').text()).toContain('12 张')
    await thumbs[8].trigger('click')
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe('https://img.example/p9.jpg')
  })

  it('拼贴格位：3 张以上第一格是主图，末行不满时拉宽补齐', () => {
    const layout = (n: number) =>
      mountModal({ ...sampleDetail, previewUrls: Array.from({ length: n }, (_, i) => `https://img.example/q${i}.jpg`) })
        .findAll('.poster-preview-thumb')
        .map((t) => ['feature', 'w3', 'w6'].find((c) => t.classes().includes(c)) ?? '-')
    expect(layout(1)).toEqual(['w6'])
    expect(layout(2)).toEqual(['w3', 'w3'])
    expect(layout(3)).toEqual(['feature', '-', '-'])
    expect(layout(4)).toEqual(['feature', '-', '-', 'w6'])
    expect(layout(5)).toEqual(['feature', '-', '-', 'w3', 'w3'])
    expect(layout(6)).toEqual(['feature', '-', '-', '-', '-', '-'])
  })

  it('预览不超过 9 张时不出现 +N', () => {
    expect(mountModal().find('.poster-preview-more').exists()).toBe(false)
  })

  it('没有封面时舞台仍在（只剩色晕，不画模糊底）', () => {
    const wrapper = mountModal({ ...sampleDetail, cover: '' })
    expect(wrapper.find('.pd-stage').exists()).toBe(true)
    expect(wrapper.find('.poster-detail-backdrop').exists()).toBe(false)
  })

  it('查看器打开时舞台和两栏都收起', async () => {
    const wrapper = mountModal()
    await wrapper.get('.poster-detail-poster').trigger('click')
    expect(wrapper.find('.pd-stage').exists()).toBe(false)
    expect(wrapper.find('.pd-rail').exists()).toBe(false)
  })
})
