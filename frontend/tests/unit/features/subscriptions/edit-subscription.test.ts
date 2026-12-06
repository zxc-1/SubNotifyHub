import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, toRefs } from 'vue'
import type { WriteIntent } from '@/api/media/request'
import type { SubscriptionView } from '@/types/media'
import { makeCapabilities } from '../../../fixtures/media/jobs'
import {
  makeCatalogTitle,
  makeCloudAccount,
  makeDefaults,
  makeStrmProfile,
  makeSubscription,
} from '../../../fixtures/media/subscriptions'

const caps = reactive({ data: makeCapabilities() })
const useFakeCaps = defineStore('caps-edit-test', () => ({ ...toRefs(caps) }))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const cache = reactive<Record<string, SubscriptionView>>({})
const intents = reactive(new Map<string, WriteIntent>())
const subs = {
  patch: vi.fn(),
  find: (id: string) => cache[id],
  intentFor: vi.fn((action: string, id: string) => intents.get(`${action}:${id}`)),
  dismissIntent: vi.fn((action: string, id: string) => void intents.delete(`${action}:${id}`)),
}
const useFakeSubs = defineStore('subscriptions-edit-test', () => ({ ...subs }))
vi.mock('@/features/subscriptions/store', async () => {
  const actual = await vi.importActual<typeof import('@/features/subscriptions/store')>(
    '@/features/subscriptions/store',
  )
  return { ...actual, useSubscriptionsStore: () => useFakeSubs() }
})

const api = {
  defaults: vi.fn(),
  strmProfiles: vi.fn(),
  videoExtensions: vi.fn(),
  catalogTitle: vi.fn(),
}
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => api }))
const dirs = { cloudAccounts: vi.fn() }
vi.mock('@/api/media/directories', async () => {
  const actual =
    await vi.importActual<typeof import('@/api/media/directories')>('@/api/media/directories')
  return { ...actual, useMediaDirectoriesApi: () => dirs }
})

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: EditSubscription } =
  await import('@/features/subscriptions/components/EditSubscription.vue')
const { ApiError } = await import('@/api/errors')
const { WriteOutcomeUnknownError, createIntent } = await import('@/api/media/request')

const FormStub = {
  props: [
    'modelValue',
    'mediaType',
    'title',
    'defaults',
    'sources',
    'accounts',
    'profiles',
    'extensions',
    'errors',
    'disabled',
  ],
  emits: ['update:modelValue'],
  template: `<div data-test="form">
    <span data-test="name">{{ modelValue.display_name }}</span>
    <span data-test="disabled">{{ disabled }}</span>
    <span data-test="errors">{{ Object.values(errors).join('|') }}</span>
    <span data-test="profiles">{{ profiles.length }}</span>
    <button data-test="rename" @click="$emit('update:modelValue', { ...modelValue, display_name: '老白' })" />
    <button data-test="no-profile" @click="$emit('update:modelValue', { ...modelValue, strm_profile_id: null })" />
  </div>`,
}
const PickerStub = {
  props: ['seasons', 'modelValue', 'disabled'],
  emits: ['update:modelValue'],
  template: `<div data-test="picker">{{ seasons.length }}:{{ modelValue.mode }}<button data-test="pick-s1" @click="$emit('update:modelValue', { mode: 'explicit', seasons: [1], include_specials: false })" /></div>`,
}

function mountEdit(props: Record<string, unknown> = {}) {
  return mount(EditSubscription, {
    props: { sub: cache.sub_1, readOnly: false, ...props },
    global: {
      stubs: {
        SubscriptionForm: FormStub,
        SeasonEpisodePicker: PickerStub,
        RouterLink: RouterLinkStub,
      },
    },
  })
}

describe('编辑订阅', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    intents.clear()
    for (const key of Object.keys(cache)) delete cache[key]
    cache.sub_1 = makeSubscription()
    api.defaults.mockResolvedValue(makeDefaults())
    api.strmProfiles.mockResolvedValue({ items: [makeStrmProfile()], next_cursor: null, total: 1 })
    api.videoExtensions.mockResolvedValue(['.mkv', '.mp4'])
    api.catalogTitle.mockResolvedValue(makeCatalogTitle())
    dirs.cloudAccounts.mockResolvedValue([makeCloudAccount()])
  })

  it('读默认值、网盘账号、STRM 配置、后缀和季列表，按订阅填好表单；没改时保存点不了', async () => {
    const w = mountEdit()
    await flushPromises()
    expect(api.defaults).toHaveBeenCalled()
    expect(dirs.cloudAccounts).toHaveBeenCalled()
    expect(api.strmProfiles).toHaveBeenCalledWith({ limit: 200 }, expect.any(AbortSignal))
    expect(api.catalogTitle).toHaveBeenCalledWith('tv', 1396, expect.any(AbortSignal))
    expect(w.find('[data-test="name"]').text()).toBe(cache.sub_1.display_name ?? '')
    expect(w.find('[data-test="profiles"]').text()).toBe('1')
    expect(w.find('[data-test="picker"]').text()).toMatch(/^\d+:explicit$/)
    expect(w.find('[data-action="save"]').attributes('disabled')).toBeDefined()
    expect(w.emitted('dirty')).toBeUndefined()
  })

  it('只发改了的部分、按读进来时的版本发；保存后以新版本为准', async () => {
    subs.patch.mockImplementation(async (_sub: SubscriptionView, body: Record<string, unknown>) => {
      cache.sub_1 = { ...cache.sub_1, ...body, revision: 4 } as SubscriptionView
      return cache.sub_1
    })
    const w = mountEdit()
    await flushPromises()
    await w.find('[data-test="rename"]').trigger('click')
    await w.find('[data-test="pick-s1"]').trigger('click')
    expect(w.emitted('dirty')).toEqual([[true]])
    expect(w.text()).toContain('有没保存的修改')
    await w.find('[data-action="save"]').trigger('click')
    await flushPromises()
    const [sent, body] = subs.patch.mock.calls[0]
    expect(sent).toMatchObject({ subscription_id: 'sub_1', revision: 3 })
    expect(body).toEqual({
      display_name: '老白',
      selection: { mode: 'explicit', seasons: [1], include_specials: false },
    })
    expect(toast.success).toHaveBeenCalledWith('已保存')
    await w.setProps({ sub: cache.sub_1 })
    expect(w.emitted('dirty')).toEqual([[true], [false]])
    expect(w.find('[data-action="save"]').attributes('disabled')).toBeDefined()
  })

  it('版本冲突：列出别处改了什么；按新版本保存只发我改的；放弃我的修改就换成新的', async () => {
    subs.patch.mockImplementationOnce(async () => {
      // store 在抛出前已经重读：缓存里是别处改过的新版本
      cache.sub_1 = {
        ...cache.sub_1,
        revision: 5,
        schedule: { ...cache.sub_1.schedule, cron: '0 3 * * *' },
      }
      throw new ApiError('已被其他操作修改', 409, 'REVISION_CONFLICT')
    })
    const w = mountEdit()
    await flushPromises()
    await w.find('[data-test="rename"]').trigger('click')
    await w.find('[data-action="save"]').trigger('click')
    await flushPromises()
    const conflict = w.find('.m-conflict')
    expect(conflict.text()).toContain('定时运行')
    expect(conflict.text()).not.toContain('显示名称')

    subs.patch.mockResolvedValueOnce({ ...cache.sub_1, display_name: '老白', revision: 6 })
    await conflict.find('[data-action="overwrite"]').trigger('click')
    await flushPromises()
    expect(subs.patch.mock.calls[1][0]).toMatchObject({ revision: 5 })
    expect(subs.patch.mock.calls[1][1]).toEqual({ display_name: '老白' })
    expect(w.find('.m-conflict').exists()).toBe(false)

    // 再来一次冲突，这次放弃自己的修改
    subs.patch.mockImplementationOnce(async () => {
      cache.sub_1 = { ...cache.sub_1, display_name: '别处起的名', revision: 7 }
      throw new ApiError('已被其他操作修改', 409, 'REVISION_CONFLICT')
    })
    await w.setProps({ sub: { ...cache.sub_1, display_name: '老白', revision: 6 } })
    await w.find('[data-test="pick-s1"]').trigger('click')
    await w.find('[data-action="save"]').trigger('click')
    await flushPromises()
    await w.find('.m-conflict [data-action="reload"]').trigger('click')
    expect(w.find('[data-test="name"]').text()).toBe('别处起的名')
    expect(w.find('[data-action="save"]').attributes('disabled')).toBeDefined()
  })

  it('别处改了、我还没动过就直接换成新的；动过就留着我的修改，保存时再比', async () => {
    const w = mountEdit()
    await flushPromises()
    await w.setProps({ sub: { ...cache.sub_1, display_name: '新名', revision: 4 } })
    expect(w.find('[data-test="name"]').text()).toBe('新名')
    await w.find('[data-test="rename"]').trigger('click')
    await w.setProps({ sub: { ...cache.sub_1, display_name: '又一个名', revision: 5 } })
    expect(w.find('[data-test="name"]').text()).toBe('老白')
    // 保存按读进来时的版本（4）发，别处的改动交给后端判冲突
    subs.patch.mockResolvedValueOnce({ ...cache.sub_1, display_name: '老白', revision: 6 })
    await w.find('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(subs.patch.mock.calls[0][0]).toMatchObject({ revision: 4 })
  })

  it('前端校验和后端 422 标到分区；重复订阅给已有订阅的链接；结果未知给重发和我已核对', async () => {
    const w = mountEdit()
    await flushPromises()
    await w.find('[data-test="no-profile"]').trigger('click')
    await w.find('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(subs.patch).not.toHaveBeenCalled()
    expect(w.find('[data-test="errors"]').text()).toContain('要生成 STRM 就得选一个 STRM 配置')

    const v = mountEdit()
    await flushPromises()
    await v.find('[data-test="rename"]').trigger('click')
    subs.patch.mockRejectedValueOnce(
      new ApiError('bad', 422, 'VALIDATION_ERROR', {
        fields: [{ loc: ['body', 'schedule', 'cron'], msg: 'bad cron', type: 'value_error' }],
      }),
    )
    await v.find('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(v.find('[data-test="errors"]').text()).toContain('schedule.cron')

    subs.patch.mockRejectedValueOnce(
      new ApiError('exists', 409, 'SUBSCRIPTION_EXISTS', { existing_id: 'sub_9' }),
    )
    await v.find('[data-action="save"]').trigger('click')
    await flushPromises()
    const link = v.findComponent(RouterLinkStub)
    expect(link.props('to')).toBe('/admin/subscriptions/sub_9')

    const intent = createIntent({ method: 'PATCH', path: '/x', description: '修改订阅：绝命毒师' })
    const lost = async () => {
      intent.state = 'unknown'
      intents.set('patch:sub_1', intent)
      throw new WriteOutcomeUnknownError(intent, new Error('断网'))
    }
    subs.patch.mockImplementationOnce(lost)
    await v.find('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(v.find('.m-unknown-outcome').text()).toContain('修改订阅：绝命毒师')
    subs.patch.mockImplementationOnce(lost)
    await v.find('[data-action="resend"]').trigger('click')
    await flushPromises()
    expect(subs.patch).toHaveBeenCalledTimes(4)
    expect(subs.patch.mock.calls[3][1]).toEqual(subs.patch.mock.calls[2][1])
    await v.find('[data-action="dismiss"]').trigger('click')
    expect(subs.dismissIntent).toHaveBeenCalledWith('patch', 'sub_1')
  })

  it('只读时表单和按钮都点不了；季列表没读到时写明选集暂时改不了', async () => {
    api.catalogTitle.mockRejectedValueOnce(new Error('TMDB 超时'))
    const w = mountEdit({ readOnly: true })
    await flushPromises()
    expect(w.find('[data-test="disabled"]').text()).toBe('true')
    await w.find('[data-test="rename"]').trigger('click')
    expect(w.find('[data-action="save"]').attributes('disabled')).toBeDefined()
    expect(w.find('[data-test="picker"]').exists()).toBe(false)
    expect(w.find('[data-test="seasons-error"]').text()).toContain('选集暂时改不了')
  })
})
