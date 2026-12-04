import { describe, expect, it } from 'vitest'
import {
  buildPatch,
  changedPaths,
  conflictingPaths,
  draftFrom,
  fieldLabel,
  parseDelays,
  timeoutKeyLabel,
  validateDraft,
  withChanges,
} from '@/features/tasks/taskSettings'
import type { MediaConfig } from '@/types/media'

function config(overrides: Partial<MediaConfig> = {}): MediaConfig {
  return {
    worker_concurrency: 2,
    retry_max_attempts: 3,
    retry_delays_seconds: [10, 30, 120],
    jobs: {
      default_timeout_seconds: 3600,
      timeout_seconds_by_kind: { 'subscription.run': 3600, 'strm.generate': 10800 },
    },
    pan115: {
      delay_multiplier: 1,
      path_lookup_seconds: 0,
      rename_seconds: 0,
      delete_seconds: 0,
      file_operation_seconds: 0,
      share_save_seconds: 0,
      folder_create_seconds: 0,
      task_status_check_seconds: 0,
      transfer_wait_multiplier: 1,
      transfer_wait_max: 120,
    },
    cron: '0 */6 * * *',
    ...overrides,
  } as MediaConfig
}

describe('任务设置的草稿和补丁', () => {
  it('只提交改过的字段；字典只带改过的键，列表整个替换', () => {
    const base = draftFrom(config())
    const draft = structuredClone(base)
    draft.worker_concurrency = 4
    draft.retry_delays_seconds = [5, 60]
    draft.timeout_seconds_by_kind['strm.generate'] = 7200
    draft.pan115.rename_seconds = 1.5
    expect(buildPatch(base, draft)).toEqual({
      worker_concurrency: 4,
      retry_delays_seconds: [5, 60],
      jobs: { timeout_seconds_by_kind: { 'strm.generate': 7200 } },
      pan115: { rename_seconds: 1.5 },
    })
  })

  it('没改就没有补丁；新加的按类型超时算改动', () => {
    const base = draftFrom(config())
    expect(buildPatch(base, structuredClone(base))).toEqual({})
    const draft = structuredClone(base)
    draft.timeout_seconds_by_kind['library.scan'] = 900
    expect(changedPaths(base, draft)).toEqual([['jobs', 'timeout_seconds_by_kind', 'library.scan']])
  })

  it('冲突只看自己改过、服务端也改了的字段', () => {
    const base = draftFrom(config())
    const draft = structuredClone(base)
    draft.worker_concurrency = 4
    draft.pan115.delete_seconds = 2
    const dirty = changedPaths(base, draft)

    const unrelated = draftFrom(config({ cron: '0 * * * *', retry_max_attempts: 5 }))
    expect(conflictingPaths(base, unrelated, dirty)).toEqual([])

    const clash = draftFrom(config({ worker_concurrency: 6 }))
    expect(conflictingPaths(base, clash, dirty)).toEqual([['worker_concurrency']])
  })

  it('换到服务端新底稿时只带上自己改过的字段，不把服务端别的改动改回去', () => {
    const base = draftFrom(config())
    const draft = structuredClone(base)
    draft.worker_concurrency = 4
    const latest = draftFrom(config({ retry_max_attempts: 5 }))
    const rebased = withChanges(latest, draft, changedPaths(base, draft))
    expect(rebased.retry_max_attempts).toBe(5)
    expect(buildPatch(latest, rebased)).toEqual({ worker_concurrency: 4 })
  })

  it('字段名给人看：按类型超时用任务类型的中文名', () => {
    expect(fieldLabel(['worker_concurrency'])).toBe('同时执行的任务数')
    expect(fieldLabel(['jobs', 'timeout_seconds_by_kind', 'subscription.run'])).toBe('超时 · 订阅')
    expect(fieldLabel(['pan115', 'rename_seconds'])).toBe('115 改名间隔')
  })

  it('「类型.模式」的超时键（后端先按 kind.mode 查）也写中文', () => {
    expect(timeoutKeyLabel('plan.execute.organize')).toBe('执行整理计划 · 整理')
    expect(timeoutKeyLabel('maintenance.run.library_poster_refresh')).toBe(
      '维护任务 · 刷新媒体库海报',
    )
    expect(timeoutKeyLabel('maintenance.run.cloud_recycle_bin_clear')).toBe(
      '维护任务 · 清空网盘回收站',
    )
    expect(timeoutKeyLabel('subscription.run')).toBe('订阅')
    // 不认识的模式照写原文；类型也不认识就整个照写
    expect(timeoutKeyLabel('maintenance.run.new_mode')).toBe('维护任务 · new_mode')
    expect(timeoutKeyLabel('unknown.kind')).toBe('unknown.kind')
    expect(fieldLabel(['jobs', 'timeout_seconds_by_kind', 'plan.execute.organize'])).toBe(
      '超时 · 执行整理计划 · 整理',
    )
  })
})

describe('任务设置的校验', () => {
  it('按后端的范围校验：worker 1～8、115 间隔 0～30 秒、超时要大于 0', () => {
    const draft = draftFrom(config())
    expect(validateDraft(draft)).toEqual({})
    draft.worker_concurrency = 9
    draft.pan115.rename_seconds = 31
    draft.timeout_seconds_by_kind['strm.generate'] = 0
    const errors = validateDraft(draft)
    expect(errors[JSON.stringify(['worker_concurrency'])]).toContain('1～8')
    expect(errors[JSON.stringify(['pan115', 'rename_seconds'])]).toContain('0～30')
    expect(
      errors[JSON.stringify(['jobs', 'timeout_seconds_by_kind', 'strm.generate'])],
    ).toBeTruthy()
  })

  it('重试间隔按逗号分隔的非负整数解析，写错返回 null', () => {
    expect(parseDelays('10, 30，120')).toEqual([10, 30, 120])
    expect(parseDelays('')).toEqual([])
    expect(parseDelays('10, -1')).toBeNull()
    expect(parseDelays('10, abc')).toBeNull()
  })
})
