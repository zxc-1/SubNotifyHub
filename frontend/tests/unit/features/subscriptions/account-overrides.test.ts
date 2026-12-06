import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import AccountOverrides from '@/features/subscriptions/settings/components/AccountOverrides.vue'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'

const accounts = [
  makeCloudAccount({ binding_id: 'b115', name: '主账号' }),
  makeCloudAccount({ binding_id: 'bquark', provider_id: 'quark', name: '夸克' }),
]

function mountIt(modelValue: Record<string, boolean>) {
  return mount(AccountOverrides, {
    props: { accounts, modelValue, on: '删除', off: '保留', fallback: '删云文件、删 STRM' },
  })
}

describe('按账号覆盖', () => {
  it('每个账号一行：跟随全局（写出全局是什么）/ 开 / 关；选了就改字典，选回跟随全局就去掉这个账号', async () => {
    const w = mountIt({ b115: true })
    const rows = w.findAll('[data-account]')
    expect(rows.map((r) => r.attributes('data-account'))).toEqual(['b115', 'bquark'])
    expect(rows[0].text()).toContain('115 · 主账号')
    expect(rows[1].text()).toContain('夸克 · 夸克')
    expect(rows[0].find('[data-choice="on"]').attributes('aria-pressed')).toBe('true')
    expect(rows[1].find('[data-choice="inherit"]').attributes('aria-pressed')).toBe('true')
    expect(rows[1].find('[data-choice="inherit"]').attributes('title')).toBe(
      '跟随全局：删云文件、删 STRM',
    )

    await rows[1].find('[data-choice="off"]').trigger('click')
    expect(w.emitted('update:modelValue')?.at(-1)).toEqual([{ b115: true, bquark: false }])
    await rows[0].find('[data-choice="inherit"]').trigger('click')
    expect(w.emitted('update:modelValue')?.at(-1)).toEqual([{}])
  })

  it('字典里有、账号列表里没有的（账号删了）也列出来，可以去掉', async () => {
    const w = mountIt({ gone_1: false })
    const gone = w.find('[data-account="gone_1"]')
    expect(gone.text()).toContain('账号已不在')
    expect(gone.find('[data-choice="off"]').attributes('aria-pressed')).toBe('true')
    await gone.find('[data-choice="inherit"]').trigger('click')
    expect(w.emitted('update:modelValue')?.at(-1)).toEqual([{}])
  })

  it('没有账号时说明；只读时按钮都不能点', () => {
    const empty = mount(AccountOverrides, {
      props: { accounts: [], modelValue: {}, on: '删除', off: '保留', fallback: '不删' },
    })
    expect(empty.find('[data-test="no-accounts"]').exists()).toBe(true)
    const ro = mount(AccountOverrides, {
      props: {
        accounts,
        modelValue: {},
        on: '删除',
        off: '保留',
        fallback: '不删',
        disabled: true,
      },
    })
    expect(ro.findAll('button').every((b) => b.attributes('disabled') !== undefined)).toBe(true)
  })
})
