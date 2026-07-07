// tests/unit/features/crawler/tasks-table-source.test.ts — 任务行来源展示走集中 sourceLabel

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
vi.mock('@/composables/useConfirm', () => ({
  useConfirm: () => ({ confirm: vi.fn().mockResolvedValue(true), state: {}, answer: vi.fn() }),
}))
vi.mock('@/composables/useDebouncedSync', () => ({
  useDebouncedSync: (read: () => string, write: (v: string) => void) => ({
    model: read(),
    flush: () => write(read()),
  }),
}))

const oneTask = {
  id: 't1',
  name: '任务1',
  enabled: true,
  sources: ['sehuatang', 'x1080x'],
  sections: ['高清'],
  freq: 'daily',
}

const tasksState = ref({
  items: [oneTask],
  search: '',
  page: 1,
  pageSize: 20,
  filterStatus: '',
  loading: false,
  error: '',
  selected: new Set<string>(),
})

const storeState = {
  tasks: tasksState,
  filteredTasks: ref([oneTask]),
  pagedTasks: ref([oneTask]),
  tasksTotalPages: ref(1),
  setTasksSearch: vi.fn(),
  setTasksPage: vi.fn(),
  toggleTask: vi.fn(),
  runTask: vi.fn(),
  deleteTask: vi.fn(),
}

vi.mock('@/features/crawler/store', () => ({
  useCrawlerStore: () => storeState,
}))

const TasksTable = (await import('@/features/crawler/components/TasksTable.vue')).default

describe('TasksTable 来源展示', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('任务行来源使用集中 sourceLabel（SHT / X1080X），不裸显示 canonical id', () => {
    const wrapper = mount(TasksTable, {
      global: { stubs: { Icon: true, RouterLink: true } },
    })
    const sources = wrapper.get('.row-sources').text()
    expect(sources).toContain('SHT')
    expect(sources).toContain('X1080X')
    expect(sources).not.toContain('sehuatang')
  })
})
