import { describe, expect, it } from 'vitest'
import { mount, RouterLinkStub } from '@vue/test-utils'
import ProgressRing from '@/features/subscriptions/components/ProgressRing.vue'
import SubscriptionCard from '@/features/subscriptions/components/SubscriptionCard.vue'
import { posterHue } from '@/features/subscriptions/subscriptionView'
import type { SubscriptionView } from '@/types/media'
import { makeMovieSubscription, makeSubscription } from '../../../fixtures/media/subscriptions'

const NOW = Date.parse('2026-12-04T12:00:00Z')

function card(props: { sub: SubscriptionView; selectable?: boolean; selected?: boolean }) {
  return mount(SubscriptionCard, {
    props: { now: NOW, ...props },
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
}

describe('ProgressRing', () => {
  it('画出已保存占想要的比例；总集数未知时不画假的百分比', () => {
    const ring = mount(ProgressRing, { props: { ratio: 0.645 } })
    expect(ring.text()).toBe('65%')
    expect(ring.attributes('aria-label')).toBe('进度 65%')
    const unknown = mount(ProgressRing, { props: { ratio: null } })
    expect(unknown.text()).toBe('?')
    expect(unknown.classes()).toContain('is-unknown')
    expect(unknown.attributes('aria-label')).toBe('总集数未知')
  })
})

describe('SubscriptionCard', () => {
  it('写名称、状态、类型、进度（含 STRM 和待核实）、下次和上次运行、来源；整张卡是去详情的链接', () => {
    const w = card({ sub: makeSubscription({ display_name: '老白', created_origin: 'tg' }) })
    const link = w.findComponent(RouterLinkStub)
    expect(link.props('to')).toBe('/admin/subscriptions/sub_1')
    expect(w.find('.sc-title').text()).toBe('老白')
    expect(w.find('[data-test="status"]').text()).toBe('启用中')
    expect(w.find('.sc-meta').text()).toContain('剧集')
    expect(w.find('[data-test="progress"]').text()).toBe('40 / 62 集')
    expect(w.find('[data-test="strm"]').text()).toBe('STRM 38')
    expect(w.find('[data-test="unknown"]').text()).toBe('1 集待核实')
    expect(w.find('[data-test="next-run"]').text()).toBe('下次 4 小时后')
    expect(w.find('[data-test="last-run"]').text()).toBe('上次 有更新 · 2 小时前')
    expect(w.find('[data-test="origin"]').text()).toBe('TG')
  })

  it('没有海报时用按 TMDB ID 取色的底板，写片名的第一个字', () => {
    const w = card({ sub: makeSubscription() })
    const plate = w.find('[data-test="plate"]')
    expect(plate.text()).toBe('绝')
    expect(w.find('.sc-poster').attributes('style')).toContain(`--sc-hue: ${posterHue(1396)}`)
    expect(w.find('[data-test="poster"]').exists()).toBe(false)
  })

  it('有海报（poster_url，#351）时盖在底板上；图加载失败退回底板；有年份写年份', async () => {
    const w = card({
      sub: makeSubscription({ poster_url: '/poster_cache/tmdb/bb.jpg', year: 2008 }),
    })
    const img = w.find('img[data-test="poster"]')
    expect(img.attributes('src')).toBe('/poster_cache/tmdb/bb.jpg')
    expect(img.attributes('alt')).toBe('')
    expect(img.attributes('loading')).toBe('lazy')
    expect(w.find('.sc-poster').classes()).toContain('has-image')
    expect(w.find('.sc-meta').text()).toContain('2008')
    await img.trigger('error')
    expect(w.find('img[data-test="poster"]').exists()).toBe(false)
    expect(w.find('.sc-poster').classes()).not.toContain('has-image')
    expect(w.find('[data-test="plate"]').text()).toBe('绝')
    // 换了海报地址（下一轮运行读到新图）就再试一次
    await w.setProps({ sub: makeSubscription({ poster_url: '/poster_cache/tmdb/new.jpg' }) })
    expect(w.find('img[data-test="poster"]').attributes('src')).toBe('/poster_cache/tmdb/new.jpg')
    // 认不出的地址不用
    const bad = card({ sub: makeSubscription({ poster_url: 'javascript:alert(1)' }) })
    expect(bad.find('img[data-test="poster"]').exists()).toBe(false)
  })

  it('最新一轮还没结束时在海报上显示任务状态；结束了不显示', () => {
    const running = card({ sub: makeSubscription({ latest_job_state: 'running' }) })
    expect(running.find('[data-test="live"]').text()).toContain('进行中')
    const done = card({ sub: makeSubscription() })
    expect(done.find('[data-test="live"]').exists()).toBe(false)
  })

  it('电影只写保存没有；手动建的也标出来；归档的变暗', () => {
    const w = card({ sub: makeMovieSubscription({ lifecycle: 'archived' }) })
    expect(w.find('[data-test="progress"]').text()).toBe('已保存')
    expect(w.find('.sc-meta').text()).toContain('电影')
    expect(w.find('[data-test="status"]').text()).toBe('已归档')
    // 暂停、归档的不写「下次」
    expect(w.find('[data-test="next-run"]').text()).toBe('已归档，不再运行')
    expect(w.find('[data-test="origin"]').text()).toBe('手动')
    expect(w.classes()).toContain('is-archived')
  })

  it('批量模式：整张卡变成勾选按钮，点了发 toggle，不跳详情', async () => {
    const w = card({ sub: makeSubscription(), selectable: true, selected: true })
    expect(w.findComponent(RouterLinkStub).exists()).toBe(false)
    expect(w.element.tagName).toBe('BUTTON')
    expect(w.attributes('aria-pressed')).toBe('true')
    await w.trigger('click')
    expect(w.emitted('toggle')).toEqual([['sub_1']])
  })
})
