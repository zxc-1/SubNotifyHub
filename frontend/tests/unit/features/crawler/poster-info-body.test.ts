// tests/unit/features/crawler/poster-info-body.test.ts —— 详情资料两栏：简介 / 演员 / 标签 | 长尾资料
// 由旧 poster-meta-* / poster-detail-cinematic 测试迁移：本地+第三方标签合并、长尾字段只在 dl、不重复番号与本地运维字段。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterInfoBody from '@/features/crawler/components/PosterInfoBody.vue'
import type { PosterDetail } from '@/features/crawler/api'

const base: PosterDetail = {
  id: '1',
  tid: '1031190',
  title: '本地采集标题',
  cover: '/cover.jpg',
  source: 'sht',
  section: '高清中文字幕',
  status: 'new',
  ts: 1_780_000_000_000,
  tags: ['中文字幕'],
  number: 'SSIS-001',
  emby: false,
}

const rich: PosterDetail = {
  ...base,
  externalMeta: {
    status: 'fresh',
    provider: 'javdb',
    director: '示例导演',
    studio: '示例片商',
    label: '发行商A',
    series: '示例系列',
    actors: ['演员A', '演员B', '演员C'],
    tags: ['巨乳', '单体作品', '中文字幕'],
    summary: '这是一段第三方补全的简介文本。',
    providerUrl: 'https://javdb.example/v/abc',
  },
}

function mountBody(detail: PosterDetail) {
  return mount(PosterInfoBody, { props: { detail } })
}

describe('PosterInfoBody', () => {
  it('简介是独立段落', () => {
    expect(mountBody(rich).get('.poster-summary').text()).toBe('这是一段第三方补全的简介文本。')
  })

  it('没有第三方简介时回退到本地 desc', () => {
    expect(mountBody({ ...base, desc: '帖子正文摘要' }).get('.poster-summary').text()).toBe('帖子正文摘要')
  })

  it('演员逐个列出（保留 .poster-actor-chip 钩子）', () => {
    expect(mountBody(rich).findAll('.poster-actor-chip').map((c) => c.text())).toEqual(['演员A', '演员B', '演员C'])
  })

  it('标签：本地在前，第三方补充，去重', () => {
    const tags = mountBody(rich).findAll('.poster-tag-chip').map((c) => c.text())
    expect(tags).toEqual(['中文字幕', '巨乳', '单体作品'])
  })

  it('长尾资料（导演/片商/发行商/系列/资料页）在 dl 里，资料页是安全外链', () => {
    const wrapper = mountBody(rich)
    const rows = wrapper.get('.poster-meta-rows').text()
    for (const k of ['导演', '片商', '发行商', '系列', '资料页']) expect(rows).toContain(k)
    const link = wrapper.get('a[href="https://javdb.example/v/abc"]')
    expect(link.text()).toContain('JavDB')
    expect(link.attributes('target')).toBe('_blank')
    expect(String(link.attributes('rel'))).toContain('noopener')
  })

  it('dl 不重复番号、标题，也不放来源/板块/TID/采集时间等本地字段', () => {
    const rows = mountBody(rich).get('.poster-meta-rows').text()
    for (const k of ['番号', '标题', '来源', '板块', 'TID', '采集时间', '评分', '演员', '标签', '简介']) {
      expect(rows).not.toContain(k)
    }
  })

  it('什么资料都没有时整块不渲染', () => {
    expect(mountBody({ ...base, tags: [] }).find('.poster-info').exists()).toBe(false)
  })
})
