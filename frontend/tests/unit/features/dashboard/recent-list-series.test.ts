import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RecentList from '@/features/dashboard/components/RecentList.vue'

describe('RecentList series cards', () => {
  it('shows one series card with its aggregated episode range', () => {
    const wrapper = mount(RecentList, {
      props: {
        items: [
          {
            id: 'series-1',
            media_type: 'episode',
            display_title: '凡人修仙传',
            episode_label: 'S01E181-S01E182',
            episode_count: 2,
            display_meta_line: '2026-07-11',
            poster_url: '/poster.jpg',
          },
        ],
      },
    })

    expect(wrapper.findAll('.poster-card')).toHaveLength(1)
    expect(wrapper.get('.poster-name').text()).toBe('凡人修仙传')
    expect(wrapper.get('[data-test="episode-label"]').text()).toBe('S01E181-S01E182')
    expect(wrapper.get('.poster-name').attributes('title')).toBe('凡人修仙传')
  })
})
