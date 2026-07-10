// tests/unit/features/crawler/poster-meta-layout.test.ts —— 右列分层锁定（修正方案 Task B）
// 覆盖：影片元数据 <dl> 只含影片信息；本地状态行合并 Emby/来源/板块/采集时间；
// 分层顺序 元数据 → 本地状态行 → 第三方来源行 → 外部搜索。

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

describe('PosterMetaList layout (Task B)', () => {
  it('右列资料行只含影片元数据，不含来源/板块/TID/采集时间/番号', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          externalMeta: { status: 'fresh', provider: 'javdb', studio: '示例片商', actors: ['演员A'] },
        },
      },
    })
    const rows = wrapper.get('.poster-meta-rows').text()
    // 影片元数据（长尾）留在 <dl>
    expect(rows).toContain('片商')
    // 演员改以 chip 呈现（电影级详情页），不再是 dl 行
    expect(rows).not.toContain('演员')
    expect(wrapper.findAll('.poster-actor-chip').map((c) => c.text())).toContain('演员A')
    // 本地/运维字段移出 <dl>
    expect(rows).not.toContain('番号')
    expect(rows).not.toContain('来源')
    expect(rows).not.toContain('板块')
    expect(rows).not.toContain('TID')
    expect(rows).not.toContain('采集时间')
  })

  it('右列资料行不再重复标题（顶部大标题已完整展示）', () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail, title: 'SIRO-5646 超长本地采集标题重复检测' } },
    })
    const rows = wrapper.get('.poster-meta-rows')
    // <dl> 不再出现"标题"键；标题只在顶部大标题（PosterDetailModal）出现。
    expect(rows.text()).not.toContain('标题')
    expect(rows.text()).not.toContain('SIRO-5646 超长本地采集标题重复检测')
  })

  it('右列不再出现 .poster-meta-number 徽章', () => {
    const wrapper = mount(PosterMetaList, { props: { detail: sampleDetail } })
    expect(wrapper.findAll('.poster-meta-number')).toHaveLength(0)
  })

  it('本地状态行合并展示 Emby / 来源 / 板块 / 采集时间', () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail, source: 'sht', section: '高清中文字幕', emby: true } },
    })
    const status = wrapper.get('[data-test="poster-local-status"]').text()
    expect(status).toContain('已入 Emby')
    expect(status).toContain('高清中文字幕')
  })

  it('分层顺序：影片元数据 → 本地状态行 → 第三方来源行 → 外部搜索', () => {
    const wrapper = mount(PosterMetaList, {
      props: { detail: { ...sampleDetail, externalMeta: { status: 'fresh', provider: 'javdb' } } },
    })
    const html = wrapper.html()
    const iMeta = html.indexOf('poster-meta-rows')
    const iLocal = html.indexOf('poster-local-status')
    const iExt = html.indexOf('data-test="external-meta"')
    const iSearch = html.indexOf('poster-search-links')
    expect(iMeta).toBeGreaterThan(-1)
    expect(iLocal).toBeGreaterThan(iMeta)
    expect(iExt).toBeGreaterThan(iLocal)
    expect(iSearch).toBeGreaterThan(iExt)
  })
})
