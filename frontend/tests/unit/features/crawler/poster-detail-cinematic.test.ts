// tests/unit/features/crawler/poster-detail-cinematic.test.ts —— 电影级氛围详情页
// 覆盖：封面氛围背景层、番号眉标(含 provider)、核心数据条(评分/发行/时长/演员数)、
// 标签/演员 chip 化、简介独立块、长尾字段仍在 dl。纯 CSS(模糊/投影/辉光)不在此断言。

import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'

import PosterDetailModal from '@/features/crawler/components/PosterDetailModal.vue'
import PosterMetaList from '@/features/crawler/components/PosterMetaList.vue'
import type { PosterDetail } from '@/features/crawler/api'

const richDetail: PosterDetail = {
  id: '1',
  tid: '1031190',
  title: '本地采集标题',
  cover: '/admin/crawler/api/posters/1/cover',
  source: 'sht',
  section: '高清中文字幕',
  link: 'https://example.test/t/1',
  status: 'new',
  ts: 1_780_000_000_000,
  tags: ['中文字幕'],
  number: 'SSIS-001',
  emby: false,
  externalMeta: {
    status: 'fresh',
    provider: 'javdb',
    releaseDate: '2024-01-15',
    runtime: '120分钟',
    director: '示例导演',
    studio: '示例片商',
    series: '示例系列',
    actors: ['演员A', '演员B', '演员C'],
    tags: ['巨乳', '单体作品'],
    rating: 8.5,
    summary: '这是一段第三方补全的简介文本。',
  },
}

const minimalDetail: PosterDetail = {
  id: '2',
  title: '仅本地',
  cover: '/admin/crawler/api/posters/2/cover',
  source: 'sht',
  ts: 1_780_000_000_000,
  number: 'X-1',
  emby: false,
}

const mounted: VueWrapper[] = []
function track<T extends VueWrapper>(w: T): T {
  mounted.push(w)
  return w
}
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

function mountMeta(detail: PosterDetail = richDetail) {
  return track(mount(PosterMetaList, { props: { detail } }))
}
function mountModal(detail: PosterDetail = richDetail) {
  return track(
    mount(PosterDetailModal, {
      props: { open: true, loading: false, detail },
      global: { stubs: { teleport: true } },
    }),
  )
}

describe('cinematic detail — 氛围背景层', () => {
  it('渲染封面氛围背景层，src 指向本地 cover 代理', () => {
    const img = mountModal().get('.poster-detail-backdrop img')
    expect(img.attributes('src')).toBe(richDetail.cover)
  })

  it('无封面时不渲染氛围背景层', () => {
    const wrapper = mountModal({ ...richDetail, cover: '' })
    expect(wrapper.find('.poster-detail-backdrop').exists()).toBe(false)
  })
})

describe('cinematic detail — 番号眉标', () => {
  it('眉标同时展示番号与 provider 展示名', () => {
    const kicker = mountModal().get('.poster-detail-kicker')
    expect(kicker.text()).toContain('SSIS-001')
    expect(kicker.text()).toContain('JavDB')
  })

  it('保留番号 data-test 钩子与复制按钮', () => {
    const wrapper = mountModal()
    expect(wrapper.get('[data-test="poster-detail-number"]').text()).toContain('SSIS-001')
    expect(wrapper.find('[data-test="poster-copy-number"]').exists()).toBe(true)
  })
})

describe('cinematic detail — 核心数据条', () => {
  it('数据条展示发行/时长/演员三项（评分归独立徽章，不在条内）', () => {
    const band = mountMeta().get('.poster-stat-band')
    const labels = band.findAll('.poster-stat-label').map((e) => e.text())
    expect(labels).toContain('发行')
    expect(labels).toContain('时长')
    expect(labels).toContain('演员')
    expect(labels).not.toContain('评分')
    expect(band.text()).toContain('2024')
    expect(band.text()).toContain('120分钟')
  })

  it('演员数取 actors 长度', () => {
    const band = mountMeta().get('.poster-stat-band')
    const actorStat = band
      .findAll('.poster-stat')
      .find((s) => s.get('.poster-stat-label').text() === '演员')
    expect(actorStat?.get('.poster-stat-value').text()).toBe('3')
  })

  it('评分渲染为独立 accent 徽章（★ + 数值）', () => {
    const badge = mountMeta().get('.poster-rating-badge')
    expect(badge.text()).toContain('8.5')
    expect(badge.text()).toContain('★')
  })

  it('无评分时不渲染评分徽章', () => {
    const wrapper = mountMeta({
      ...richDetail,
      externalMeta: { ...richDetail.externalMeta, status: 'fresh', rating: undefined },
    })
    expect(wrapper.find('.poster-rating-badge').exists()).toBe(false)
  })

  it('无第三方元数据时不渲染数据条', () => {
    expect(mountMeta(minimalDetail).find('.poster-stat-band').exists()).toBe(false)
  })
})

describe('cinematic detail — 标签/演员 chip 化', () => {
  it('标签渲染为 chip（本地+第三方合并去重）', () => {
    const labels = mountMeta()
      .findAll('.poster-tag-chip')
      .map((c) => c.text())
    expect(labels).toContain('中文字幕')
    expect(labels).toContain('巨乳')
    expect(labels).toContain('单体作品')
  })

  it('演员渲染为 chip', () => {
    const chips = mountMeta().findAll('.poster-actor-chip')
    expect(chips.map((c) => c.text())).toEqual(['演员A', '演员B', '演员C'])
  })
})

describe('cinematic detail — 简介独立块', () => {
  it('简介渲染为独立段落，不在 dl 行', () => {
    const wrapper = mountMeta()
    expect(wrapper.get('.poster-summary').text()).toContain('这是一段第三方补全的简介文本。')
    const rows = wrapper.get('.poster-meta-rows').text()
    expect(rows).not.toContain('评分')
    expect(rows).not.toContain('标签')
    expect(rows).not.toContain('演员')
    expect(rows).not.toContain('简介')
  })

  it('长尾字段（导演/片商/系列）仍在 dl 行', () => {
    const rows = mountMeta().get('.poster-meta-rows').text()
    expect(rows).toContain('导演')
    expect(rows).toContain('片商')
    expect(rows).toContain('系列')
  })
})
