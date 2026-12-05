import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, toRefs } from 'vue'
import type { WriteIntent } from '@/api/media/request'
import type { SubscriptionView } from '@/types/media'
import { makeCapabilities } from '../../../fixtures/media/jobs'
import {
  makeCleanupPreview,
  makeDefaults,
  makeSubscription,
} from '../../../fixtures/media/subscriptions'

const caps = reactive({
  data: makeCapabilities({
    target_bindings: [
      {
        binding_id: 'binding_115',
        provider_id: 'pan115',
        account_hint: '主号',
        state: 'verified',
        credential_revision: 1,
      },
    ],
  }),
})
const useFakeCaps = defineStore('caps-archive-test', () => ({ ...toRefs(caps) }))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const intents = reactive(new Map<string, WriteIntent>())
const subs = {
  archive: vi.fn(),
  previewCleanup: vi.fn(),
  confirmCleanup: vi.fn(),
  intentFor: vi.fn((action: string, id: string) => intents.get(`${action}:${id}`)),
  dismissIntent: vi.fn((action: string, id: string) => void intents.delete(`${action}:${id}`)),
}
const useFakeSubs = defineStore('subscriptions-archive-test', () => ({ ...subs }))
vi.mock('@/features/subscriptions/store', async () => {
  const actual = await vi.importActual<typeof import('@/features/subscriptions/store')>(
    '@/features/subscriptions/store',
  )
  return { ...actual, useSubscriptionsStore: () => useFakeSubs() }
})

const api = { defaults: vi.fn() }
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => api }))

const { default: ArchiveDialog } =
  await import('@/features/subscriptions/components/ArchiveDialog.vue')
const { ApiError } = await import('@/api/errors')

const archived = makeSubscription({ lifecycle: 'archived', revision: 4 })
const receipt = { job_id: 'job_c', state: 'queued', attempt_no: 1, revision: 1, created: true }
const actions = [
  {
    kind: 'cloud',
    binding_id: 'binding_115',
    file_id: 'f1',
    before: { binding_id: 'binding_115', file_id: 'f1', name: 'S01E01.mkv', size: 1_500_000_000 },
    absolute_path: '/剧集/绝命毒师/S01E01.mkv',
    replacements: [],
  },
  {
    kind: 'strm',
    binding_id: 'binding_115',
    file_id: 'f1',
    profile: { profile_id: 'profile_1', binding_id: 'binding_115', output_root: '/strm/tv' },
    before: { artifact_id: 'a1', relative_path: '绝命毒师/S01E01.strm', revision: 1 },
    replacements: [],
  },
]

function mountDialog(sub: SubscriptionView = makeSubscription()) {
  return mount(ArchiveDialog, {
    attachTo: document.body,
    props: { open: true, sub },
    global: { stubs: { teleport: true } },
  })
}
const cleanupDefaults = (cleanup: Record<string, unknown>) =>
  makeDefaults({ cleanup: { ...makeDefaults().cleanup, ...cleanup } })

describe('归档', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    intents.clear()
    api.defaults.mockResolvedValue(makeDefaults())
    subs.archive.mockResolvedValue(archived)
    subs.confirmCleanup.mockResolvedValue(receipt)
  })

  it('默认保留文件：写明不再运行、文件都留着；直接归档', async () => {
    const w = mountDialog()
    await flushPromises()
    expect(w.text()).toContain('归档后不再运行')
    expect(w.text()).toContain('网盘文件和 STRM 都留着')
    await w.find('[data-action="confirm-archive"]').trigger('click')
    await flushPromises()
    expect(subs.archive).toHaveBeenCalledWith(expect.objectContaining({ subscription_id: 'sub_1' }))
    expect(subs.previewCleanup).not.toHaveBeenCalled()
    expect(w.emitted('archived')).toEqual([[archived]])
    expect(w.emitted('close')).toHaveLength(1)
    w.unmount()
  })

  it('顺便删：勾了以后先归档，再按新版本列出要删的，确认了才删', async () => {
    subs.previewCleanup.mockResolvedValue(makeCleanupPreview({ revision: 4, actions }))
    const w = mountDialog()
    await flushPromises()
    await w.find('[data-extra="cloud"]').setValue(true)
    await w.find('[data-extra="strm"]').setValue(true)
    expect(w.find('[data-action="confirm-archive"]').text()).toContain('再列出要删的')
    await w.find('[data-action="confirm-archive"]').trigger('click')
    await flushPromises()
    expect(subs.previewCleanup).toHaveBeenCalledWith(archived, { cloud: true, strm: true })
    expect(w.emitted('close')).toBeUndefined()
    const group = w.find('[data-binding="binding_115"]')
    expect(group.text()).toContain('115 · 主号')
    expect(group.text()).toContain('S01E01.mkv')
    expect(group.text()).toContain('/剧集/绝命毒师/S01E01.mkv')
    expect(group.text()).toContain('1.40 GB')
    expect(group.text()).toContain('/strm/tv/绝命毒师/S01E01.strm')
    await w.find('[data-action="confirm-cleanup"]').trigger('click')
    await flushPromises()
    expect(subs.confirmCleanup).toHaveBeenCalledWith(
      archived,
      expect.objectContaining({ preview_id: 'preview_1' }),
    )
    expect(w.emitted('cleaned')).toEqual([[receipt]])
    expect(w.emitted('close')).toHaveLength(1)
    w.unmount()
  })

  it('归档成功后订阅变成已归档，界面不跟着换成「只做清理」', async () => {
    let resolvePreview: (value: unknown) => void = () => {}
    subs.previewCleanup.mockImplementationOnce(
      () => new Promise((resolve) => (resolvePreview = resolve)),
    )
    const w = mountDialog()
    await flushPromises()
    await w.find('[data-extra="cloud"]').setValue(true)
    await w.find('[data-action="confirm-archive"]').trigger('click')
    await flushPromises()
    await w.setProps({ sub: archived })
    expect(w.text()).not.toContain('这个订阅已经归档')
    expect(w.find('[data-action="list-cleanup"]').exists()).toBe(false)
    resolvePreview(makeCleanupPreview({ revision: 4, actions }))
    await flushPromises()
    expect(w.find('[data-action="confirm-cleanup"]').exists()).toBe(true)
    // 关掉再从「清理文件…」打开：这回是已归档的，只做清理
    await w.setProps({ open: false })
    await w.setProps({ open: true })
    await flushPromises()
    expect(w.text()).toContain('这个订阅已经归档')
    expect(w.find('[data-action="list-cleanup"]').exists()).toBe(true)
    w.unmount()
  })

  it('默认设置会删：写明归档时会自动删哪些、能先看；勾选只给默认不删的那一类', async () => {
    api.defaults.mockResolvedValue(cleanupDefaults({ archive_cloud: true }))
    subs.previewCleanup
      .mockResolvedValueOnce(makeCleanupPreview({ actions: [actions[0]] }))
      .mockResolvedValueOnce(makeCleanupPreview({ revision: 4, actions: [actions[1]] }))
    const w = mountDialog()
    await flushPromises()
    expect(w.find('[data-test="auto-cleanup"]').text()).toContain('归档时会自动删除')
    expect(w.find('[data-test="auto-cleanup"]').text()).toContain('网盘文件')
    expect(w.find('[data-extra="cloud"]').exists()).toBe(false)
    await w.find('[data-action="peek-auto"]').trigger('click')
    await flushPromises()
    expect(subs.previewCleanup).toHaveBeenLastCalledWith(expect.objectContaining({ revision: 3 }), {
      cloud: null,
      strm: null,
    })
    expect(w.find('[data-test="auto-list"]').text()).toContain('S01E01.mkv')
    await w.find('[data-extra="strm"]').setValue(true)
    await w.find('[data-action="confirm-archive"]').trigger('click')
    await flushPromises()
    expect(subs.previewCleanup).toHaveBeenLastCalledWith(archived, { cloud: false, strm: true })
    w.unmount()

    api.defaults.mockResolvedValue(
      cleanupDefaults({ mode: 'per_account', accounts: { binding_115: true } }),
    )
    const v = mountDialog()
    await flushPromises()
    expect(v.find('[data-test="auto-cleanup"]').text()).toContain('网盘文件和 STRM')
    expect(v.find('[data-extra="strm"]').exists()).toBe(false)
    v.unmount()
  })

  it('有一轮在跑时提醒先取消；后端回 409 写明并能打开那一轮；版本冲突提示已刷新', async () => {
    subs.archive.mockRejectedValueOnce(new ApiError('active', 409, 'JOB_ALREADY_ACTIVE'))
    const w = mountDialog(makeSubscription({ latest_job_state: 'running', latest_job_id: 'job_7' }))
    await flushPromises()
    expect(w.find('[data-test="live-run"]').text()).toContain('有一轮正在跑')
    await w.find('[data-action="confirm-archive"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('先在任务中心取消它，或者等它跑完再归档')
    await w.find('[data-action="open-latest"]').trigger('click')
    expect(w.emitted('openJob')).toEqual([['job_7']])
    subs.archive.mockRejectedValueOnce(new ApiError('changed', 409, 'REVISION_CONFLICT'))
    await w.find('[data-action="confirm-archive"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('订阅刚被别处改过，已经刷新，请再点一次')
    expect(w.emitted('archived')).toBeUndefined()
    w.unmount()
  })

  it('已归档的只做清理：选删什么、列出来再确认；没有要删的写明；预览过期就重新预览', async () => {
    subs.previewCleanup.mockResolvedValueOnce(makeCleanupPreview({ revision: 4, actions: [] }))
    const w = mountDialog(archived)
    await flushPromises()
    expect(w.find('[data-action="confirm-archive"]').exists()).toBe(false)
    const list = () => w.find('[data-action="list-cleanup"]')
    expect(list().attributes('disabled')).toBeDefined()
    await w.find('[data-extra="cloud"]').setValue(true)
    await list().trigger('click')
    await flushPromises()
    expect(subs.previewCleanup).toHaveBeenCalledWith(archived, { cloud: true, strm: false })
    expect(w.find('[data-test="nothing"]').text()).toContain('没有要删的')
    w.unmount()

    subs.previewCleanup
      .mockResolvedValueOnce(makeCleanupPreview({ revision: 4, actions }))
      .mockResolvedValueOnce(makeCleanupPreview({ preview_id: 'preview_2', revision: 4, actions }))
    subs.confirmCleanup.mockRejectedValueOnce(new ApiError('stale', 409, 'PLAN_STALE'))
    const v = mountDialog(archived)
    await flushPromises()
    await v.find('[data-extra="strm"]').setValue(true)
    await v.find('[data-action="list-cleanup"]').trigger('click')
    await flushPromises()
    await v.find('[data-action="confirm-cleanup"]').trigger('click')
    await flushPromises()
    expect(v.find('[role="alert"]').text()).toContain('预览过期或者文件变了')
    await v.find('[data-action="repreview"]').trigger('click')
    await flushPromises()
    expect(subs.previewCleanup).toHaveBeenLastCalledWith(archived, { cloud: false, strm: true })
    await v.find('[data-action="confirm-cleanup"]').trigger('click')
    await flushPromises()
    expect(subs.confirmCleanup).toHaveBeenLastCalledWith(
      archived,
      expect.objectContaining({ preview_id: 'preview_2' }),
    )
    v.unmount()
  })

  it('默认设置没读到时不能归档（不知道会不会删文件），也不给勾；给重试', async () => {
    api.defaults.mockRejectedValueOnce(new Error('断网')).mockResolvedValue(makeDefaults())
    const w = mountDialog()
    await flushPromises()
    expect(w.find('[data-action="confirm-archive"]').attributes('disabled')).toBeDefined()
    expect(w.find('[data-extra="cloud"]').exists()).toBe(false)
    expect(w.text()).toContain('订阅默认设置没读到')
    await w.find('[data-action="retry-defaults"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-action="confirm-archive"]').attributes('disabled')).toBeUndefined()
    w.unmount()
  })
})
