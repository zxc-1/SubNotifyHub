import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import SubscriptionHero from '@/features/subscriptions/components/SubscriptionHero.vue'
import { makeMovieSubscription, makeSubscription } from '../../../fixtures/media/subscriptions'

const NOW = Date.parse('2026-12-04T12:00:00Z')

describe('订阅详情的顶部', () => {
  it('名称、原名、类型、TMDB 链接、来源、状态、进度、下次和上次运行、存到哪、搜索来源', () => {
    const w = mount(SubscriptionHero, {
      props: {
        sub: makeSubscription({
          display_name: '老白',
          created_origin: 'hotlist',
          excluded_sources: [{ source_id: 're0', reason: 'SEARCH_AUTH_REQUIRED' }],
        }),
        now: NOW,
        bindingLabel: '115 · 主号',
      },
      slots: { actions: '<button data-test="slot-action">立即运行</button>' },
    })
    expect(w.find('h1').text()).toBe('老白')
    expect(w.find('[data-test="original"]').text()).toBe('绝命毒师')
    const tmdb = w.find('a[data-test="tmdb"]')
    expect(tmdb.attributes('href')).toBe('https://www.themoviedb.org/tv/1396')
    expect(tmdb.attributes('rel')).toContain('noreferrer')
    expect(w.find('[data-test="origin"]').text()).toBe('来自榜单')
    expect(w.find('[data-test="status"]').text()).toBe('启用中')
    expect(w.find('[data-test="progress"]').text()).toContain('40 / 62 集')
    expect(w.find('[data-test="progress"]').text()).toContain('STRM 38')
    expect(w.find('[data-test="progress"]').text()).toContain('1 集待核实')
    expect(w.find('[data-fact="next"]').text()).toContain('4 小时后')
    expect(w.find('[data-fact="last"]').text()).toContain('有更新 · 2 小时前')
    expect(w.find('[data-fact="target"]').text()).toContain('115 · 主号')
    expect(w.find('[data-fact="target"]').text()).toContain('2345')
    expect(w.find('[data-fact="sources"]').text()).toContain('TG 公开频道、盘搜')
    expect(w.find('[data-fact="sources"]').text()).toContain('HDHive：要先登录')
    expect(w.find('[data-test="slot-action"]').exists()).toBe(true)
  })

  it('最新一轮还没结束：显示任务状态，点「查看这一轮」打开任务详情；没有可用来源时提醒', async () => {
    const w = mount(SubscriptionHero, {
      props: {
        sub: makeSubscription({
          latest_job_state: 'running',
          latest_job_id: 'job_7',
          effective_sources: [],
          warnings: ['SEARCH_NOT_CONFIGURED'],
        }),
        now: NOW,
        bindingLabel: null,
      },
    })
    expect(w.find('[data-test="live"]').text()).toContain('进行中')
    await w.find('[data-test="open-latest"]').trigger('click')
    expect(w.emitted('openJob')).toEqual([['job_7']])
    expect(w.find('[data-test="warnings"]').text()).toContain('没有可用的搜索来源')
  })

  it('有海报、背景图（#351）时用图，加载失败退回取色底板；有年份写在类型旁边', async () => {
    const w = mount(SubscriptionHero, {
      props: {
        sub: makeSubscription({
          poster_url: '/poster_cache/tmdb/bb.jpg',
          backdrop_url: 'https://image.tmdb.org/t/p/original/bd.jpg',
          year: 2008,
        }),
        now: NOW,
        bindingLabel: null,
      },
    })
    expect(w.find('img[data-test="poster"]').attributes('src')).toBe('/poster_cache/tmdb/bb.jpg')
    expect(w.find('img[data-test="backdrop"]').attributes('src')).toBe(
      'https://image.tmdb.org/t/p/original/bd.jpg',
    )
    expect(w.find('[data-test="year"]').text()).toBe('2008')
    await w.find('img[data-test="poster"]').trigger('error')
    await w.find('img[data-test="backdrop"]').trigger('error')
    expect(w.find('img[data-test="poster"]').exists()).toBe(false)
    expect(w.find('img[data-test="backdrop"]').exists()).toBe(false)
    expect(w.find('.sh-plate').text()).toBe('绝')
    await w.setProps({
      sub: makeSubscription({
        poster_url: '/poster_cache/tmdb/new.jpg',
        backdrop_url: '/poster_cache/tmdb/new-bd.jpg',
      }),
    })
    expect(w.find('img[data-test="poster"]').attributes('src')).toBe('/poster_cache/tmdb/new.jpg')
    expect(w.find('img[data-test="backdrop"]').attributes('src')).toBe(
      '/poster_cache/tmdb/new-bd.jpg',
    )

    const plain = mount(SubscriptionHero, {
      props: { sub: makeSubscription(), now: NOW, bindingLabel: null },
    })
    expect(plain.find('img[data-test="poster"]').exists()).toBe(false)
    expect(plain.find('img[data-test="backdrop"]').exists()).toBe(false)
    expect(plain.find('[data-test="year"]').exists()).toBe(false)
  })

  it('电影写「已保存」；归档的写明不再运行', () => {
    const w = mount(SubscriptionHero, {
      props: {
        sub: makeMovieSubscription({ lifecycle: 'archived' }),
        now: NOW,
        bindingLabel: null,
      },
    })
    expect(w.find('[data-test="progress"]').text()).toContain('已保存')
    expect(w.find('a[data-test="tmdb"]').attributes('href')).toBe(
      'https://www.themoviedb.org/movie/438631',
    )
    expect(w.find('[data-fact="next"]').text()).toContain('已归档，不再运行')
  })
})
