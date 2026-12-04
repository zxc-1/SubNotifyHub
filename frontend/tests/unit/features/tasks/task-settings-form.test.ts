import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { ApiError } from '@/api/errors'
import { WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import type { ConfigView, MediaConfig } from '@/types/media'

let seq = 0
const system = {
  config: vi.fn(),
  send: vi.fn(),
  configIntent: vi.fn((revision: number, patch: Record<string, unknown>, description: string) =>
    reactive({
      key: `key_${++seq}`,
      method: 'PATCH',
      path: '/api/media/config',
      body: { expected_revision: revision, patch },
      description,
      sensitive: false,
      createdAt: 0,
      state: 'idle',
    }),
  ),
}
vi.mock('@/api/media/system', () => ({ useMediaSystemApi: () => system, MEDIA_API: '/api/media' }))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: TaskSettingsForm } =
  await import('@/features/tasks/components/TaskSettingsForm.vue')

function view(revision: number, overrides: Partial<MediaConfig> = {}): ConfigView {
  return {
    revision,
    secret_status: {},
    values: {
      worker_concurrency: 2,
      retry_max_attempts: 3,
      retry_delays_seconds: [10, 30, 120],
      jobs: {
        default_timeout_seconds: 3600,
        timeout_seconds_by_kind: { 'subscription.run': 3600, 'plan.execute.organize': 7200 },
      },
      pan115: {
        delay_multiplier: 1,
        path_lookup_seconds: 0,
        rename_seconds: 0,
        delete_seconds: 0,
        file_operation_seconds: 0,
        share_save_seconds: 0,
        folder_create_seconds: 0,
        task_status_check_seconds: 0,
        transfer_wait_multiplier: 1,
        transfer_wait_max: 120,
      },
      cron: '0 */6 * * *',
      ...overrides,
    } as MediaConfig,
  } as ConfigView
}

const conflict = () =>
  new ApiError('配置版本已变化', 409, 'REVISION_CONFLICT', { current_revision: 8 })

let wrapper: VueWrapper | null = null
async function mountForm() {
  wrapper = mount(TaskSettingsForm, { attachTo: document.body })
  await flushPromises()
  return wrapper
}
const sentPatches = () =>
  system.configIntent.mock.calls.map(([revision, patch]) => ({ revision, patch }))

describe('任务设置表单', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    system.config.mockResolvedValue(view(7))
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('只提交改过的字段，保存后以服务端返回的为准', async () => {
    system.send.mockResolvedValue(view(8, { worker_concurrency: 3 }))
    const w = await mountForm()
    expect(w.find<HTMLButtonElement>('[data-test="settings-save"]').element.disabled).toBe(true)
    await w.find('input[data-field="worker_concurrency"]').setValue('3')
    await w.find('[data-test="settings-save"]').trigger('click')
    await flushPromises()
    expect(sentPatches()).toEqual([{ revision: 7, patch: { worker_concurrency: 3 } }])
    expect(toast.success).toHaveBeenCalled()
    expect(w.find<HTMLButtonElement>('[data-test="settings-save"]').element.disabled).toBe(true)
  })

  it('按类型超时的每一行写任务类型的中文名，「类型.模式」的键也一样', async () => {
    const w = await mountForm()
    expect(w.find('[data-kind="subscription.run"] .ts-label').text()).toBe('订阅')
    expect(w.find('[data-kind="plan.execute.organize"] .ts-label').text()).toBe(
      '执行整理计划 · 整理',
    )
  })

  it('版本冲突但服务端没动这些字段：换新版本自动重提一次', async () => {
    system.send.mockRejectedValueOnce(conflict())
    system.send.mockResolvedValueOnce(view(9, { worker_concurrency: 3, cron: '0 * * * *' }))
    system.config
      .mockResolvedValueOnce(view(7))
      .mockResolvedValueOnce(view(8, { cron: '0 * * * *' }))
    const w = await mountForm()
    await w.find('input[data-field="worker_concurrency"]').setValue('3')
    await w.find('[data-test="settings-save"]').trigger('click')
    await flushPromises()
    expect(sentPatches()).toEqual([
      { revision: 7, patch: { worker_concurrency: 3 } },
      { revision: 8, patch: { worker_concurrency: 3 } },
    ])
    const [first, second] = system.send.mock.calls.map(([intent]) => (intent as WriteIntent).key)
    expect(second).not.toBe(first)
    expect(w.find('.m-conflict').exists()).toBe(false)
  })

  it('服务端也改了同一字段：显示冲突、保留草稿，选「覆盖」按新版本提交', async () => {
    system.send.mockRejectedValueOnce(conflict())
    system.send.mockResolvedValueOnce(view(9, { worker_concurrency: 3 }))
    system.config
      .mockResolvedValueOnce(view(7))
      .mockResolvedValueOnce(view(8, { worker_concurrency: 6 }))
    const w = await mountForm()
    await w.find('input[data-field="worker_concurrency"]').setValue('3')
    await w.find('[data-test="settings-save"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('同时执行的任务数')
    expect(w.find<HTMLInputElement>('input[data-field="worker_concurrency"]').element.value).toBe(
      '3',
    )

    await w.find('button[data-action="overwrite"]').trigger('click')
    await flushPromises()
    expect(sentPatches()[1]).toEqual({ revision: 8, patch: { worker_concurrency: 3 } })
  })

  it('选「重新读取」就放弃草稿，用服务端的新值', async () => {
    system.send.mockRejectedValueOnce(conflict())
    system.config
      .mockResolvedValueOnce(view(7))
      .mockResolvedValueOnce(view(8, { worker_concurrency: 6 }))
    const w = await mountForm()
    await w.find('input[data-field="worker_concurrency"]').setValue('3')
    await w.find('[data-test="settings-save"]').trigger('click')
    await flushPromises()
    await w.find('button[data-action="reload"]').trigger('click')
    await flushPromises()
    expect(w.find<HTMLInputElement>('input[data-field="worker_concurrency"]').element.value).toBe(
      '6',
    )
    expect(w.find('.m-conflict').exists()).toBe(false)
  })

  it('被限流（429）时保存按钮倒计时，到点才能再点', async () => {
    vi.useFakeTimers()
    try {
      system.send.mockRejectedValueOnce(
        new ApiError('请求太频繁', 429, 'PROVIDER_RATE_LIMITED', {}, undefined, 3),
      )
      const w = await mountForm()
      await w.find('input[data-field="worker_concurrency"]').setValue('3')
      await w.find('[data-test="settings-save"]').trigger('click')
      await flushPromises()
      const button = () => w.find<HTMLButtonElement>('[data-test="settings-save"]')
      expect(button().text()).toBe('3 秒后可再试')
      expect(button().element.disabled).toBe(true)
      await vi.advanceTimersByTimeAsync(3_000)
      expect(button().text()).toBe('保存')
      expect(button().element.disabled).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  it('超出范围时显示原因，不能保存', async () => {
    const w = await mountForm()
    await w.find('input[data-field="worker_concurrency"]').setValue('9')
    expect(w.text()).toContain('1～8')
    expect(w.find<HTMLButtonElement>('[data-test="settings-save"]').element.disabled).toBe(true)
  })

  it('没收到结果时提示，「再试」发同一个请求', async () => {
    system.send.mockImplementationOnce(async (intent: WriteIntent) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent, new Error('timeout'))
    })
    system.send.mockResolvedValueOnce(view(8, { worker_concurrency: 3 }))
    const w = await mountForm()
    await w.find('input[data-field="worker_concurrency"]').setValue('3')
    await w.find('[data-test="settings-save"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('保存任务设置')
    await w.find('button[data-action="resend"]').trigger('click')
    await flushPromises()
    const [first, second] = system.send.mock.calls.map(([intent]) => intent)
    expect(second).toBe(first)
    expect(system.configIntent).toHaveBeenCalledTimes(1)
  })
})
