import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { defineComponent, h, reactive, toRefs } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { ApiError } from '@/api/errors'
import { makeHealth } from '../../../fixtures/media/jobs'

const caps = reactive({ available: false })
const useFakeCaps = defineStore('caps-dashboard-test', () => ({ ...toRefs(caps) }))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))
const health = vi.fn()
vi.mock('@/api/media/system', () => ({ tryUseMediaSystemApi: () => ({ health }) }))

const { mediaBackendError, mediaBackendState, useMediaBackendCard } =
  await import('@/features/dashboard/mediaBackend')

describe('首页「媒体后端」卡片的状态', () => {
  it('就绪、没暂停、没待核实：在线，写正在跑几个任务', () => {
    expect(mediaBackendState(makeHealth({ job_counts: { running: 2 } }))).toMatchObject({
      status: 'online',
      detail: '2 个任务在跑',
    })
    expect(mediaBackendState(makeHealth({ job_counts: {} }))).toMatchObject({
      status: 'online',
      detail: '运行中',
    })
  })

  it('暂停领取、定时暂停、有待核实或过期租约：警告', () => {
    expect(mediaBackendState(makeHealth({ queue_paused: true })).detail).toBe('已暂停领取')
    expect(mediaBackendState(makeHealth({ scheduler_paused: true })).detail).toBe('定时已暂停')
    expect(mediaBackendState(makeHealth({ pending_unknown_count: 3 }))).toMatchObject({
      status: 'warning',
      detail: '3 项待核实',
    })
    expect(mediaBackendState(makeHealth({ stale_lease_count: 1 })).status).toBe('warning')
  })

  it('没就绪：离线，写后端给的原因', () => {
    const state = mediaBackendState(
      makeHealth({ backend_ready: false, backend_reason: 'DB_LOCKED' }),
    )
    expect(state).toMatchObject({ status: 'offline', detail: 'DB_LOCKED' })
  })

  it('503：离线，写成人话，错误码放提示里', () => {
    const err = new ApiError('媒体工作流当前不可用', 503, 'MEDIA_RUNTIME_UNAVAILABLE')
    expect(mediaBackendError(err)).toMatchObject({
      status: 'offline',
      detail: '原生媒体后端不可用',
      error: 'MEDIA_RUNTIME_UNAVAILABLE',
    })
  })
})

describe('useMediaBackendCard', () => {
  // 挂过的组件要卸掉：caps 是模块级共享的，留着的组件也会跟着请求 /health
  let wrapper: VueWrapper | null = null
  beforeEach(() => {
    setActivePinia(createPinia())
    caps.available = false
    health.mockReset()
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  function mountCard() {
    let card!: ReturnType<typeof useMediaBackendCard>
    wrapper = mount(
      defineComponent({
        setup() {
          card = useMediaBackendCard()
          return () => h('div')
        },
      }),
    )
    return card
  }

  it('原生不可用时不显示，也不请求 /health', async () => {
    const card = mountCard()
    await flushPromises()
    expect(card.visible.value).toBe(false)
    expect(health).not.toHaveBeenCalled()
  })

  it('可用后读 /health；刷新时遇到 503 就显示离线', async () => {
    health.mockResolvedValueOnce(makeHealth())
    const card = mountCard()
    caps.available = true
    await flushPromises()
    expect(card.visible.value).toBe(true)
    expect(card.state.value?.status).toBe('online')

    health.mockRejectedValueOnce(new ApiError('不可用', 503, 'MEDIA_RUNTIME_UNAVAILABLE'))
    await card.refresh()
    expect(card.state.value?.status).toBe('offline')
  })
})
