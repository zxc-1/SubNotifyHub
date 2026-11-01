// 通知死信（admin/routes_deadletter.py）：没发出去、或说不准发没发出去的通知。
// 以前只能进容器跑 tools.replay_deadletter；这里列出来，逐条补发或标记已处理。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { CONFIG_TIMEOUTS } from '@/features/config/api'
import { useConfigStore } from '@/features/config/store'
import DeadletterInbox from '@/features/config/components/DeadletterInbox.vue'
import ServiceRail from '@/features/config/components/ServiceRail.vue'

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }))
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
const confirmFn = vi.hoisted(() => vi.fn())
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: confirmFn }) }))

const LIST = 'GET /admin/api/deadletters'

interface Reply {
  status?: number
  body: unknown
}
const routes = new Map<string, (url: URL) => Reply>()
const requests: string[] = []

const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
  const url = new URL(String(input), 'http://localhost')
  // id 里的「:」被 encodeURIComponent 编成 %3A；后端（Starlette）按解码后的路径匹配路由，这里同样解码
  const key = `${String(init?.method ?? 'GET').toUpperCase()} ${decodeURIComponent(url.pathname)}`
  requests.push(`${key}${url.search}`)
  const reply = routes.get(key)?.(url) ?? { status: 599, body: 'not mocked' }
  return new Response(JSON.stringify(reply.body), {
    status: reply.status ?? 200,
    headers: { 'Content-Type': 'application/json' },
  })
})

function ok(data: unknown): Reply {
  return { body: { success: true, data } }
}

function conflict(code: string, message: string, status = 409): Reply {
  return { status, body: { success: false, data: null, error: { code, message } } }
}

const UNKNOWN = {
  id: '20261030:3:aaaaaaaaaaaa',
  ts: 1761800000,
  reason: 'delivery_unknown',
  reason_text: '送达不明（5xx 或超时）：可能已经送到，先去 TG 核对',
  maybe_delivered: true,
  title: '沙丘 2',
  attempts: 1,
  error: 'ReadTimeout',
  replay: 'webhook',
  handled: null,
}
const FAILED = {
  ...UNKNOWN,
  id: '20261030:4:bbbbbbbbbbbb',
  reason: 'max_retries_exceeded',
  reason_text: '重试次数用完仍没发出去',
  maybe_delivered: false,
  title: '三体',
  replay: 'aggregate',
}
const NOTHING = { ...FAILED, id: '20261030:5:cccccccccccc', title: '坏记录', replay: 'none' }
// 通知只发出去一部分：死信里只剩没确认送达的部分（notifier/worker_deadletter.py）
const PARTIAL = { ...FAILED, id: '20261030:6:dddddddddddd', partial_sent: true }

let current: Array<Record<string, unknown>> = []

const cleanup: Array<() => void> = []

async function mountInbox(): Promise<VueWrapper> {
  const pinia = createPinia()
  const wrapper = mount(DeadletterInbox, {
    global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  const store = useConfigStore(pinia)
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  await flushPromises()
  return wrapper
}

function row(wrapper: VueWrapper, id: string) {
  return wrapper.get(`[data-deadletter="${id}"]`)
}

beforeEach(() => {
  routes.clear()
  requests.length = 0
  Object.values(toast).forEach((fn) => fn.mockClear())
  confirmFn.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  current = [UNKNOWN, FAILED]
  routes.set(LIST, (url) =>
    ok({
      items: url.searchParams.get('include_handled')
        ? [...current, { ...NOTHING, handled: { action: 'dismissed', user: 'admin', at: 1 } }]
        : current,
      pending: current.length,
      truncated: false,
    }),
  )
})

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
  vi.unstubAllGlobals()
})

describe('DeadletterInbox', () => {
  it('列出待处理的条数和每一条：标题、原因、送达不明的标记', async () => {
    const wrapper = await mountInbox()

    expect(wrapper.get('[data-role="deadletter-count"]').text()).toContain('2')
    expect(row(wrapper, UNKNOWN.id).text()).toContain('沙丘 2')
    expect(row(wrapper, UNKNOWN.id).text()).toContain('可能已经送到')
    expect(row(wrapper, UNKNOWN.id).attributes('data-maybe-delivered')).toBe('true')
    expect(row(wrapper, FAILED.id).text()).toContain('重试次数用完')
  })

  it('没有死信：说明一切正常，不显示列表', async () => {
    current = []
    const wrapper = await mountInbox()

    expect(wrapper.text()).toContain('没有要处理的通知')
    expect(wrapper.find('[data-deadletter]').exists()).toBe(false)
  })

  it('送达不明的补发前要确认（先去 TG 看看）；取消就不发', async () => {
    let replayed = 0
    routes.set(`POST /admin/api/deadletters/${UNKNOWN.id}/replay`, () => {
      replayed += 1
      return ok({ ok: true, action: 'requeued' })
    })
    const wrapper = await mountInbox()

    confirmFn.mockResolvedValueOnce(false)
    await row(wrapper, UNKNOWN.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()
    expect(confirmFn.mock.calls[0]?.[0]?.message).toContain('TG')
    expect(replayed).toBe(0)

    confirmFn.mockResolvedValueOnce(true)
    current = [FAILED]
    await row(wrapper, UNKNOWN.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()
    expect(replayed).toBe(1)
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('重新排队'))
    // 补发后刷新列表
    expect(wrapper.find(`[data-deadletter="${UNKNOWN.id}"]`).exists()).toBe(false)
  })

  it('确定没发出去的直接补发，不用确认；合并通知发完说「已补发」', async () => {
    routes.set(`POST /admin/api/deadletters/${FAILED.id}/replay`, () =>
      ok({ ok: true, action: 'resent' }),
    )
    const wrapper = await mountInbox()

    await row(wrapper, FAILED.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()

    expect(confirmFn).not.toHaveBeenCalled()
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('已补发'))
  })

  it('补发失败（409）：显示后端写的原因，这一条留着', async () => {
    routes.set(`POST /admin/api/deadletters/${FAILED.id}/replay`, () =>
      conflict(
        'DEADLETTER_REPLAY_FAILED',
        '现在是演练模式（NOTIFIER_DRY_RUN），什么都不会发出去；关掉后再补发',
      ),
    )
    const wrapper = await mountInbox()

    await row(wrapper, FAILED.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith(
      '现在是演练模式（NOTIFIER_DRY_RUN），什么都不会发出去；关掉后再补发',
    )
    expect(wrapper.find(`[data-deadletter="${FAILED.id}"]`).exists()).toBe(true)
  })

  it('补发时服务出错（不是后端写明的原因）：提示前面加上「补发失败」', async () => {
    routes.set(`POST /admin/api/deadletters/${FAILED.id}/replay`, () =>
      conflict('INTERNAL_ERROR', '服务异常', 500),
    )
    const wrapper = await mountInbox()

    await row(wrapper, FAILED.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith('补发失败：服务异常')
  })

  it('补发结果不明：提醒先去 TG 核对，刷新后再点补发要先确认', async () => {
    let replayed = 0
    routes.set(`POST /admin/api/deadletters/${FAILED.id}/replay`, () => {
      replayed += 1
      current = [
        UNKNOWN,
        {
          ...FAILED,
          maybe_delivered: true,
          reason_text:
            '重试次数用完仍没发出去；上次补发结果不明（超时或 5xx），可能已经送到，先去 TG 核对',
        },
      ]
      return conflict(
        'DEADLETTER_RESEND_UNKNOWN',
        '补发结果不明（Telegram 网络异常：ReadTimeout）：可能已经送到，先去 TG 核对再决定要不要再补发',
      )
    })
    const wrapper = await mountInbox()

    await row(wrapper, FAILED.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()

    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.warn.mock.calls[0]?.[0]).toContain('TG')
    expect(row(wrapper, FAILED.id).attributes('data-maybe-delivered')).toBe('true')
    expect(row(wrapper, FAILED.id).text()).toContain('上次补发结果不明')

    confirmFn.mockResolvedValueOnce(false)
    await row(wrapper, FAILED.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()
    expect(confirmFn).toHaveBeenCalledTimes(1)
    expect(replayed).toBe(1)
  })

  it.each([
    ['DEADLETTER_ALREADY_HANDLED', '这条已经补发过了（可能是在别的页面处理的）', 409],
    ['DEADLETTER_REPLAY_BUSY', '这条正在补发，稍等一会儿再看', 409],
    ['DEADLETTER_NOT_FOUND', '找不到这条死信，可能已被清理', 404],
  ])('补发时 %s：不算失败，提示一下并刷新列表', async (code, message, status) => {
    routes.set(`POST /admin/api/deadletters/${FAILED.id}/replay`, () => {
      current = [UNKNOWN]
      return conflict(code, message, status)
    })
    const wrapper = await mountInbox()

    await row(wrapper, FAILED.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()

    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenCalledWith(message)
    expect(wrapper.find(`[data-deadletter="${FAILED.id}"]`).exists()).toBe(false)
  })

  it('补发等得比后端久；等不到结果（超时）不说「失败」：提醒先去 TG 核对，并刷新', async () => {
    const fire: Array<() => void> = []
    const realSetTimeout = window.setTimeout
    const spy = vi.spyOn(window, 'setTimeout').mockImplementation(((
      fn: () => void,
      ms?: number,
    ) => {
      // 只截住补发请求的超时计时器，其余照常
      if (ms === CONFIG_TIMEOUTS.deadletterReplay) {
        fire.push(fn)
        return 0
      }
      return realSetTimeout.call(window, fn, ms)
    }) as typeof window.setTimeout)
    cleanup.push(() => spy.mockRestore())
    let armed = 0
    routes.set(`POST /admin/api/deadletters/${FAILED.id}/replay`, () => {
      // 模拟等满了：触发补发请求自己的超时
      const timers = fire.splice(0)
      armed = timers.length
      timers.forEach((fn) => fn())
      throw new DOMException('aborted', 'AbortError')
    })
    const wrapper = await mountInbox()
    const listCalls = requests.length

    await row(wrapper, FAILED.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()

    // 后端补发最多等 100 秒；前端按这个更长的时限等
    expect(armed).toBe(1)
    expect(CONFIG_TIMEOUTS.deadletterReplay).toBeGreaterThan(100_000)
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.warn.mock.calls[0]?.[0]).toContain('TG')
    expect(requests.slice(listCalls).filter((r) => r.startsWith(LIST))).toHaveLength(1)
  })

  it('补发时网络断了：同样提醒先核对，不说「失败」', async () => {
    routes.set(`POST /admin/api/deadletters/${FAILED.id}/replay`, () => {
      throw new TypeError('Failed to fetch')
    })
    const wrapper = await mountInbox()

    await row(wrapper, FAILED.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()

    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.warn.mock.calls[0]?.[0]).toContain('TG')
  })

  it('标记时记录已被清理（404）：提示一下并刷新，不报「标记失败」', async () => {
    routes.set(`POST /admin/api/deadletters/${UNKNOWN.id}/dismiss`, () => {
      current = [FAILED]
      return {
        status: 404,
        body: {
          success: false,
          data: null,
          error: { code: 'DEADLETTER_NOT_FOUND', message: '找不到这条死信，可能已被清理' },
        },
      }
    })
    const wrapper = await mountInbox()

    await row(wrapper, UNKNOWN.id).get('[data-action="dismiss-deadletter"]').trigger('click')
    await flushPromises()

    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenCalledWith('找不到这条死信，可能已被清理')
    expect(wrapper.find(`[data-deadletter="${UNKNOWN.id}"]`).exists()).toBe(false)
  })

  it('标记失败（服务出错）：报错，这一条留着', async () => {
    routes.set(`POST /admin/api/deadletters/${UNKNOWN.id}/dismiss`, () => ({
      status: 500,
      body: { success: false, data: null, error: { code: 'INTERNAL_ERROR', message: '服务异常' } },
    }))
    const wrapper = await mountInbox()

    await row(wrapper, UNKNOWN.id).get('[data-action="dismiss-deadletter"]').trigger('click')
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('标记失败'))
    expect(wrapper.find(`[data-deadletter="${UNKNOWN.id}"]`).exists()).toBe(true)
  })

  it('标记已处理：不补发，刷新后不再显示', async () => {
    let dismissed = 0
    routes.set(`POST /admin/api/deadletters/${UNKNOWN.id}/dismiss`, () => {
      dismissed += 1
      current = [FAILED]
      return ok(null)
    })
    const wrapper = await mountInbox()

    await row(wrapper, UNKNOWN.id).get('[data-action="dismiss-deadletter"]').trigger('click')
    await flushPromises()

    expect(dismissed).toBe(1)
    expect(wrapper.find(`[data-deadletter="${UNKNOWN.id}"]`).exists()).toBe(false)
  })

  it('处理完刷新列表时，左侧「通知器」上的条数跟着变', async () => {
    routes.set(`POST /admin/api/deadletters/${UNKNOWN.id}/dismiss`, () => {
      current = [FAILED]
      return ok(null)
    })
    const pinia = createPinia()
    const wrapper = mount(DeadletterInbox, {
      global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
    })
    const store = useConfigStore(pinia)
    cleanup.push(() => {
      wrapper.unmount()
      store.dispose()
    })
    await flushPromises()
    expect(store.deadletterPending).toBe(2)

    await row(wrapper, UNKNOWN.id).get('[data-action="dismiss-deadletter"]').trigger('click')
    await flushPromises()

    expect(store.deadletterPending).toBe(1)
  })

  it('没有可补发内容的只给「标记已处理」；「显示已处理」能看到处理过的', async () => {
    current = [NOTHING]
    const wrapper = await mountInbox()
    expect(row(wrapper, NOTHING.id).find('[data-action="replay-deadletter"]').exists()).toBe(false)
    expect(row(wrapper, NOTHING.id).find('[data-action="dismiss-deadletter"]').exists()).toBe(true)

    current = []
    await wrapper.get('[data-action="toggle-handled-deadletters"]').trigger('click')
    await flushPromises()

    expect(requests.at(-1)).toContain('include_handled=1')
    expect(row(wrapper, NOTHING.id).text()).toContain('已标记处理')
    expect(row(wrapper, NOTHING.id).find('[data-action="dismiss-deadletter"]').exists()).toBe(false)
  })
})

describe('DeadletterInbox：只发出去一部分的通知', () => {
  it('列表里说明前面的部分已经发出去了、补发只发剩下的', async () => {
    current = [PARTIAL, UNKNOWN]
    const wrapper = await mountInbox()

    expect(row(wrapper, PARTIAL.id).get('[data-role="partial-sent"]').text()).toContain(
      '前面的部分已经发出去了，补发只发剩下的',
    )
    expect(row(wrapper, UNKNOWN.id).find('[data-role="partial-sent"]').exists()).toBe(false)
  })

  it('补发又只发出去一部分：提醒剩下的另记成了一条，刷新后列表里是新的那条', async () => {
    const REST = { ...PARTIAL, id: '20261031:0:eeeeeeeeeeee' }
    current = [PARTIAL]
    routes.set(`POST /admin/api/deadletters/${PARTIAL.id}/replay`, () => {
      current = [REST]
      return conflict(
        'DEADLETTER_PARTIALLY_RESENT',
        '补发时前面的部分已经发出去了，后面的没发成：剩下的部分已另记成一条，列表里只补发它就行',
      )
    })
    const wrapper = await mountInbox()

    await row(wrapper, PARTIAL.id).get('[data-action="replay-deadletter"]').trigger('click')
    await flushPromises()

    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.warn).toHaveBeenCalledWith(expect.stringContaining('剩下的部分已另记成一条'), {
      duration: 8000,
    })
    expect(wrapper.find(`[data-deadletter="${PARTIAL.id}"]`).exists()).toBe(false)
    expect(wrapper.find(`[data-deadletter="${REST.id}"]`).exists()).toBe(true)
  })

  it('处理过的显示「已补发一部分」', async () => {
    current = [{ ...PARTIAL, handled: { action: 'partially_resent', user: 'admin', at: 1 } }]
    const wrapper = await mountInbox()

    expect(row(wrapper, PARTIAL.id).get('.dl-handled').text()).toContain('已补发一部分')
  })
})

describe('ServiceRail 死信角标', () => {
  async function railWith(pending: number): Promise<VueWrapper> {
    const pinia = createPinia()
    const wrapper = mount(ServiceRail, {
      global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
    })
    // store 的 setup 里要 inject ApiClient，只能在组件挂载后取
    const store = useConfigStore(pinia)
    store.deadletterPending = pending
    cleanup.push(() => {
      wrapper.unmount()
      store.dispose()
    })
    await flushPromises()
    return wrapper
  }

  it('有待处理的死信：只在「通知器」上显示条数', async () => {
    const wrapper = await railWith(3)

    const badges = wrapper.findAll('[data-role="deadletter-badge"]')
    expect(badges).toHaveLength(1)
    expect(badges[0]!.text()).toBe('3')
    expect(
      wrapper.get('[data-service="notifier"]').find('[data-role="deadletter-badge"]').exists(),
    ).toBe(true)
  })

  it('没有就不显示；太多显示 99+', async () => {
    expect((await railWith(0)).find('[data-role="deadletter-badge"]').exists()).toBe(false)
    expect((await railWith(120)).get('[data-role="deadletter-badge"]').text()).toBe('99+')
  })
})
