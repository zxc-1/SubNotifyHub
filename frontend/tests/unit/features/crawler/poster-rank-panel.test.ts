// tests/unit/features/crawler/poster-rank-panel.test.ts — rank 面板收敛（spec:631）
// rank 是"同番号其它候选"的弱提示，排除当前影片自身；过滤后无其它候选则整块不渲染。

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

describe('PosterMetaList rank panel convergence', () => {
  it('排除当前影片自身候选后为空时不渲染 rank 面板', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          id: '1',
          rank: {
            groupKey: 'n:ssis-001',
            bestArticleId: '1',
            candidates: [{ article_id: '1', score: 80, title: '自身', reasons: [] }],
          },
        },
      },
    })
    expect(wrapper.find('.rank-panel').exists()).toBe(false)
  })

  it('存在当前影片以外的候选时渲染 rank 面板，且不含自身候选', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          id: '1',
          rank: {
            groupKey: 'n:ssis-001',
            bestArticleId: '2',
            candidates: [
              { article_id: '1', score: 80, title: '自身候选标题', reasons: [] },
              { article_id: '2', score: 86, title: 'SSIS-001 中文字幕 1080p', reasons: ['subtitle'] },
            ],
          },
        },
      },
    })
    expect(wrapper.find('.rank-panel').exists()).toBe(true)
    const text = wrapper.get('.rank-panel').text()
    expect(text).toContain('86')
    expect(text).not.toContain('自身候选标题')
  })

  it('排除与当前影片同标题的重复候选（同番号重复采集），过滤后为空则不渲染', () => {
    // 真实场景：同番号另一条文章（id 不同）标题与当前完全一致，展示出来像重复 + 投递面板。
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          id: '1',
          title: 'SIRO-5646 同款长标题',
          rank: {
            groupKey: 'n:siro-5646',
            bestArticleId: '2',
            candidates: [
              { article_id: '2', score: 5, title: 'SIRO-5646 同款长标题', reasons: ['size'] },
            ],
          },
        },
      },
    })
    expect(wrapper.find('.rank-panel').exists()).toBe(false)
  })

  it('保留与当前影片标题不同的其它候选', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          id: '1',
          title: 'SIRO-5646 版本A',
          rank: {
            groupKey: 'n:siro-5646',
            bestArticleId: '2',
            candidates: [
              { article_id: '2', score: 86, title: 'SIRO-5646 中文字幕 1080p', reasons: ['subtitle'] },
            ],
          },
        },
      },
    })
    expect(wrapper.find('.rank-panel').exists()).toBe(true)
    expect(wrapper.get('.rank-panel').text()).toContain('86')
  })
})
