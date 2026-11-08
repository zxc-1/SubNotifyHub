// 用豆瓣链接订阅：只发后端 /add 读的字段（chat_id / url / filters）。
// 勾选「复制默认规则」时 filters 是默认规则的一份拷贝；不勾或没有默认规则时不发 filters。
// 同一会话已订阅的榜单不能再添加：带 filters 的 upsert 会整份覆盖 filters_json，补抓进度和 Telegram 设的规则都会丢
// （douban_hotlist/store_subscription_ops.py upsert_subscription）。

import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import type { AutoRules, Subscription } from '@/features/hotlist/api'

vi.mock('@/components/Modal.vue', () => ({
  default: {
    props: ['open'],
    template: '<div v-if="open"><slot /><slot name="footer" /></div>',
  },
}))

const { default: AddSubModal } = await import('@/features/hotlist/components/AddSubModal.vue')

const DEFAULTS: AutoRules = { min_rating: 7.5 }
const EXISTING: Subscription = {
  chat_id: 123,
  list_key: 'movie_weekly_best',
  url: 'https://m.douban.com/subject_collection/movie_weekly_best/',
  filters: { backfill_cursor: 40 },
}
const URL = 'https://m.douban.com/subject_collection/movie_showing/'

let wrapper: VueWrapper | null = null
function mountModal(props: { defaultRules?: AutoRules; subs?: Subscription[]; prefChatId?: number } = {}) {
  wrapper = mount(AddSubModal, {
    props: { open: true, prefChatId: 123, defaultRules: DEFAULTS, subs: [EXISTING], ...props },
    attachTo: document.body,
  })
  return wrapper
}
const addBtn = (w: VueWrapper) => w.findAll('button').find((b) => b.text() === '添加')!
const submitted = (w: VueWrapper) => w.emitted('submit')?.at(-1)?.[0] as Record<string, unknown> | undefined

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
})

describe('AddSubModal', () => {
  it('打开时 Chat ID 预填 TG_CHAT_ID；默认勾选复制默认规则，并列出会复制哪些', () => {
    const w = mountModal()
    expect((w.find('#addSubChatId').element as HTMLInputElement).value).toBe('123')
    expect((w.find('#addSubUseDefaultRules').element as HTMLInputElement).checked).toBe(true)
    expect(w.text()).toContain('≥ 7.5')
  })

  it('只发 chat_id / url / filters；filters 是默认规则的拷贝', async () => {
    const w = mountModal()
    await w.find('#addSubUrl').setValue(`  ${URL}  `)
    await addBtn(w).trigger('click')

    expect(submitted(w)).toEqual({ chat_id: 123, url: URL, filters: { auto_rules: { min_rating: 7.5 }, notify_new_items: true } })
  })

  it('不勾复制默认规则时不发 filters', async () => {
    const w = mountModal()
    await w.find('#addSubUseDefaultRules').setValue(false)
    await w.find('#addSubUrl').setValue(URL)
    await addBtn(w).trigger('click')

    expect(submitted(w)).toEqual({ chat_id: 123, url: URL })
  })

  it('还没有默认规则时不能勾选，说明原因', async () => {
    const w = mountModal({ defaultRules: {} })
    const box = w.find('#addSubUseDefaultRules').element as HTMLInputElement
    expect(box.disabled).toBe(true)
    expect(box.checked).toBe(false)
    expect(w.text()).toContain('还没有设置默认规则')

    await w.find('#addSubUrl').setValue(URL)
    await addBtn(w).trigger('click')
    expect(submitted(w)).toEqual({ chat_id: 123, url: URL })
  })

  it('链接为空或格式不对时提示并不提交；榜单 Key 可以直接填', async () => {
    const w = mountModal()
    await addBtn(w).trigger('click')
    expect(w.find('#addSubUrlError').text()).toContain('请输入')
    expect(w.find('#addSubUrl').attributes('aria-invalid')).toBe('true')

    await w.find('#addSubUrl').setValue('not a link')
    await addBtn(w).trigger('click')
    expect(w.find('#addSubUrlError').text()).toContain('http')
    expect(w.emitted('submit')).toBeFalsy()

    await w.find('#addSubUrl').setValue('movie_top250')
    await addBtn(w).trigger('click')
    expect(submitted(w)).toMatchObject({ chat_id: 123, url: 'movie_top250' })
  })

  it('Chat ID 不是数字时提示，不悄悄换成默认会话；群组的负数 ID 可以用', async () => {
    const w = mountModal()
    await w.find('#addSubUrl').setValue(URL)
    await w.find('#addSubChatId').setValue('abc')
    await addBtn(w).trigger('click')
    expect(w.find('#addSubChatIdError').text()).toContain('数字')
    expect(w.emitted('submit')).toBeFalsy()

    await w.find('#addSubChatId').setValue('-1001234567890')
    await addBtn(w).trigger('click')
    expect(submitted(w)).toMatchObject({ chat_id: -1001234567890 })
  })

  it('Chat ID 留空用 TG_CHAT_ID；两者都没有时提示先配置', async () => {
    const w = mountModal()
    await w.find('#addSubChatId').setValue('')
    await w.find('#addSubUrl').setValue(URL)
    await addBtn(w).trigger('click')
    expect(submitted(w)).toMatchObject({ chat_id: 123 })
    w.unmount()

    const none = mountModal({ prefChatId: 0 })
    await none.find('#addSubUrl').setValue(URL)
    await addBtn(none).trigger('click')
    expect(none.find('#addSubChatIdError').text()).toContain('TG_CHAT_ID')
    expect(none.emitted('submit')).toBeFalsy()
  })

  it('同一会话已订阅的榜单（Key 或链接写法不同）不能再添加，指向编辑规则；换个会话可以', async () => {
    const w = mountModal()
    for (const v of ['movie_weekly_best', 'http://m.douban.com/subject_collection/movie_weekly_best', 'https://m.douban.com/subject_collection/movie_weekly_best/?from=share']) {
      await w.find('#addSubUrl').setValue(v)
      await addBtn(w).trigger('click')
      expect(w.find('#addSubUrlError').text()).toContain('已订阅')
      expect(w.find('#addSubUrlError').text()).toContain('编辑规则')
    }
    expect(w.emitted('submit')).toBeFalsy()

    await w.find('#addSubChatId').setValue('456')
    await addBtn(w).trigger('click')
    expect(submitted(w)).toMatchObject({ chat_id: 456 })
  })

  it('说明下次检查时榜单上现有的条目也会按规则建订阅', () => {
    const w = mountModal()
    expect(w.text()).toContain('现有的条目也会按规则建订阅')
  })
})
