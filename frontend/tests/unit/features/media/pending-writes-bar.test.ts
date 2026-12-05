import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { ApiClient } from '@/api/client'
import {
  PENDING_STORAGE_KEY,
  createIntent,
  forgetPending,
  pendingWrites,
  restorePending,
  sendIntent,
} from '@/api/media/request'
import { API_KEY } from '@/composables/useApi'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: PendingWritesBar } =
  await import('@/features/media/components/PendingWritesBar.vue')

function ok(data: unknown, status = 200): Response {
  return new Response(JSON.stringify({ success: true, data }), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

const entry = (key: string, over: Record<string, unknown> = {}) => ({
  key,
  method: 'POST',
  path: `/api/media/jobs/${key}/retry`,
  body: { expected_revision: 3 },
  description: `重试任务：${key}`,
  sensitive: false,
  createdAt: Date.now() - 60_000,
  ...over,
})

let wrapper: VueWrapper | null = null
const fetchMock = vi.fn()
const originalFetch = globalThis.fetch

async function mountBar() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['/dashboard', '/admin/tasks'].map((path) => ({
      path,
      component: { template: '<div/>' },
    })),
  })
  await router.push('/dashboard')
  await router.isReady()
  wrapper = mount(PendingWritesBar, {
    global: { plugins: [router], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  await flushPromises()
  return { wrapper, router }
}

describe('刷新后的待核对写请求', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    globalThis.fetch = fetchMock as unknown as typeof fetch
    for (const p of [...pendingWrites]) forgetPending(p.key)
    sessionStorage.setItem(
      PENDING_STORAGE_KEY,
      JSON.stringify([
        entry('job_a'),
        entry('job_b', { sensitive: true, body: null, description: '添加自选来源' }),
      ]),
    )
    restorePending()
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    globalThis.fetch = originalFetch
  })

  it('页头写有几个操作结果未确认；含敏感信息的只能去核对，不能原样重发', async () => {
    const { wrapper } = await mountBar()
    expect(wrapper.text()).toContain('有 2 个操作结果未确认')
    const rows = wrapper.findAll('[data-pending]')
    expect(rows.map((r) => r.attributes('data-pending'))).toEqual(['job_a', 'job_b'])
    expect(rows[0].find('[data-action="resend"]').exists()).toBe(true)
    expect(rows[1].find('[data-action="resend"]').exists()).toBe(false)
    expect(rows[1].text()).toContain('到任务中心核对')
  })

  it('原样重发用同一个幂等键；收到回执后从列表里去掉，提示带「查看任务」', async () => {
    fetchMock.mockResolvedValueOnce(
      // 后端的重试回执 created 恒为 false（改的是原任务，不是新建）
      ok({ job_id: 'job_a', state: 'queued', revision: 4, attempt_no: 2, created: false }, 202),
    )
    const { wrapper, router } = await mountBar()
    await wrapper.find('[data-pending="job_a"] [data-action="resend"]').trigger('click')
    await flushPromises()
    const headers = new Headers((fetchMock.mock.calls[0][1] as RequestInit).headers)
    expect(headers.get('Idempotency-Key')).toBe('job_a')
    expect(pendingWrites.map((p) => p.key)).toEqual(['job_b'])
    const [message, opts] = toast.success.mock.calls[0]
    expect(message).toBe('重试任务：job_a：已重新排队')
    opts.action.onClick()
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe('/admin/tasks?job=job_a')
  })

  it('重发被限流（429）：这次没有执行，提示写要等几秒再操作', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          success: false,
          error: { code: 'PROVIDER_RATE_LIMITED', message: '115 暂时限制了请求频率' },
        }),
        { status: 429, headers: { 'content-type': 'application/json', 'retry-after': '12' } },
      ),
    )
    const { wrapper } = await mountBar()
    await wrapper.find('[data-pending="job_a"] [data-action="resend"]').trigger('click')
    await flushPromises()
    // 后端明确回了限流：这次重发没有执行，不再算结果未知
    expect(pendingWrites.map((p) => p.key)).toEqual(['job_b'])
    expect(toast.error).toHaveBeenCalledWith(
      '重试任务：job_a：115 暂时限制了请求频率，这次没有执行，12 秒后再操作',
    )
  })

  it('标记已核对后不再提示', async () => {
    const { wrapper } = await mountBar()
    await wrapper.find('[data-pending="job_b"] [data-action="dismiss"]').trigger('click')
    await wrapper.find('[data-pending="job_a"] [data-action="dismiss"]').trigger('click')
    expect(pendingWrites).toHaveLength(0)
    expect(wrapper.find('[data-test="pending-writes"]').exists()).toBe(false)
  })

  it('本页新出的结果未知不在这里提示，由各自的位置处理', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('fetch failed'))
    const { wrapper } = await mountBar()
    const intent = createIntent({
      method: 'POST',
      path: '/api/media/x',
      body: {},
      description: '新操作',
    })
    await sendIntent(new ApiClient(), intent).catch(() => undefined)
    await flushPromises()
    expect(pendingWrites).toHaveLength(3)
    expect(wrapper.text()).toContain('有 2 个操作结果未确认')
  })
})
