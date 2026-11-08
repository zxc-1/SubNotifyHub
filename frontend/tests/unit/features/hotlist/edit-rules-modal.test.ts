// 编辑规则弹窗：「只取前 N 条」改回「全部」时必须显式清掉旧的 top_n。
// 后端 patch 按键合并、值为 null 才删键（douban_hotlist/store_subscription_ops.py）；
// 不发 top_n 时旧值留在库里，还会作为 auto_top_n 的兜底继续截断（douban_hotlist/rules.py）。

import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

vi.mock('@/components/Modal.vue', () => ({
  default: {
    props: ['open'],
    template: '<div v-if="open"><slot /><slot name="footer" /></div>',
  },
}))

const { default: EditRulesModal } = await import('@/features/hotlist/components/EditRulesModal.vue')

const SUB = {
  chat_id: 123,
  list_key: 'movie_weekly_best',
  mode: 'incremental' as const,
  filters: { notify_new_items: true, top_n: 10, auto_rules: { min_rating: 7, auto_top_n: 10 } },
}

async function saveWithTopN(value: string) {
  const wrapper = mount(EditRulesModal, { props: { open: true, sub: SUB, title: '一周口碑电影榜' } })
  await wrapper.find('#editTopN').setValue(value)
  await wrapper.findAll('button').find((b) => b.text() === '保存')!.trigger('click')
  return wrapper.emitted('save')![0][0] as Record<string, unknown>
}

describe('EditRulesModal top_n', () => {
  it('改回「全部」时发 top_n: null，并且不再带 auto_top_n', async () => {
    const patch = await saveWithTopN('')

    expect(patch).toHaveProperty('top_n', null)
    expect(patch.auto_rules).not.toHaveProperty('auto_top_n')
  })

  it('选具体条数时 top_n 与 auto_top_n 同步', async () => {
    const patch = await saveWithTopN('20')

    expect(patch).toHaveProperty('top_n', 20)
    expect(patch.auto_rules).toHaveProperty('auto_top_n', 20)
  })
})
