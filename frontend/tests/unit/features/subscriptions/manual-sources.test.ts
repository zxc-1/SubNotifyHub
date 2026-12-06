import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import type { WriteIntent } from '@/api/media/request'
import { makeManualSource, makeSubscription } from '../../../fixtures/media/subscriptions'

// 和真 store 一样放在响应式 Map 里：结果未知的写操作留在这里
const intents = reactive(new Map<string, WriteIntent>())
const subs = {
  addSource: vi.fn(),
  patchSource: vi.fn(),
  deleteSource: vi.fn(),
  revalidateSource: vi.fn(),
  intentFor: vi.fn((action: string, id: string) => intents.get(`${action}:${id}`)),
  dismissIntent: vi.fn((action: string, id: string) => void intents.delete(`${action}:${id}`)),
}
const useFakeSubs = defineStore('subscriptions-sources-test', () => ({ ...subs }))
vi.mock('@/features/subscriptions/store', async () => {
  const actual = await vi.importActual<typeof import('@/features/subscriptions/store')>(
    '@/features/subscriptions/store',
  )
  return { ...actual, useSubscriptionsStore: () => useFakeSubs() }
})

const api = { sources: vi.fn() }
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => api }))

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))

const { default: ManualSources } =
  await import('@/features/subscriptions/components/ManualSources.vue')
const { ApiError } = await import('@/api/errors')
const { WriteOutcomeUnknownError, createIntent } = await import('@/api/media/request')

const NOW = Date.parse('2026-12-04T12:00:00Z')
const share = makeManualSource()
const magnet = makeManualSource({
  source_id: 'src_2',
  resource_kind: 'magnet',
  provider_id: null,
  masked_ref: 'magnet …11aa22bb',
  validation_state: 'invalid',
  reason: 'MAGNET_BTIH_REQUIRED',
  enabled: false,
})

function mountSources(props: Record<string, unknown> = {}) {
  return mount(ManualSources, {
    props: { sub: makeSubscription(), reloadKey: 0, readOnly: false, now: NOW, ...props },
  })
}

describe('自选来源', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    intents.clear()
    api.sources.mockResolvedValue({ items: [share, magnet], revision: 3, next_cursor: null })
    confirm.mockResolvedValue(true)
  })

  it('只显示脱敏后的链接；写类型和网盘、核验状态和原因、核验时间和结果多久过期、停用的标出来', async () => {
    const w = mountSources()
    await flushPromises()
    expect(api.sources).toHaveBeenCalledWith('sub_1', expect.any(AbortSignal))
    const first = w.find('[data-source="src_1"]')
    expect(first.text()).toContain('pan115 …9f3c2a1b')
    expect(first.find('[data-test="kind"]').text()).toBe('115 分享')
    expect(first.text()).toContain('有效')
    expect(first.text()).toContain('核验于')
    // next_check_at 是这次结果的过期时间（有效 1 天、其他 5 分钟，search.py 的 _source_recheck），
    // 后端不会到点自己再核验，所以不写「下次核验」
    expect(first.find('[data-test="expires"]').text()).toBe('结果 20 小时后过期')
    expect(first.text()).not.toContain('下次核验')
    const second = w.find('[data-source="src_2"]')
    expect(second.find('[data-test="kind"]').text()).toBe('磁力')
    expect(second.text()).toContain('失效')
    expect(second.text()).toContain('磁力链接缺少 btih')
    expect(second.text()).toContain('已停用')
    expect(w.find('[data-test="sources-note"]').text()).toContain('同一个磁力只记一条')
    // 后端：自选链接排在发现渠道前面，核验算总尝试次数，但不占「有效链接」的名额
    expect(w.find('[data-test="sources-note"]').text()).toContain(
      '算进「最多尝试」，不占「找到几个有效就停」的名额',
    )
  })

  it('结果过了期写「已过期」，不写「马上」；没核验过（停用、改过链接后清空）就不写', async () => {
    api.sources.mockResolvedValue({
      items: [
        share,
        makeManualSource({ source_id: 'src_3', checked_at: null, next_check_at: null }),
      ],
      revision: 3,
      next_cursor: null,
    })
    const w = mountSources({ now: Date.parse('2026-12-05T09:00:00Z') })
    await flushPromises()
    expect(w.find('[data-source="src_1"] [data-test="expires"]').text()).toBe('结果已过期')
    expect(w.find('[data-source="src_1"]').text()).not.toContain('马上')
    expect(w.find('[data-source="src_3"] [data-test="expires"]').exists()).toBe(false)
  })

  it('添加：链接必填、提取码不回显；成功后清空并重读；已经有的提示一下', async () => {
    subs.addSource.mockResolvedValue({
      source: makeManualSource({ source_id: 'src_3', validation_state: 'unchecked' }),
      revision: 4,
    })
    const w = mountSources()
    await flushPromises()
    const add = w.find('[data-action="add-source"]')
    expect(add.attributes('disabled')).toBeDefined()
    const password = w.find('[data-test="source-password"]')
    expect(password.attributes('type')).toBe('password')
    expect(password.attributes('autocomplete')).toBe('off')
    await w.find('[data-test="source-url"]').setValue('  https://115cdn.com/s/abc  ')
    await password.setValue('1234')
    await w.find('[data-test="add-form"]').trigger('submit')
    await flushPromises()
    expect(subs.addSource).toHaveBeenCalledWith(
      expect.objectContaining({ subscription_id: 'sub_1' }),
      {
        url: 'https://115cdn.com/s/abc',
        password: '1234',
      },
    )
    expect(toast.success).toHaveBeenCalledWith('已添加自选链接，还没核验')
    expect((w.find('[data-test="source-url"]').element as HTMLInputElement).value).toBe('')
    expect((w.find('[data-test="source-password"]').element as HTMLInputElement).value).toBe('')
    expect(api.sources).toHaveBeenCalledTimes(2)

    subs.addSource.mockResolvedValue({ source: share, revision: 3 })
    await w.find('[data-test="source-url"]').setValue('https://115cdn.com/s/sw3x')
    await w.find('[data-test="add-form"]').trigger('submit')
    await flushPromises()
    expect(subs.addSource.mock.calls[1][1]).toEqual({
      url: 'https://115cdn.com/s/sw3x',
      password: null,
    })
    expect(toast.info).toHaveBeenCalledWith('这条链接已经在了：同一个分享或同一个磁力只记一条')
  })

  it('停用、启用、重新核验、删除（先确认）；重新核验按回执提示，能打开任务', async () => {
    subs.patchSource.mockResolvedValue({ source: share, revision: 4 })
    subs.deleteSource.mockResolvedValue({ source: null, revision: 5 })
    subs.revalidateSource.mockResolvedValue({
      job_id: 'job_5',
      state: 'queued',
      attempt_no: 1,
      revision: 1,
      created: true,
    })
    const w = mountSources()
    await flushPromises()
    await w.find('[data-source="src_1"] [data-action="disable"]').trigger('click')
    await flushPromises()
    expect(subs.patchSource).toHaveBeenLastCalledWith(expect.anything(), 'src_1', {
      enabled: false,
    })
    expect(toast.success).toHaveBeenLastCalledWith('已停用：运行和搜索都不用这条链接')
    await w.find('[data-source="src_2"] [data-action="enable"]').trigger('click')
    await flushPromises()
    expect(subs.patchSource).toHaveBeenLastCalledWith(expect.anything(), 'src_2', { enabled: true })
    expect(toast.success).toHaveBeenLastCalledWith('已启用：要重新核验')

    await w.find('[data-source="src_1"] [data-action="revalidate"]').trigger('click')
    await flushPromises()
    expect(subs.revalidateSource).toHaveBeenCalledWith(expect.anything(), 'src_1')
    const [message, opts] = toast.success.mock.calls.at(-1) ?? []
    expect(message).toBe('重新核验：已受理，进了队列')
    opts.action.onClick()
    expect(w.emitted('openJob')).toEqual([['job_5']])

    confirm.mockResolvedValueOnce(false)
    await w.find('[data-source="src_1"] [data-action="delete"]').trigger('click')
    await flushPromises()
    expect(subs.deleteSource).not.toHaveBeenCalled()
    await w.find('[data-source="src_1"] [data-action="delete"]').trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenLastCalledWith(expect.objectContaining({ danger: true }))
    expect(subs.deleteSource).toHaveBeenCalledWith(expect.anything(), 'src_1')
    expect(toast.success).toHaveBeenLastCalledWith('已删除自选链接')
  })

  it('改链接：填新链接和它的提取码保存；和另一条重复时写明', async () => {
    subs.patchSource.mockRejectedValueOnce(new ApiError('dup', 409, 'IDEMPOTENCY_CONFLICT'))
    const w = mountSources()
    await flushPromises()
    await w.find('[data-source="src_1"] [data-action="edit"]').trigger('click')
    await w.find('[data-test="edit-url"]').setValue('https://115cdn.com/s/new')
    await w.find('[data-test="edit-form"]').trigger('submit')
    await flushPromises()
    expect(subs.patchSource).toHaveBeenCalledWith(expect.anything(), 'src_1', {
      url: 'https://115cdn.com/s/new',
      password: null,
    })
    expect(toast.error).toHaveBeenCalledWith('改链接失败：和另一条自选链接重复')
    // 失败时编辑框留着
    expect(w.find('[data-test="edit-url"]').exists()).toBe(true)
    await w.find('[data-action="cancel-edit"]').trigger('click')
    expect(w.find('[data-test="edit-url"]').exists()).toBe(false)
  })

  it('版本冲突提示已刷新、再点一次；网盘不允许时说明；结果未知给重发和我已核对', async () => {
    const w = mountSources()
    await flushPromises()
    await w.find('[data-test="source-url"]').setValue('https://pan.quark.cn/s/abc')
    subs.addSource.mockRejectedValueOnce(new ApiError('changed', 409, 'REVISION_CONFLICT'))
    await w.find('[data-test="add-form"]').trigger('submit')
    await flushPromises()
    expect(toast.warn).toHaveBeenLastCalledWith(
      '添加自选链接：订阅刚被别处改过，已经刷新，请再点一次',
    )
    subs.addSource.mockRejectedValueOnce(new ApiError('nope', 409, 'RAPID_DISABLED_BY_POLICY'))
    await w.find('[data-test="add-form"]').trigger('submit')
    await flushPromises()
    expect(toast.error).toHaveBeenLastCalledWith(
      '添加自选链接失败：这个网盘的分享要跨网盘秒传，订阅没开秒传（在「编辑」的「秒传」里打开）',
    )

    const intent = createIntent({
      method: 'POST',
      path: '/x',
      description: '添加自选链接：绝命毒师',
    })
    const lost = async () => {
      intent.state = 'unknown'
      intents.set('source-add:sub_1', intent)
      throw new WriteOutcomeUnknownError(intent, new Error('断网'))
    }
    subs.addSource.mockImplementationOnce(lost)
    await w.find('[data-test="add-form"]').trigger('submit')
    await flushPromises()
    expect(toast.warn).toHaveBeenLastCalledWith('添加自选链接：没收到结果，请核对后再试')
    expect(w.find('.m-unknown-outcome').text()).toContain('添加自选链接：绝命毒师')
    subs.addSource.mockImplementationOnce(lost)
    await w.find('[data-action="resend"]').trigger('click')
    await flushPromises()
    expect(subs.addSource).toHaveBeenCalledTimes(4)
    expect(subs.addSource.mock.calls[3][1]).toEqual({
      url: 'https://pan.quark.cn/s/abc',
      password: null,
    })
    await w.find('[data-action="dismiss"]').trigger('click')
    await flushPromises()
    expect(subs.dismissIntent).toHaveBeenCalledWith('source-add', 'sub_1')
    expect(w.find('.m-unknown-outcome').exists()).toBe(false)
  })

  it('只读或已归档时都不能改；读失败给重试；订阅类任务结束（reloadKey 变了）就重读', async () => {
    const ro = mountSources({ readOnly: true })
    await flushPromises()
    expect(ro.find('[data-test="source-url"]').attributes('disabled')).toBeDefined()
    expect(
      ro.find('[data-source="src_1"] [data-action="revalidate"]').attributes('disabled'),
    ).toBeDefined()
    ro.unmount()
    const archived = mountSources({ sub: makeSubscription({ lifecycle: 'archived' }) })
    await flushPromises()
    expect(archived.find('[data-action="add-source"]').exists()).toBe(false)
    expect(archived.find('[data-source="src_1"] [data-action="delete"]').exists()).toBe(false)
    archived.unmount()

    api.sources.mockReset()
    api.sources
      .mockRejectedValueOnce(new Error('断网'))
      .mockResolvedValue({ items: [], revision: 3, next_cursor: null })
    const w = mountSources()
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('自选链接没读到')
    await w.find('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="sources-empty"]').exists()).toBe(true)
    await w.setProps({ reloadKey: 1 })
    await flushPromises()
    expect(api.sources).toHaveBeenCalledTimes(3)
  })
})
