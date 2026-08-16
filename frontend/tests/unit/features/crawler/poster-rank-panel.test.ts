// tests/unit/features/crawler/poster-rank-panel.test.ts — interactive delivery candidate picker.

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

describe('PosterMetaList delivery candidate picker', () => {
  it('renders the current article as the selected candidate', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          id: '1',
          rank: {
            groupKey: 'n:ssis-001',
            bestArticleId: '1',
            candidates: [
              {
                article_id: '1',
                score: 80,
                title: '自身',
                magnet: 'magnet:?xt=urn:btih:self',
                reasons: [],
              },
            ],
          },
        },
        selectedArticleId: '1',
      },
    })
    const row = wrapper.get('[data-test="candidate-1"]')
    expect(wrapper.get('[data-test="candidate-picker"]').attributes('role')).toBe('radiogroup')
    expect(row.attributes('role')).toBe('radio')
    expect(row.attributes('aria-checked')).toBe('true')
  })

  it('emits the selected article id when a candidate is clicked', async () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          rank: {
            groupKey: 'n:ssis-001',
            bestArticleId: '2',
            candidates: [
              {
                article_id: '2',
                score: 86,
                title: 'SSIS-001 中文字幕 1080p',
                magnet: 'magnet:?xt=urn:btih:2',
                reasons: ['subtitle'],
              },
            ],
          },
        },
        selectedArticleId: '1',
      },
    })
    await wrapper.get('[data-test="candidate-2"]').trigger('click')
    expect(wrapper.emitted('selectCandidate')?.[0]).toEqual(['2'])
  })

  it('keeps same-title candidates because identity is the article id', () => {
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
              {
                article_id: '2',
                score: 5,
                title: 'SIRO-5646 同款长标题',
                magnet: 'magnet:?xt=urn:btih:2',
                reasons: ['size'],
              },
            ],
          },
        },
        selectedArticleId: '1',
      },
    })
    expect(wrapper.find('[data-test="candidate-2"]').exists()).toBe(true)
  })

  it('disables candidates without a magnet', () => {
    const wrapper = mount(PosterMetaList, {
      props: {
        detail: {
          ...sampleDetail,
          rank: {
            groupKey: 'n:ssis-001',
            bestArticleId: '2',
            candidates: [{ article_id: '2', score: 5, title: 'missing magnet', reasons: [] }],
          },
        },
        selectedArticleId: '1',
      },
    })
    expect(wrapper.get('[data-test="candidate-2"]').attributes('disabled')).toBeDefined()
  })
})
