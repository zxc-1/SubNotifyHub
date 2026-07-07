// tests/unit/features/crawler/tasks-dashboard-source.test.ts — 图例/DB源展示走集中 sourceLabel

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const dashState = ref({
  range: 'month',
  view: 'sources',
  data: { daily: [], rhythm: [], live_run: null, sections: [] },
  dbSource: 'sehuatang',
  dbStock: [],
  loading: false,
  error: null,
})
const tasksState = ref({ items: [] })

const storeState = {
  dash: dashState,
  tasks: tasksState,
  loadDashboard: vi.fn(),
  loadDbStock: vi.fn(),
  setDashRange: vi.fn(),
  setDbSource: vi.fn(),
  setDashView: vi.fn(),
}

vi.mock('@/features/crawler/store', () => ({
  useCrawlerStore: () => storeState,
}))

const TasksDashboard = (await import('@/features/crawler/components/TasksDashboard.vue')).default

function mountDash() {
  return mount(TasksDashboard, {
    global: { stubs: { AreaChart: true } },
  })
}

describe('TasksDashboard 来源展示集中化', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('图例来源使用集中 sourceLabel（SHT / T66Y / X1080X）', () => {
    const wrapper = mountDash()
    const legend = wrapper.get('#stackLegend')
    expect(legend.text()).toContain('SHT')
    expect(legend.text()).toContain('T66Y')
    expect(legend.text()).toContain('X1080X')
  })

  it('DB 库存来源切换项 value 用 canonical，label 走集中 sourceLabel', () => {
    const wrapper = mountDash()
    const btns = wrapper.findAll('#dbSourceSwitch button')
    // SHT 项 value 必须是 canonical sehuatang（与 store 默认 dbSource 一致），不再用旧 alias sht
    const shtBtn = btns.find((b) => b.text() === 'SHT')
    expect(shtBtn).toBeTruthy()
    expect(shtBtn!.attributes('data-source')).toBe('sehuatang')
    expect(btns.find((b) => b.attributes('data-source') === 'sht')).toBeUndefined()
  })

  it('默认 dbSource=sehuatang 时 SHT 按钮高亮（active 严格相等命中 canonical）', () => {
    const wrapper = mountDash()
    const shtBtn = wrapper.findAll('#dbSourceSwitch button').find((b) => b.text() === 'SHT')
    expect(shtBtn!.classes()).toContain('active')
  })
})
