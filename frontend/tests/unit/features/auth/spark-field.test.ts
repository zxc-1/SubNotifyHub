import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// 引擎被 mock,组件测试只关心生命周期(RAF 调度、清理、reduced-motion、emit)。
const engineInstances: FakeEngine[] = []

interface FakeEngine {
  resize: ReturnType<typeof vi.fn>
  step: ReturnType<typeof vi.fn>
  renderStill: ReturnType<typeof vi.fn>
  destroy: ReturnType<typeof vi.fn>
  filled: boolean
}

vi.mock('@/features/auth/spark/sparkEngine', () => ({
  createSparkEngine: vi.fn(() => {
    const engine: FakeEngine = {
      resize: vi.fn(),
      step: vi.fn(() => {
        engine.filled = true
      }),
      renderStill: vi.fn(),
      destroy: vi.fn(),
      filled: false,
    }
    engineInstances.push(engine)
    return engine
  }),
}))

let reduceMotion = false
function mockMatchMedia(): void {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((q: string) => ({
      matches: q.includes('reduce') ? reduceMotion : false,
      media: q,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
      onchange: null,
    })),
  )
}

async function importComponent() {
  return (await import('@/features/auth/spark/SparkField.vue')).default
}

describe('SparkField · lifecycle', () => {
  beforeEach(() => {
    engineInstances.length = 0
    reduceMotion = false
    mockMatchMedia()
    vi.spyOn(window, 'requestAnimationFrame').mockReturnValue(42)
    vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => undefined)
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('renders a canvas and creates the engine on mount', async () => {
    const SparkField = await importComponent()
    const wrapper = mount(SparkField, { props: { mode: 'background' }, attachTo: document.body })
    expect(wrapper.find('canvas').exists()).toBe(true)
    expect(engineInstances).toHaveLength(1)
    wrapper.unmount()
  })

  it('schedules requestAnimationFrame when motion is allowed', async () => {
    const SparkField = await importComponent()
    const wrapper = mount(SparkField, { props: { mode: 'background' }, attachTo: document.body })
    expect(window.requestAnimationFrame).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('cancels the animation frame and destroys the engine on unmount', async () => {
    const SparkField = await importComponent()
    const wrapper = mount(SparkField, { props: { mode: 'background' }, attachTo: document.body })
    wrapper.unmount()
    expect(window.cancelAnimationFrame).toHaveBeenCalled()
    expect(engineInstances[0]?.destroy).toHaveBeenCalled()
  })

  it('under prefers-reduced-motion: renders a still frame and does NOT schedule RAF', async () => {
    reduceMotion = true
    mockMatchMedia()
    const SparkField = await importComponent()
    const wrapper = mount(SparkField, { props: { mode: 'background' }, attachTo: document.body })
    expect(engineInstances[0]?.renderStill).toHaveBeenCalled()
    expect(window.requestAnimationFrame).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('mode=intro emits "filled" once after the engine reports filled', async () => {
    const SparkField = await importComponent()
    const wrapper = mount(SparkField, { props: { mode: 'intro' }, attachTo: document.body })
    const rafMock = window.requestAnimationFrame as unknown as ReturnType<typeof vi.fn>
    const frame = rafMock.mock.calls[0]?.[0] as (t: number) => void
    expect(typeof frame).toBe('function')
    frame(0)
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('filled')).toBeTruthy()
    expect(wrapper.emitted('filled')).toHaveLength(1)
    wrapper.unmount()
  })

  it('pauses (cancels RAF) when the document becomes hidden', async () => {
    const SparkField = await importComponent()
    const wrapper = mount(SparkField, { props: { mode: 'background' }, attachTo: document.body })
    ;(window.cancelAnimationFrame as unknown as ReturnType<typeof vi.fn>).mockClear()
    Object.defineProperty(document, 'hidden', { value: true, configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
    await wrapper.vm.$nextTick()
    expect(window.cancelAnimationFrame).toHaveBeenCalled()
    Object.defineProperty(document, 'hidden', { value: false, configurable: true })
    wrapper.unmount()
  })
})
