// tests/unit/features/crawler/crawler-import-modal.test.ts — 导入向导状态机
// 覆盖状态：idle -> previewing -> previewReady/previewBlocked/previewError
//          -> submitting -> polling -> done/applyError
// 以及轮询：setInterval 拉 jobStatus、终态停轮询、传输错误重试阈值、401、job not found、abort 上传。

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import { AbortError, ApiError, NetworkError } from '@/api/errors'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

// 状态机/轮询已上移到 crawler store，modal 是其瘦身视图。测试改为经 store 驱动同一 api mock：
// 断言口径（data-test/emit/轮询行为）完全不变，仅需补 Pinia + store 依赖（appStore/useWebSocket）。
const mockMarkSynced = vi.fn()
const mockOnRefresh = vi.fn(() => vi.fn())
vi.mock('@/stores/app', () => ({
  useAppStore: () => ({ markSynced: mockMarkSynced, onRefresh: mockOnRefresh }),
}))
const wsState = reactive({ connected: true, degraded: false })
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: wsState,
    subscribe: vi.fn(() => vi.fn()),
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))

// 受控 mock crawler api：imports.preview/apply/jobStatus/active + posters.clearCache。
// active 供 store rehydrate（本套用例不触发，给默认 inactive 兜底）。
const imports = {
  preview: vi.fn(),
  apply: vi.fn(),
  jobStatus: vi.fn(),
  active: vi.fn().mockResolvedValue({ active: false, job: null }),
}
const posters = { clearCache: vi.fn() }
vi.mock('@/features/crawler/api', () => ({
  useCrawlerApi: () => ({ imports, posters }),
  IMPORT_TIMEOUT_MS: 15 * 60 * 1000,
}))

const CrawlerImportModal = (
  await import('@/features/crawler/components/CrawlerImportModal.vue')
).default
const { useCrawlerStore } = await import('@/features/crawler/store')

function mountModal() {
  setActivePinia(createPinia())
  return mount(CrawlerImportModal, {
    props: { open: true },
    global: { stubs: { teleport: true } },
  })
}

function makeFile(name = 'nsfw.db'): File {
  return new File(['x'], name, { type: 'application/octet-stream' })
}

// 通过组件内 file input 选择文件。
async function selectFile(wrapper: ReturnType<typeof mountModal>, file = makeFile()) {
  const input = wrapper.get('[data-test="import-file"]')
  Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
  await input.trigger('change')
  await flushPromises()
}

function previewFixture(over: Record<string, unknown> = {}) {
  return {
    import_id: 'imp_1',
    file_name: 'nsfw.db',
    file_type: 'sqlite',
    file_size: 100,
    file_sha256: 'sha',
    expires_at: '2026-07-06T16:30:00Z',
    source_rows: 10,
    valid_rows: 10,
    invalid_rows: 0,
    insert_rows: 10,
    update_rows: 0,
    skip_rows: 0,
    stale_rows: 0,
    conflict_rows: 0,
    duplicate_identity_rows: 0,
    duplicate_source_magnet_groups: 0,
    current_article_rows: 0,
    sources: { sehuatang: 10 },
    warnings: [],
    errors: [],
    truncated_errors: false,
    ...over,
  }
}

function jobFixture(over: Record<string, unknown> = {}) {
  return {
    job_id: 'job_1',
    import_id: 'imp_1',
    status: 'queued',
    phase: null,
    progress_rows: 0,
    total_rows: null,
    started_at: null,
    finished_at: null,
    result: null,
    error: null,
    ...over,
  }
}

// preview 后台 job：上传返回 queued preview job（kind=preview），轮询 succeeded 时统计在 job.preview。
function previewJobFixture(over: Record<string, unknown> = {}) {
  return { ...jobFixture({ job_id: 'pjob_1' }), kind: 'preview', preview: null, ...over }
}

// 选文件 + 驱动 preview 后台 job 到终态：mock 上传返回 queued preview job、首轮轮询即 succeeded 带 preview 载荷。
// startPolling 的首次 pollOnce 是微任务（非定时器），flushPromises 即可驱动到 previewReady/previewBlocked，
// 无需推进 fake timers。apply 阶段的 jobStatus mock 由各用例在此之后追加（mockResolvedValueOnce 按序消费）。
async function selectFileWithPreview(
  wrapper: ReturnType<typeof mountModal>,
  previewData: Record<string, unknown>,
  file = makeFile(),
) {
  imports.preview.mockResolvedValueOnce(previewJobFixture({ status: 'queued' }))
  imports.jobStatus.mockResolvedValueOnce(
    previewJobFixture({ status: 'succeeded', phase: 'done', preview: previewData }),
  )
  await selectFile(wrapper, file)
  await flushPromises()
}

describe('CrawlerImportModal 状态机', () => {
  beforeEach(() => {
    // mockReset 同时清调用记录与实现，避免上一个用例的 mockResolvedValue/mockRejectedValue
    // 泄漏到后续用例（clearAllMocks 只清调用记录，不清持久实现）。
    imports.preview.mockReset()
    imports.apply.mockReset()
    imports.jobStatus.mockReset()
    posters.clearCache.mockReset()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('弹窗开关同步到 store.importModalOpen，供全局浮岛避让', async () => {
    const wrapper = mountModal()
    const store = useCrawlerStore()
    await flushPromises()
    expect(store.importModalOpen).toBe(true)

    await wrapper.setProps({ open: false })
    expect(store.importModalOpen).toBe(false)

    await wrapper.setProps({ open: true })
    wrapper.unmount()
    expect(store.importModalOpen).toBe(false)
  })

  it('说明导入入口支持当前 public.db、旧 nsfw.db 和 CSV', () => {
    const wrapper = mountModal()

    expect(wrapper.text()).toContain('public.db')
    expect(wrapper.text()).toContain('nsfw.db')
    expect(wrapper.text()).toContain('CSV')
  })

  it('idle 选择文件后进入 previewing 并调用 preview', async () => {
    let resolvePreview!: (v: unknown) => void
    imports.preview.mockReturnValueOnce(new Promise((r) => (resolvePreview = r)))
    const wrapper = mountModal()

    await selectFile(wrapper)

    expect(imports.preview).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('previewing')

    resolvePreview(previewFixture())
    await flushPromises()
  })

  it('preview 成功进入 previewReady 并展示统计', async () => {
    const wrapper = mountModal()
    await selectFileWithPreview(
      wrapper,
      previewFixture({ insert_rows: 3, update_rows: 1, skip_rows: 5, stale_rows: 2, conflict_rows: 0 }),
    )

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('previewReady')
    const text = wrapper.text()
    expect(text).toContain('3')
    expect(text).toContain('5')
  })

  // 旧后端不报 flags_missing_rows，新增 / 更新都是 0 时照样整库备份再补标记：按钮和提示照实说
  it('后端没报缺标记数、也没有要新增或更新的行时，提示只补标记、仍会先备份整库', async () => {
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture({ insert_rows: 0, update_rows: 0, skip_rows: 7, stale_rows: 0, conflict_rows: 0 }))

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('previewReady')
    expect(wrapper.get('[data-test="import-confirm"]').text()).toBe('仍要导入')
    expect(wrapper.get('[data-test="import-confirm"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('.im-foot-hint').text()).toBe('没有要新增或更新的行，导入只会补齐缺失的标记，但仍会先备份整个库')
  })

  // 重新导入同一份导出：41 万行全是跳过、也不缺标记，后端不会备份也不会写，确认没有意义
  it('新增、更新、缺标记都是 0 时说明库已是最新，确认按钮禁用', async () => {
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture({ insert_rows: 0, update_rows: 0, skip_rows: 7, flags_missing_rows: 0 }))

    const confirm = wrapper.get('[data-test="import-confirm"]')
    expect(confirm.text()).toBe('无需导入')
    expect(confirm.attributes('disabled')).toBeDefined()
    expect(wrapper.get('.im-foot-hint').text()).toBe('库里已经是最新：没有要新增、更新或补标记的行')
    await confirm.trigger('click')
    await flushPromises()
    expect(imports.apply).not.toHaveBeenCalled()
  })

  it('只缺标记时，按钮和提示写明要补几篇、写入前会先备份', async () => {
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture({ insert_rows: 0, update_rows: 0, skip_rows: 7, flags_missing_rows: 1200 }))

    const confirm = wrapper.get('[data-test="import-confirm"]')
    expect(confirm.text()).toBe('补齐 1,200 篇的标记')
    expect(confirm.attributes('disabled')).toBeUndefined()
    expect(wrapper.get('.im-foot-hint').text()).toBe('没有要新增或更新的行，1,200 篇缺标记，写入会补上；写入前会先备份现有库')
  })

  it('有要写入的行时按钮写行数，提示照旧', async () => {
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture({ insert_rows: 1200, update_rows: 34, skip_rows: 7, stale_rows: 0, conflict_rows: 0 }))

    expect(wrapper.get('[data-test="import-confirm"]').text()).toBe('确认导入 1,234 行')
    expect(wrapper.get('.im-foot-hint').text()).toBe('写入前会先备份现有库')
  })

  it('preview 返回 errors 进入 previewBlocked，确认按钮禁用', async () => {
    const wrapper = mountModal()
    await selectFileWithPreview(
      wrapper,
      previewFixture({ errors: [{ code: 'INVALID_IMPORT_SOURCE', message: '未知来源' }] }),
    )

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('previewBlocked')
    expect(wrapper.get('[data-test="import-confirm"]').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('未知来源')
  })

  it('preview 请求失败（非 abort）进入 previewError', async () => {
    imports.preview.mockRejectedValueOnce(new NetworkError('网络异常'))
    const wrapper = mountModal()
    await selectFile(wrapper)

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('previewError')
  })

  it('导入 done 后关闭再打开回到干净 idle（文件选择区块可见）', async () => {
    // 回归：store 常驻，done 是非忙终态；关闭 modal 必须重置回 idle，否则重开时
    // 状态卡在 done，文件选择区块因 v-if 不含 done 而不渲染，表现为「点选择文件没反应」。
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValueOnce(
      jobFixture({ status: 'succeeded', phase: 'done', result: { applied: true, insert_rows: 10 } }),
    )
    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('done')

    // 关闭 → 重开
    await wrapper.setProps({ open: false })
    await flushPromises()
    await wrapper.setProps({ open: true })
    await flushPromises()

    // 必须回到 idle，且文件选择 input 存在可选
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('idle')
    expect(wrapper.find('[data-test="import-file"]').exists()).toBe(true)
  })

  it('previewing 时关闭会 abort 上传且不进入 previewError', async () => {
    let rejectPreview!: (e: unknown) => void
    imports.preview.mockReturnValueOnce(new Promise((_r, rej) => (rejectPreview = rej)))
    const wrapper = mountModal()
    await selectFile(wrapper)

    // 关闭触发 abort：模拟 helper 抛 AbortError
    await wrapper.setProps({ open: false })
    rejectPreview(new AbortError('上传已取消'))
    await flushPromises()

    // abort 是正常取消路径：重开后状态回到 idle，而非 previewError
    await wrapper.setProps({ open: true })
    await flushPromises()
    const state = wrapper.get('[data-test="import-state"]').text()
    expect(state).not.toContain('previewError')
    expect(state).toContain('idle')
  })

  it('确认导入进入 submitting 再进入 polling 展示 phase 与进度', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValue(
      jobFixture({ status: 'running', phase: 'reading', progress_rows: 5, total_rows: 10 }),
    )

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()

    // 触发一次轮询
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    const text = wrapper.get('[data-test="import-state"]').text()
    expect(text).toContain('polling')
    expect(imports.jobStatus).toHaveBeenCalledWith('job_1')
  })

  it('job succeeded 进入 done、停轮询并 emit imported（缓存清理由父页面处理）', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValueOnce(
      jobFixture({ status: 'succeeded', phase: 'done', result: { applied: true, insert_rows: 10 } }),
    )

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('done')
    expect(posters.clearCache).not.toHaveBeenCalled()
    expect(wrapper.emitted('imported')).toBeTruthy()

    // 停轮询：再推进不再调用 jobStatus
    const calls = imports.jobStatus.mock.calls.length
    await vi.advanceTimersByTimeAsync(4000)
    expect(imports.jobStatus.mock.calls.length).toBe(calls)
  })

  it('polling 期间展示「已用时」（committing 无逐行进度也让用户看到在跑）', async () => {
    // 可观测性回归：modal（不只右下角 dock）在 apply 轮询期展示已用时，
    // 且 committing 阶段文案带「大库需数十秒」的确定感提示。
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValue(jobFixture({ status: 'running', phase: 'committing' }))

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('polling')
    // 已用时可见（含数字）
    expect(wrapper.get('[data-test="import-elapsed"]').text()).toMatch(/\d/)
    // committing 文案带确定感提示
    expect(wrapper.text()).toContain('大库需数十秒')
    vi.useRealTimers()
  })

  it('写入时后端报 analyzing，阶段线停在「分析」，不再挂在「读取」', async () => {
    // 后端先在写事务里算出要写什么（42 万行库约 18 秒）再决定备份 / 写入，这段报 analyzing。
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValue(jobFixture({ status: 'running', phase: 'analyzing' }))

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    const steps = wrapper.findAll('.im-phases li')
    expect(steps.map((li) => li.text())).toEqual(['提交', '读取', '分析', '备份', '写入'])
    expect(steps.map((li) => li.classes().find((c) => c.startsWith('is-')))).toEqual(['is-done', 'is-done', 'is-current', 'is-todo', 'is-todo'])
    expect(wrapper.text()).toContain('正在分析')
    vi.useRealTimers()
  })

  it('done 终态展示新增/更新/跳过统计 + 耗时（不再只有一个✓）', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValueOnce(
      jobFixture({
        status: 'succeeded',
        phase: 'done',
        result: { applied: true, insert_rows: 3, update_rows: 1, skip_rows: 2 },
      }),
    )

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('done')
    // 结果统计块存在且含新增/更新/跳过数值
    const statsText = wrapper.get('[data-test="import-result-stats"]').text()
    expect(statsText).toContain('3')
    expect(statsText).toContain('1')
    expect(statsText).toContain('2')
    // 耗时可见
    expect(wrapper.get('[data-test="import-done-elapsed"]').text()).toContain('耗时')
    vi.useRealTimers()
  })

  it('job failed 进入 applyError 展示 error', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValueOnce(
      jobFixture({ status: 'failed', phase: 'failed', error: { code: 'IMPORT_BACKUP_FAILED', message: '备份失败' } }),
    )

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('applyError')
    expect(wrapper.text()).toContain('备份失败')
  })

  it('轮询单次 NetworkError 保持 polling 并继续重试', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus
      .mockRejectedValueOnce(new NetworkError('网络异常'))
      .mockResolvedValueOnce(jobFixture({ status: 'running', phase: 'reading' }))

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    // 单次失败仍保持 polling
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('polling')

    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('polling')
  })

  it('apply 期间传输失败永不误判 applyError（后端 job 仍在跑，只保持 polling+重试）', async () => {
    // 根因：大文件 committing 期间后端大 SQL 长时间占 GIL，饿死事件循环，前端轮询连续超时。
    // 旧逻辑第 5 次失败就判 applyError，但后端 job 其实健康——UI 谎报失败。改为：传输抖动
    // 一律保持 polling，只有权威终态（status=failed / job not found / 401 / 业务 4xx）才判死。
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockRejectedValue(new NetworkError('网络异常'))

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()

    // 连续 10 次传输失败（远超旧阈值 5），仍必须保持 polling，绝不误判 applyError。
    for (let i = 0; i < 10; i++) {
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()
    }

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('polling')
    expect(wrapper.get('[data-test="import-state"]').text()).not.toContain('applyError')
    // 展示可见「正在重试」提示，让用户知道在等后端。
    expect(wrapper.text()).toContain('正在重试')
  })

  it('apply 期间传输抖动后拿到 status=failed 才判 applyError', async () => {
    // 传输失败不判死，但后端权威 failed 必须如实反映。
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus
      .mockRejectedValueOnce(new NetworkError('网络异常'))
      .mockRejectedValueOnce(new NetworkError('网络异常'))
      .mockResolvedValueOnce(
        jobFixture({ status: 'failed', phase: 'failed', error: { code: 'IMPORT_BACKUP_FAILED', message: '备份失败' } }),
      )

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    for (let i = 0; i < 3; i++) {
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()
    }

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('applyError')
    expect(wrapper.text()).toContain('备份失败')
  })

  it('轮询命中 IMPORT_JOB_NOT_FOUND 立即进入 applyError 并停轮询', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockRejectedValueOnce(
      new ApiError('job 不存在', 404, 'IMPORT_JOB_NOT_FOUND'),
    )

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('applyError')
    const calls = imports.jobStatus.mock.calls.length
    await vi.advanceTimersByTimeAsync(4000)
    expect(imports.jobStatus.mock.calls.length).toBe(calls)
  })

  it('重新选择文件清空旧 preview 与 import_id', async () => {
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture({ import_id: 'imp_old', insert_rows: 1 }))
    expect(wrapper.text()).toContain('1')

    await selectFileWithPreview(
      wrapper,
      previewFixture({ import_id: 'imp_new', insert_rows: 99 }),
      makeFile('other.csv'),
    )
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('previewReady')
    expect(wrapper.text()).toContain('99')
  })

  it('submitting/polling 期间 emit busy-change(true)，终态 emit false', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValueOnce(jobFixture({ status: 'succeeded', phase: 'done', result: {} }))

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()

    const busy = wrapper.emitted('busy-change') as boolean[][]
    expect(busy).toBeTruthy()
    expect(busy[0][0]).toBe(true)

    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    const busyAfter = wrapper.emitted('busy-change') as boolean[][]
    expect(busyAfter[busyAfter.length - 1][0]).toBe(false)
  })

  it('polling(busy) 期间 modal 可关闭：关闭按钮不禁用、点击 emit close（进度交给全局 dock）', async () => {
    // 回归：ImportDock 全局悬浮窗的设计初衷是「关掉 modal，进度交给右下角 dock 继续」。
    // 但 modal 曾在 busy（submitting/polling/preview-job）时把关闭按钮 disabled、handleClose 直接 return、
    // dismissible=false 焊死遮罩/ESC/X，导入要跑 40+ 秒全程点什么都没反应——与设计自相矛盾。
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValue(
      jobFixture({ status: 'running', phase: 'committing', progress_rows: 5, total_rows: 10 }),
    )
    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('polling')

    // footer「关闭」按钮不再禁用
    const footerClose = wrapper.findAll('.modal-footer button').find((b) => b.text().includes('关闭'))
    expect(footerClose).toBeTruthy()
    expect(footerClose!.attributes('disabled')).toBeUndefined()

    // 点击「关闭」emit close（进度由全局 dock 接管，轮询不停）
    await footerClose!.trigger('click')
    expect(wrapper.emitted('close')).toBeTruthy()
  })

  it('polling(busy) 期间 modal 头部 X 关闭可用（dismissible 不再随 busy 焊死）', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValue(
      jobFixture({ status: 'running', phase: 'committing', progress_rows: 5, total_rows: 10 }),
    )
    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('polling')

    // busy 期间头部 X（IconButton aria-label 关闭）仍渲染，点击 emit close
    const headerX = wrapper.find('.modal-header button[aria-label="关闭"]')
    expect(headerX.exists()).toBe(true)
    await headerX.trigger('click')
    expect(wrapper.emitted('close')).toBeTruthy()
  })

  it('可恢复 applyError 点「重试导入」重新提交 apply 并回到 polling', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    // 首次 apply -> job failed（可恢复）
    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockResolvedValueOnce(
      jobFixture({ status: 'failed', phase: 'failed', error: { code: 'IMPORT_BACKUP_FAILED', message: '备份失败' } }),
    )
    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('applyError')

    // 重试：再次 apply -> running
    imports.apply.mockClear()
    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued', job_id: 'job_2' }))
    imports.jobStatus.mockResolvedValue(jobFixture({ status: 'running', phase: 'reading', job_id: 'job_2' }))

    await wrapper.get('[data-test="import-retry"]').trigger('click')
    await flushPromises()

    // 重试必须真正重新调用 apply（复用同一 import_id）
    expect(imports.apply).toHaveBeenCalledTimes(1)
    expect(imports.apply).toHaveBeenCalledWith({ import_id: 'imp_1', confirm: true })

    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('polling')
  })

  it('IMPORT_JOB_NOT_FOUND 不显示「重试导入」，改为「重新选择文件」', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus.mockRejectedValueOnce(new ApiError('job 不存在', 404, 'IMPORT_JOB_NOT_FOUND'))

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('applyError')
    // 会话丢失不可重试：无「重试导入」按钮，提供「重新选择文件」
    expect(wrapper.find('[data-test="import-retry"]').exists()).toBe(false)
    expect(wrapper.find('[data-test="import-reselect"]').exists()).toBe(true)
  })

  it('apply 提交阶段 IMPORT_PREVIEW_EXPIRED 不显示「重试导入」，要求重新选择文件', async () => {
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockRejectedValueOnce(new ApiError('预检已过期', 410, 'IMPORT_PREVIEW_EXPIRED'))

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[data-test="import-state"]').text()).toContain('applyError')
    expect(wrapper.text()).toContain('预检已过期')
    expect(wrapper.find('[data-test="import-retry"]').exists()).toBe(false)
    expect(wrapper.find('[data-test="import-reselect"]').exists()).toBe(true)
  })

  it('轮询单次传输失败展示「正在重试」提示', async () => {
    vi.useFakeTimers()
    const wrapper = mountModal()
    await selectFileWithPreview(wrapper, previewFixture())

    imports.apply.mockResolvedValueOnce(jobFixture({ status: 'queued' }))
    imports.jobStatus
      .mockRejectedValueOnce(new NetworkError('网络异常'))
      .mockResolvedValue(jobFixture({ status: 'running', phase: 'reading' }))

    await wrapper.get('[data-test="import-confirm"]').trigger('click')
    await flushPromises()

    // startPolling 会立即 pollOnce：首轮传输失败后仍在 polling，且展示可见重试提示。
    expect(wrapper.get('[data-test="import-state"]').text()).toContain('polling')
    expect(wrapper.text()).toContain('正在重试')

    // 下次 interval 成功后提示消失。
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.text()).not.toContain('正在重试')
  })
})
