// 通知器面板的原生卡片：原生通知能不能发（四种状态）、哪些渠道收不到、测试推送（受理后查投递结果）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import NativeNotifyCard from '@/features/config/components/native/NativeNotifyCard.vue'
import type { NotificationStatus } from '@/types/media'
import { makeCapabilities, makeDelivery, makeFeatures } from '../../../fixtures/media/jobs'
import { makeNotificationStatus } from '../../../fixtures/media/integrations'
import { fail, ok, routeFetch, writes, type Handler } from './native-fetch'

const fetchMock = vi.fn<typeof fetch>()
const STATUS = '/api/media/config-tools/notifications/status'
const TEST = '/api/media/config-tools/notifications/test'

function setup(
  status: NotificationStatus,
  routes: Record<string, Handler> = {},
  unsupported: string[] = [],
) {
  const features = makeFeatures({
    notifications: {
      available: status.telegram.state === 'ready',
      reason: status.telegram.state === 'ready' ? null : 'NOTIFICATION_DRY_RUN',
      actions: status.telegram.state === 'ready' ? ['test'] : [],
      supports_images: false,
      tracked_channels: status.telegram.state === 'ready' ? ['telegram'] : [],
      unsupported_channels: unsupported,
    },
  })
  const calls = routeFetch(fetchMock, {
    'GET /api/media/capabilities': () => ok(makeCapabilities({ features })),
    [`GET ${STATUS}`]: () => ok(status),
    ...routes,
  })
  const w = mount(NativeNotifyCard, {
    global: {
      plugins: [createPinia()],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { RouterLink: RouterLinkStub },
    },
  })
  return { w, calls }
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear()
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('NativeNotifyCard', () => {
  it.each([
    ['ready', '能发', 'ok', '通过 Telegram Bot 发'],
    ['dry_run', '演练模式', 'warn', '不会真的发出去'],
    ['unconfigured', '没配 Bot', 'warn', '还没配 Telegram Bot 的 Token 和收件 Chat ID'],
    ['disabled', '没开 Telegram', 'idle', '通知渠道里没开 Telegram'],
  ] as const)('%s：徽标「%s」，写明原因', async (state, badge, tone, note) => {
    const { w } = setup(makeNotificationStatus(state))
    await flushPromises()
    expect(w.get('.cfg-badge').text()).toBe(badge)
    expect(w.get('.cfg-badge').attributes('data-tone')).toBe(tone)
    expect(w.text()).toContain(note)
  })

  it('能发和演练模式下可以测试推送；没配 Bot、没开 Telegram 时不能点', async () => {
    for (const state of ['ready', 'dry_run'] as const) {
      const { w } = setup(makeNotificationStatus(state))
      await flushPromises()
      expect(w.get('[data-action="test"]').attributes('disabled')).toBeUndefined()
    }
    for (const state of ['unconfigured', 'disabled'] as const) {
      const { w } = setup(makeNotificationStatus(state))
      await flushPromises()
      expect(w.get('[data-action="test"]').attributes('disabled')).toBeDefined()
    }
  })

  it('配了不支持送达回执的渠道：写明原生通知不会发到那里', async () => {
    const { w } = setup(makeNotificationStatus('ready'), {}, ['bark', 'serverchan'])
    await flushPromises()
    expect(w.get('[data-role="unsupported"]').text()).toContain('bark、serverchan')
  })

  it('测试推送：受理后每 2 秒查一次投递，到终态就停，写出结果', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let polls = 0
    const { w, calls } = setup(makeNotificationStatus('ready'), {
      [`POST ${TEST}`]: () => ok({ event_id: 'evt_1', revision: 1, state: 'pending' }, 202),
      'GET /api/media/deliveries/evt_1': () =>
        ok(
          makeDelivery({
            event_id: 'evt_1',
            kind: 'notify',
            state: polls++ === 0 ? 'dispatching' : 'sent',
          }),
        ),
    })
    await flushPromises()
    await w.get('[data-action="test"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0]).toMatchObject({ method: 'POST', path: TEST, body: { channel: 'all' } })
    expect(w.get('[data-role="test-result"]').text()).toContain('已受理，正在发')

    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(w.get('[data-role="test-result"]').text()).toContain('发送中')
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(w.get('[data-role="test-result"]').text()).toContain('测试推送已送达')
    await vi.advanceTimersByTimeAsync(10000)
    await flushPromises()
    expect(calls.filter((c) => c.path === '/api/media/deliveries/evt_1')).toHaveLength(2)
    expect(w.find('[data-role="test-result"] a').exists()).toBe(true)
  })

  it('测试推送失败：写出原因；演练模式写未实际发送', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const failed = setup(makeNotificationStatus('ready'), {
      [`POST ${TEST}`]: () => ok({ event_id: 'evt_2', revision: 1, state: 'pending' }, 202),
      'GET /api/media/deliveries/evt_2': () =>
        ok(
          makeDelivery({
            event_id: 'evt_2',
            kind: 'notify',
            state: 'failed',
            error: { code: 'TELEGRAM_RATE_LIMITED', message: 'Telegram 登录请求太频繁，稍后再试' },
          }),
        ),
    })
    await flushPromises()
    await failed.w.get('[data-action="test"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(failed.w.get('[data-role="test-result"]').text()).toContain(
      '测试推送没发出去：Telegram 登录请求太频繁，稍后再试',
    )

    const dry = setup(makeNotificationStatus('dry_run'), {
      [`POST ${TEST}`]: () => ok({ event_id: 'evt_3', revision: 1, state: 'pending' }, 202),
      'GET /api/media/deliveries/evt_3': () =>
        ok(makeDelivery({ event_id: 'evt_3', kind: 'notify', state: 'skipped' })),
    })
    await flushPromises()
    await dry.w.get('[data-action="test"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(dry.w.get('[data-role="test-result"]').text()).toContain('没有实际发送')
    // 未实际发送也是终态：不再查
    await vi.advanceTimersByTimeAsync(10000)
    await flushPromises()
    expect(dry.calls.filter((c) => c.path === '/api/media/deliveries/evt_3')).toHaveLength(1)
  })

  it('查了 15 次还没结果：不再查，写明去投递记录看', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { w, calls } = setup(makeNotificationStatus('ready'), {
      [`POST ${TEST}`]: () => ok({ event_id: 'evt_4', revision: 1, state: 'pending' }, 202),
      'GET /api/media/deliveries/evt_4': () =>
        ok(makeDelivery({ event_id: 'evt_4', kind: 'notify', state: 'pending' })),
    })
    await flushPromises()
    await w.get('[data-action="test"]').trigger('click')
    await flushPromises()
    for (let i = 0; i < 20; i++) {
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()
    }
    expect(calls.filter((c) => c.path === '/api/media/deliveries/evt_4')).toHaveLength(15)
    expect(w.get('[data-role="test-result"]').text()).toContain('还在发送')
  })

  it('卸载以后不再查', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { w, calls } = setup(makeNotificationStatus('ready'), {
      [`POST ${TEST}`]: () => ok({ event_id: 'evt_5', revision: 1, state: 'pending' }, 202),
      'GET /api/media/deliveries/evt_5': () =>
        ok(makeDelivery({ event_id: 'evt_5', kind: 'notify', state: 'pending' })),
    })
    await flushPromises()
    await w.get('[data-action="test"]').trigger('click')
    await flushPromises()
    w.unmount()
    await vi.advanceTimersByTimeAsync(10000)
    await flushPromises()
    expect(calls.filter((c) => c.path === '/api/media/deliveries/evt_5')).toHaveLength(0)
  })

  it.each([
    ['读回来', true],
    ['读失败', false],
  ])('卸载时正好在查（%s）：之后不再查', async (_name, resolves) => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let release: () => void = () => {}
    const { w, calls } = setup(makeNotificationStatus('ready'), {
      [`POST ${TEST}`]: () => ok({ event_id: 'evt_7', revision: 1, state: 'pending' }, 202),
      'GET /api/media/deliveries/evt_7': () =>
        new Promise<Response>((resolve, reject) => {
          release = () =>
            resolves
              ? resolve(ok(makeDelivery({ event_id: 'evt_7', kind: 'notify', state: 'pending' })))
              : reject(new TypeError('Failed to fetch'))
        }),
    })
    await flushPromises()
    await w.get('[data-action="test"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(calls.filter((c) => c.path === '/api/media/deliveries/evt_7')).toHaveLength(1)
    w.unmount()
    release()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(10000)
    await flushPromises()
    expect(calls.filter((c) => c.path === '/api/media/deliveries/evt_7')).toHaveLength(1)
  })

  it('测试推送没收到结果：用同一个请求再试', async () => {
    let attempt = 0
    const { w, calls } = setup(makeNotificationStatus('ready'), {
      [`POST ${TEST}`]: () => {
        if (attempt++ === 0) throw new TypeError('Failed to fetch')
        return ok({ event_id: 'evt_6', revision: 1, state: 'pending' }, 202)
      },
      'GET /api/media/deliveries/evt_6': () =>
        ok(makeDelivery({ event_id: 'evt_6', kind: 'notify', state: 'sent' })),
    })
    await flushPromises()
    await w.get('[data-action="test"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('已经发出，但没收到结果')
    await w.get('[data-action="resend"]').trigger('click')
    await flushPromises()
    const sent = writes(calls)
    expect(sent[1].key).toBe(sent[0].key)
  })

  it('读不到状态：显示原因，可以重新读取', async () => {
    let reads = 0
    const { w } = setup(makeNotificationStatus('ready'), {
      [`GET ${STATUS}`]: () =>
        reads++ === 0
          ? fail('MEDIA_RUNTIME_UNAVAILABLE', '媒体工作流尚未就绪', 503)
          : ok(makeNotificationStatus('ready')),
    })
    await flushPromises()
    expect(w.text()).toContain('媒体工作流尚未就绪')
    await w.get('[data-action="reload"]').trigger('click')
    await flushPromises()
    expect(w.get('.cfg-badge').text()).toBe('能发')
  })
})
