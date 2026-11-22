// tests/unit/features/crawler/crawler-nav.test.ts —— NSFW 区头：文字 tab（与媒体管理 MediaNav 同形）

import { describe, expect, it } from 'vitest'
import { defineComponent } from 'vue'
import { mount } from '@vue/test-utils'

import CrawlerNav from '@/features/crawler/components/CrawlerNav.vue'

const RouterLinkStub = defineComponent({
  props: { to: { type: [String, Object], required: true } },
  template: '<a :href="String(to)"><slot /></a>',
})

function mountNav(active: 'wall' | 'tasks', title = '海报墙') {
  return mount(CrawlerNav, {
    props: { active, title },
    slots: { actions: '<button data-test="slot-action">刷新</button>' },
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
}

describe('CrawlerNav', () => {
  it('渲染海报墙 / 抓取任务两个 tab，并保留旧的跳转按钮 id 供 e2e 使用', () => {
    const wrapper = mountNav('wall')
    const wall = wrapper.get('#btnGotoWall')
    const tasks = wrapper.get('#btnGotoTasks')
    expect(wall.text()).toBe('海报墙')
    expect(wall.attributes('href')).toBe('/admin/crawler')
    expect(tasks.text()).toBe('抓取任务')
    expect(tasks.attributes('href')).toBe('/admin/crawler/tasks')
  })

  it('当前页 tab 带 on 和 aria-current="page"，另一个没有', () => {
    const wrapper = mountNav('tasks', '抓取任务')
    expect(wrapper.get('#btnGotoTasks').classes()).toContain('on')
    expect(wrapper.get('#btnGotoTasks').attributes('aria-current')).toBe('page')
    expect(wrapper.get('#btnGotoWall').classes()).not.toContain('on')
    expect(wrapper.get('#btnGotoWall').attributes('aria-current')).toBeUndefined()
  })

  it('页面标题作为视觉隐藏的 h1 保留给读屏与路由校验', () => {
    const h1 = mountNav('wall').get('h1')
    expect(h1.text()).toBe('海报墙')
    expect(h1.classes()).toContain('sr-only')
  })

  it('右侧渲染 actions 插槽', () => {
    expect(mountNav('wall').find('[data-test="slot-action"]').exists()).toBe(true)
  })
})
