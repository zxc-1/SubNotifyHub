import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import type { WriteIntent } from '@/api/media/request'
import { makeMovieSubscription, makeSubscription } from '../../../fixtures/media/subscriptions'

const intents = reactive(new Map<string, WriteIntent>())
const subs = {
  refind: vi.fn(),
  intentFor: vi.fn((action: string, id: string) => intents.get(`${action}:${id}`)),
  dismissIntent: vi.fn((action: string, id: string) => void intents.delete(`${action}:${id}`)),
}
const useFakeSubs = defineStore('subscriptions-refetch-test', () => ({ ...subs }))
vi.mock('@/features/subscriptions/store', async () => {
  const actual = await vi.importActual<typeof import('@/features/subscriptions/store')>(
    '@/features/subscriptions/store',
  )
  return { ...actual, useSubscriptionsStore: () => useFakeSubs() }
})

const { default: RefetchDialog } =
  await import('@/features/subscriptions/components/RefetchDialog.vue')
const { ApiError } = await import('@/api/errors')
const { WriteOutcomeUnknownError, createIntent } = await import('@/api/media/request')

const receipt = { job_id: 'job_r', state: 'queued', attempt_no: 1, revision: 1, created: true }

function mountDialog(props: Record<string, unknown> = {}) {
  return mount(RefetchDialog, {
    attachTo: document.body,
    props: { open: true, sub: makeSubscription(), seasons: [1, 2], ...props },
    global: { stubs: { teleport: true } },
  })
}

describe('重找', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    intents.clear()
    subs.refind.mockResolvedValue(receipt)
  })

  it('剧集默认重找全部选集；写明新文件核验成功后才清理旧版本', async () => {
    const w = mountDialog()
    expect(w.text()).toContain('新文件核验成功后才清理旧版本')
    await w.find('[data-action="confirm-refetch"]').trigger('click')
    await flushPromises()
    expect(subs.refind).toHaveBeenCalledWith(
      expect.objectContaining({ subscription_id: 'sub_1' }),
      {
        seasons: [1, 2],
        episodes: { '1': 'all', '2': 'all' },
      },
    )
    expect(w.emitted('done')).toEqual([[receipt]])
    w.unmount()
  })

  it('指定季集：勾季、每季填集号（空着是整季）；没选季、集号写错时点不了', async () => {
    const w = mountDialog()
    await w.find('[data-mode="pick"]').trigger('click')
    const confirm = () => w.find('[data-action="confirm-refetch"]')
    expect(confirm().attributes('disabled')).toBeDefined()
    expect(w.text()).toContain('至少选一季')
    await w.find('[data-season="1"] input[type="checkbox"]').setValue(true)
    await w.find('[data-season="2"] input[type="checkbox"]').setValue(true)
    await w.find('[data-season="1"] input[type="text"]').setValue('abc')
    expect(w.find('[data-season="1"]').text()).toContain('集号写法不对')
    expect(confirm().attributes('disabled')).toBeDefined()
    await w.find('[data-season="1"] input[type="text"]').setValue('1-3, 5')
    expect(confirm().attributes('disabled')).toBeUndefined()
    await confirm().trigger('click')
    await flushPromises()
    expect(subs.refind.mock.calls[0][1]).toEqual({
      seasons: [1, 2],
      episodes: { '1': [1, 2, 3, 5], '2': 'all' },
    })
    w.unmount()
  })

  it('电影不选范围，直接重找', async () => {
    const w = mountDialog({ sub: makeMovieSubscription(), seasons: [] })
    expect(w.find('[data-mode="pick"]').exists()).toBe(false)
    await w.find('[data-action="confirm-refetch"]').trigger('click')
    await flushPromises()
    expect(subs.refind.mock.calls[0][1]).toBeNull()
    w.unmount()
  })

  it('有一轮在跑时写明并能打开那一轮；后端说超出选集时照写；版本冲突提示已刷新', async () => {
    subs.refind.mockRejectedValueOnce(new ApiError('active', 409, 'JOB_ALREADY_ACTIVE'))
    const w = mountDialog({ sub: makeSubscription({ latest_job_id: 'job_7' }) })
    await w.find('[data-action="confirm-refetch"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('有一轮正在跑，等它跑完再重找')
    await w.find('[data-action="open-latest"]').trigger('click')
    expect(w.emitted('openJob')).toEqual([['job_7']])

    subs.refind.mockRejectedValueOnce(
      new ApiError('重找季集超出该订阅的选集', 422, 'VALIDATION_ERROR'),
    )
    await w.find('[data-action="confirm-refetch"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('重找季集超出该订阅的选集')

    subs.refind.mockRejectedValueOnce(new ApiError('changed', 409, 'REVISION_CONFLICT'))
    await w.find('[data-action="confirm-refetch"]').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('订阅刚被别处改过，已经刷新，请再点一次')
    expect(w.emitted('done')).toBeUndefined()
    w.unmount()
  })

  it('结果未知：用同一个请求再试、我已核对', async () => {
    const intent = createIntent({ method: 'POST', path: '/x', description: '重找：绝命毒师' })
    const lost = async () => {
      intent.state = 'unknown'
      intents.set('refetch:sub_1', intent)
      throw new WriteOutcomeUnknownError(intent, new Error('断网'))
    }
    subs.refind.mockImplementationOnce(lost)
    const w = mountDialog()
    await w.find('[data-action="confirm-refetch"]').trigger('click')
    await flushPromises()
    expect(w.find('.m-unknown-outcome').text()).toContain('重找：绝命毒师')
    await w.find('[data-action="resend"]').trigger('click')
    await flushPromises()
    expect(subs.refind).toHaveBeenCalledTimes(2)
    expect(subs.refind.mock.calls[1][1]).toEqual(subs.refind.mock.calls[0][1])
    expect(w.emitted('done')).toEqual([[receipt]])
    intents.set('refetch:sub_1', intent)
    await flushPromises()
    await w.find('[data-action="dismiss"]').trigger('click')
    expect(subs.dismissIntent).toHaveBeenCalledWith('refetch', 'sub_1')
    w.unmount()
  })
})
