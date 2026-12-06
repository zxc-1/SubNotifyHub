// Emby 原生卡片：读设置和同步状态、只交改过的字段、开同步删除云盘文件先确认、
// 版本冲突重读后保留改动、没收到结果用同一个请求再试、核对服务器、立即同步。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import NativeEmbyCard from '@/features/config/components/native/NativeEmbyCard.vue'
import type { EmbyServerView } from '@/types/media'
import { makeHealth } from '../../../fixtures/media/jobs'
import {
  makeEmbyServer,
  makeEmbySync,
  makeUnsavedEmbyServer,
} from '../../../fixtures/media/integrations'
import { fail, ok, routeFetch, writes, type Handler } from './native-fetch'

const fetchMock = vi.fn<typeof fetch>()
const SERVER = '/api/media/emby/server'

function health() {
  return makeHealth({
    emby_sync: {
      active: true,
      last_tick_at: new Date(Date.now() - 120_000).toISOString(),
      error_code: null,
      results: [{ server_id: 'f3a9c1e2d4b54c0d8e7f6a5b4c3d2e1f', scanned: 1280, observed: 42 }],
    },
  })
}

function setup(view: EmbyServerView, routes: Record<string, Handler> = {}) {
  const calls = routeFetch(fetchMock, {
    [`GET ${SERVER}`]: () => ok(view),
    'GET /api/media/health': () => ok(health()),
    ...routes,
  })
  const w = mount(NativeEmbyCard, {
    global: {
      plugins: [createPinia()],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  return { w, calls }
}

const sw = (w: ReturnType<typeof setup>['w'], field: string) =>
  w.get(`[data-field="native-emby-${field}"]`)

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear()
})
afterEach(() => {
  useConfirm().answer(false)
  useToast().items.splice(0)
  vi.unstubAllGlobals()
})

describe('NativeEmbyCard', () => {
  it('读出设置：已接管、勾选的事件、合并秒数、同步状态', async () => {
    const { w } = setup(makeEmbyServer())
    await flushPromises()
    expect(w.get('.cfg-badge').text()).toBe('已接管')
    expect(sw(w, 'enabled').attributes('aria-checked')).toBe('true')
    const checked = w.findAll('[data-event]').filter((e) => (e.element as HTMLInputElement).checked)
    expect(checked.map((e) => e.attributes('data-event'))).toEqual([
      'library.new',
      'playback.start',
      'playback.stop',
      'playback.pause',
    ])
    expect((w.get('#native-emby-seconds').element as HTMLInputElement).value).toBe('15')
    expect(w.get('[data-role="sync"]').text()).toContain('2 分钟前：读了 1280 个条目，对上 42 个')
    expect(w.get('[data-role="revision"]').text()).toBe('版本 3')
  })

  it('没配 Emby 地址和 Key 时写原因，保存不了', async () => {
    const { w } = setup(makeUnsavedEmbyServer({ configured: false, url: '' }))
    await flushPromises()
    expect(w.text()).toContain('先在上面填好 Emby 地址和 API Key 并保存')
    await sw(w, 'enabled').trigger('click')
    expect(w.get('[data-action="save"]').attributes('disabled')).toBeDefined()
  })

  it('没改时不能保存；改了只交改过的字段，带现在的版本号；保存后换成新版本', async () => {
    const view = makeEmbyServer()
    const saved = makeEmbyServer({ revision: 4, notifications: false, events: ['library.new'] })
    const { w, calls } = setup(view, { [`PATCH ${SERVER}`]: () => ok(saved) })
    await flushPromises()
    expect(w.get('[data-action="save"]').attributes('disabled')).toBeDefined()

    await w.get('[data-event="playback.start"]').setValue(false)
    await w.get('[data-event="playback.stop"]').setValue(false)
    await w.get('[data-event="playback.pause"]').setValue(false)
    await sw(w, 'notifications').trigger('click')
    await w.get('[data-action="save"]').trigger('click')
    await flushPromises()

    expect(writes(calls)).toHaveLength(1)
    expect(writes(calls)[0]).toMatchObject({
      method: 'PATCH',
      path: SERVER,
      body: { expected_revision: 3, notifications: false, events: ['library.new'] },
    })
    expect(writes(calls)[0].key).toBeTruthy()
    expect(w.get('[data-role="revision"]').text()).toBe('版本 4')
    expect(w.get('[data-action="save"]').attributes('disabled')).toBeDefined()
    expect(useToast().items.map((t) => t.message)).toContain('已保存 Emby 原生设置')
  })

  it('关掉通知时事件不能勾；开着合并时秒数要合法才能保存', async () => {
    const { w, calls } = setup(makeEmbyServer())
    await flushPromises()
    await sw(w, 'notifications').trigger('click')
    expect(w.get('[data-event="library.new"]').attributes('disabled')).toBeDefined()

    await w.get('#native-emby-seconds').setValue('0')
    await w.get('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('填 1 到 3600 之间的整数秒')
    expect(writes(calls)).toHaveLength(0)

    // 关掉合并，秒数框就不显示了
    await sw(w, 'merge').trigger('click')
    expect(w.find('#native-emby-seconds').exists()).toBe(false)
  })

  it('打开「同步删除云盘文件」：保存前要确认，取消就不发', async () => {
    const { w, calls } = setup(makeEmbyServer(), {
      [`PATCH ${SERVER}`]: () => ok(makeEmbyServer({ revision: 4, delete_cloud: true })),
    })
    await flushPromises()
    await sw(w, 'delete_cloud').trigger('click')
    const { state, answer } = useConfirm()
    void w.get('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(state.open).toBe(true)
    expect(state.title).toBe('同步删除云盘文件？')
    answer(false)
    await flushPromises()
    expect(writes(calls)).toHaveLength(0)

    void w.get('[data-action="save"]').trigger('click')
    await flushPromises()
    answer(true)
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ expected_revision: 3, delete_cloud: true })
  })

  it('版本冲突：重读，别处改的换成新的，自己改的留着，两边都改的写出来', async () => {
    let reads = 0
    const { w, calls } = setup(makeEmbyServer(), {
      [`GET ${SERVER}`]: () =>
        ok(
          reads++ === 0
            ? makeEmbyServer()
            : makeEmbyServer({ revision: 5, delete_strm: true, notifications: false }),
        ),
      [`PATCH ${SERVER}`]: () => fail('REVISION_CONFLICT', 'Emby 服务器配置已更新'),
    })
    await flushPromises()
    await sw(w, 'notifications').trigger('click') // 自己关了通知（别处也关了，一样）
    await sw(w, 'merge').trigger('click') // 自己关了合并（别处没动）
    await w.get('[data-action="save"]').trigger('click')
    await flushPromises()

    expect(w.text()).toContain('设置刚被别处改过，已经重新读取')
    expect(w.get('[data-role="revision"]').text()).toBe('版本 5')
    // 别处打开的同步删除 STRM 换成新的；自己关的合并留着
    expect(sw(w, 'delete_strm').attributes('aria-checked')).toBe('true')
    expect(sw(w, 'merge').attributes('aria-checked')).toBe('false')
    await w.get('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[1].body).toEqual({ expected_revision: 5, aggregate_seconds: 0 })
  })

  it('两边都改了同一项、改得不一样：提示会用自己的', async () => {
    let reads = 0
    const { w } = setup(makeEmbyServer(), {
      [`GET ${SERVER}`]: () =>
        ok(
          reads++ === 0 ? makeEmbyServer() : makeEmbyServer({ revision: 5, aggregate_seconds: 60 }),
        ),
      [`PATCH ${SERVER}`]: () => fail('REVISION_CONFLICT', 'Emby 服务器配置已更新'),
    })
    await flushPromises()
    await w.get('#native-emby-seconds').setValue('30')
    await w.get('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('这几项两边都改了，会用你的：合并等待')
    expect((w.get('#native-emby-seconds').element as HTMLInputElement).value).toBe('30')
  })

  it('没收到结果：顶部提示，用同一个请求再试', async () => {
    let attempt = 0
    const { w, calls } = setup(makeEmbyServer(), {
      [`PATCH ${SERVER}`]: () => {
        if (attempt++ === 0) throw new TypeError('Failed to fetch')
        return ok(makeEmbyServer({ revision: 4, delete_strm: true }))
      },
    })
    await flushPromises()
    await sw(w, 'delete_strm').trigger('click')
    await w.get('[data-action="save"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('已经发出，但没收到结果')
    await w.get('[data-action="resend"]').trigger('click')
    await flushPromises()
    const sent = writes(calls)
    expect(sent).toHaveLength(2)
    expect(sent[1].key).toBe(sent[0].key)
    expect(w.text()).not.toContain('已经发出，但没收到结果')
    expect(w.get('[data-role="revision"]').text()).toBe('版本 4')
  })

  it('核对服务器：还是那台就提示；换了一台写明保存会改绑', async () => {
    const { w, calls } = setup(makeEmbyServer(), {
      [`POST ${SERVER}/verify`]: () => ok(makeEmbyServer()),
    })
    await flushPromises()
    await w.get('[data-action="verify"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({ expected_revision: 3 })
    expect(useToast().items.map((t) => t.message)).toContain('核对过了：还是绑定的那台 Emby')

    const other = setup(makeEmbyServer(), {
      [`POST ${SERVER}/verify`]: () => fail('ACCOUNT_IDENTITY_CHANGED', 'Emby 服务器身份已改变'),
    })
    await flushPromises()
    await other.w.get('[data-action="verify"]').trigger('click')
    await flushPromises()
    expect(other.w.text()).toContain('现在连到另一台 Emby')
  })

  it('保存后输入框换成后端存下的值（秒数去掉前导零）', async () => {
    const { w } = setup(makeEmbyServer(), {
      [`PATCH ${SERVER}`]: () => ok(makeEmbyServer({ revision: 4, aggregate_seconds: 30 })),
    })
    await flushPromises()
    await w.get('#native-emby-seconds').setValue('030')
    await w.get('[data-action="save"]').trigger('click')
    await flushPromises()
    expect((w.get('#native-emby-seconds').element as HTMLInputElement).value).toBe('30')
  })

  it('停用中可以核对，不能立即同步', async () => {
    const { w } = setup(makeEmbyServer({ enabled: false }))
    await flushPromises()
    expect(w.get('[data-action="verify"]').attributes('disabled')).toBeUndefined()
    expect(w.get('[data-action="sync"]').attributes('disabled')).toBeDefined()
  })

  it('没保存过不能核对和同步；同步删除都关着时说明不用同步', async () => {
    const { w } = setup(makeUnsavedEmbyServer())
    await flushPromises()
    expect(w.get('[data-action="verify"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-action="sync"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-role="sync"]').text()).toContain('开了同步删除才需要')
    expect(w.get('[data-role="revision"]').text()).toBe('还没保存过')
  })

  it('立即同步：报读了多少、对上多少，再刷新同步状态', async () => {
    const view = makeEmbyServer({ delete_strm: true })
    const { w, calls } = setup(view, {
      [`POST ${SERVER}/sync-items`]: () => ok(makeEmbySync({ scanned: 10, observed: 3 })),
    })
    await flushPromises()
    await w.get('[data-action="sync"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0]).toMatchObject({
      path: `${SERVER}/sync-items`,
      body: { expected_revision: 3 },
    })
    expect(useToast().items.map((t) => t.message)).toContain(
      '读了 10 个条目，对上 3 个本项目生成的 STRM',
    )
    expect(calls.filter((c) => c.path === '/api/media/health')).toHaveLength(2)
  })

  it('读不到设置：显示原因，可以重新读取', async () => {
    let reads = 0
    const { w } = setup(makeEmbyServer(), {
      [`GET ${SERVER}`]: () =>
        reads++ === 0
          ? fail('MEDIA_RUNTIME_UNAVAILABLE', '媒体工作流尚未就绪', 503)
          : ok(makeEmbyServer()),
    })
    await flushPromises()
    expect(w.text()).toContain('媒体工作流尚未就绪')
    await w.get('[data-action="reload"]').trigger('click')
    await flushPromises()
    expect(w.get('.cfg-badge').text()).toBe('已接管')
  })
})
