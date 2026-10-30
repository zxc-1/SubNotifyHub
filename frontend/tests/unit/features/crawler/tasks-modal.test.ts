// tests/unit/features/crawler/tasks-modal.test.ts —— 任务编辑弹窗：抓取页数默认值
// 新建任务应按来源的 default_page_limit 起步（后端默认 9 页），不能固定写 1 页；
// 编辑已有任务保留它保存的页数。只 mock API 与副作用，store 用真实实现。

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import type { Task } from '@/features/crawler/api'

const toast ={ success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn().mockResolvedValue(true) }) }))

const mockApi = {
  tasks: { upsert: vi.fn(), remove: vi.fn() },
}
vi.mock('@/features/crawler/api', () => ({ useCrawlerApi: () => mockApi, IMPORT_TIMEOUT_MS: 1 }))

const { useCrawlerStore } = await import('@/features/crawler/store')
const TasksModal = (await import('@/features/crawler/components/TasksModal.vue')).default

const META = {
  sources: [
    { id: 'sehuatang', label: '色花堂', sections: ['亚洲有码', 'FC2'], supports_page_limit: true, default_page_limit: 9, max_page_limit: 200 },
    { id: 't66y', label: 'T66Y', sections: ['技术讨论'], supports_page_limit: false, default_page_limit: 1, max_page_limit: 1 },
  ],
  sections_by_source: { sehuatang: ['亚洲有码', 'FC2'], t66y: ['技术讨论'] },
  defaults: { source: 'sehuatang', page_limit: 9 },
}

const SAVED_TASK: Task = {
  id: 't1',
  name: '每日有码新片',
  enabled: true,
  sources: ['sehuatang'],
  sections: ['亚洲有码'],
  sections_by_source: { sehuatang: ['亚洲有码'] },
  keywords: [],
  freq: 'daily',
  page_limit: 4,
}

function mountModal(task: Task | null) {
  return mount(TasksModal, {
    props: { open: true, task },
    global: { stubs: { teleport: true } },
  })
}

function pageLimit(wrapper: ReturnType<typeof mountModal>): string {
  return (wrapper.get('#taskPageLimit').element as HTMLInputElement).value
}

describe('TasksModal 抓取页数默认值', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    mockApi.tasks.upsert.mockImplementation(async (payload: Record<string, unknown>) => ({ ...payload, id: payload.id ?? 'new-1' }))
  })

  it('新建任务按默认来源的 default_page_limit 起步，并原样保存', async () => {
    useCrawlerStore().meta = META as never
    const wrapper = mountModal(null)
    await flushPromises()

    expect(pageLimit(wrapper)).toBe('9')
    await wrapper.get('#taskName').setValue('新任务')
    await wrapper.get('#btnSaveTask').trigger('click')
    await flushPromises()
    expect(mockApi.tasks.upsert).toHaveBeenCalledWith(expect.objectContaining({ sources: ['sehuatang'], page_limit: 9 }))
  })

  it('打开弹窗时 meta 还没加载完，加载后仍回到来源默认页数', async () => {
    const store = useCrawlerStore()
    const wrapper = mountModal(null)
    await flushPromises()

    store.meta = META as never
    await flushPromises()
    expect(pageLimit(wrapper)).toBe('9')
  })

  it('用户改过的页数不被默认值覆盖', async () => {
    useCrawlerStore().meta = META as never
    const wrapper = mountModal(null)
    await flushPromises()

    await wrapper.get('#taskPageLimit').setValue('5')
    await flushPromises()
    expect(pageLimit(wrapper)).toBe('5')
  })

  it('编辑已有任务保留它保存的页数', async () => {
    useCrawlerStore().meta = META as never
    const wrapper = mountModal(SAVED_TASK)
    await flushPromises()

    expect(pageLimit(wrapper)).toBe('4')
  })

  it('只选不支持分页的来源时固定 1 页', async () => {
    useCrawlerStore().meta = { ...META, defaults: { source: 't66y', page_limit: 1 } } as never
    const wrapper = mountModal(null)
    await flushPromises()

    expect(pageLimit(wrapper)).toBe('1')
  })
})

// 模板里中文之间的换行会被编译成一个空格（vue-template 的 whitespace: 'condense'），
// 「抓取」和来源标签之间多出一格、「的」前面却没有，句子读起来是断的。
describe('TasksModal 任务摘要句', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('「抓取」和来源标签之间不多出空格', async () => {
    useCrawlerStore().meta = META as never
    const wrapper = mountModal(SAVED_TASK)
    await flushPromises()

    const sentence = wrapper.get('.tm-sentence').element.textContent ?? ''
    expect(sentence).toContain('色花堂的亚洲有码')
    expect(sentence).not.toMatch(/抓取\s/)
  })
})
