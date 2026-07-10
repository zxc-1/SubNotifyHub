// tests/unit/features/crawler/poster-card.test.ts — 海报卡番号 + Emby 徽章 + 图片兜底

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterCard from '@/features/crawler/components/PosterCard.vue'
import type { Poster } from '@/features/crawler/api'

const basePoster: Poster = {
  id: '1',
  tid: '103190',
  title: '本地采集标题',
  cover: '/admin/crawler/api/posters/1/cover',
  source: 'sht',
  section: '高清中文字幕',
  status: 'new',
  ts: 1_780_000_000_000,
  number: 'SSIS-001',
  emby: true,
}

describe('PosterCard', () => {
  it('shows the number on the card', () => {
    const wrapper = mount(PosterCard, { props: { poster: basePoster } })
    expect(wrapper.text()).toContain('SSIS-001')
  })

  it('collapses a comma-joined / zero-padded number chip to one clean primary number', () => {
    const wrapper = mount(PosterCard, {
      props: { poster: { ...basePoster, number: 'DASS-914, DASS-00914' } },
    })
    expect(wrapper.get('.chip-number').text()).toBe('DASS-914')
    expect(wrapper.text()).not.toContain('DASS-00914')
  })

  it('shows an Emby badge when emby is true', () => {
    const wrapper = mount(PosterCard, { props: { poster: basePoster } })
    expect(wrapper.text()).toContain('Emby')
  })

  it('does not show Emby badge when emby is false', () => {
    const wrapper = mount(PosterCard, { props: { poster: { ...basePoster, emby: false } } })
    expect(wrapper.text()).not.toContain('Emby')
  })

  it('uses PosterImage (referrerpolicy no-referrer) for the cover', () => {
    const wrapper = mount(PosterCard, { props: { poster: basePoster } })
    expect(wrapper.get('img').attributes('referrerpolicy')).toBe('no-referrer')
  })

  it('renders the canonical source via sourceLabel (SHT, not raw sehuatang)', () => {
    const wrapper = mount(PosterCard, {
      props: { poster: { ...basePoster, source: 'sehuatang' } },
    })
    const overlay = wrapper.get('.poster-info-overlay').text()
    expect(overlay).toContain('SHT')
    expect(overlay).not.toContain('sehuatang')
  })

  it('uses the source label in the accessible aria-label, not the raw id', () => {
    const wrapper = mount(PosterCard, {
      props: { poster: { ...basePoster, source: 'sehuatang' } },
    })
    const aria = wrapper.get('.poster-card').attributes('aria-label')
    expect(aria).toContain('SHT')
    expect(aria).not.toContain('sehuatang')
  })
})
