import { describe, expect, it } from 'vitest'
import {
  jobLane,
  jobProgressText,
  jobState,
  jobTitle,
  kindLabel,
  resultStages,
  stepState,
} from '@/features/media/jobPresentation'
import type { JobView } from '@/types/media'

function job(overrides: Partial<JobView> = {}): JobView {
  return {
    task_name: 'Breaking Bad',
    task_type: 'subscription',
    job_id: 'job_1',
    parent_job_id: null,
    kind: 'subscription.run',
    subject_ref: 'sub_1',
    state: 'running',
    context: {
      owner_key: 'library:default',
      actor_key: 'admin:a',
      origin: 'admin_api',
      request_id: 'r',
      trace_id: 't',
      backend_instance_id: 'native:x',
    },
    revision: 3,
    attempt_no: 1,
    priority: 50,
    created_at: '2026-12-04T08:00:00Z',
    updated_at: '2026-12-04T08:01:00Z',
    available_at: '2026-12-04T08:00:00Z',
    cancel_requested_at: null,
    started_at: '2026-12-04T08:00:10Z',
    finished_at: null,
    active_duration_ms: 1000,
    wall_duration_ms: 2000,
    timeout_seconds: 3600,
    result: null,
    error: null,
    actions: { cancel: true, retry: false, resume: false, reprioritize: false },
    steps: [],
    attempts: [],
    effects: { verified_files: 0, committed_artifacts: 0, unknown_operations: 0 },
    postprocess: { emby_refresh: [], notify: [] },
    progress: null,
    queue_position: null,
    ...overrides,
  }
}

const delivery = (state: string) => ({
  event_id: 'ev',
  revision: 1,
  state: state as 'sent',
  counts: {},
  actions: {},
})

describe('jobState / jobLane', () => {
  it('每个已知状态都有中文名和所属分区', () => {
    const cases: Array<[string, string, string]> = [
      ['queued', '排队中', 'queued'],
      ['waiting_retry', '等待重试', 'queued'],
      ['running', '进行中', 'running'],
      ['waiting_external', '等待转存', 'running'],
      ['reconciling', '核实中', 'running'],
      ['cancel_requested', '取消中', 'running'],
      ['waiting_review', '待人工确认', 'attention'],
      ['failed', '失败', 'attention'],
      ['partial_success', '部分完成', 'attention'],
      ['succeeded', '完成', 'done'],
      ['cancelled', '已取消', 'done'],
    ]
    for (const [state, label, lane] of cases) {
      expect(jobState(state).label).toBe(label)
      expect(jobLane(job({ state }))).toBe(lane)
    }
  })

  it('没见过的状态原样显示，归到需要处理', () => {
    expect(jobState('brand_new')).toMatchObject({ label: 'brand_new', unknown: true })
    expect(jobLane(job({ state: 'brand_new' }))).toBe('attention')
  })

  it('有待核实项的核实中任务归到需要处理', () => {
    const effects = { verified_files: 1, committed_artifacts: 0, unknown_operations: 2 }
    expect(jobLane(job({ state: 'reconciling', effects }))).toBe('attention')
  })
})

describe('stepState', () => {
  it('步骤用后端自己的一套状态（完成是 confirmed，不是 succeeded），每个都写中文', () => {
    const view = (state: string) => {
      const { label, tone } = stepState(state)
      return `${label}/${tone}`
    }
    expect(view('pending')).toBe('未开始/neutral')
    expect(view('running')).toBe('进行中/info')
    expect(view('waiting')).toBe('等待中/info')
    expect(view('confirmed')).toBe('完成/success')
    expect(view('failed')).toBe('失败/danger')
    expect(view('skipped')).toBe('已跳过/neutral')
    expect(view('unknown')).toBe('结果待核实/warning')
  })

  it('没见过的步骤状态原样显示，标成未知', () => {
    expect(stepState('paused')).toEqual({ label: 'paused', tone: 'neutral', unknown: true })
  })
})

describe('jobTitle / kindLabel', () => {
  it('后端给了名字就用名字；名字只是 kind 原文时用前端的中文名', () => {
    expect(jobTitle(job())).toBe('Breaking Bad')
    expect(jobTitle(job({ kind: 'plan.execute', task_name: 'plan.execute' }))).toBe('执行整理计划')
    expect(kindLabel('totally.new')).toBe('totally.new')
  })

  it('后端 jobs/display.py 里有的任务类型前端都认得（历史表的类型筛选从这里出）', () => {
    expect(kindLabel('playback.rotate')).toBe('播放授权轮换')
  })
})

describe('jobProgressText', () => {
  it('有总数时写「已处理 / 总数 单位」，没有总数时只写已处理', () => {
    expect(
      jobProgressText(
        job({ progress: { phase: 'write', processed: 10, total: 20, unit: 'files' } }),
      ),
    ).toBe('10 / 20 个文件')
    expect(
      jobProgressText(
        job({ progress: { phase: 'scan', processed: 320, total: null, unit: 'files' } }),
      ),
    ).toBe('已处理 320 个文件')
    expect(jobProgressText(job({ progress: null }))).toBeNull()
  })

  it('搜索步骤的单位（后端 search/checkpoints.py 用 requests、pages）也写中文', () => {
    const text = (unit: string) =>
      jobProgressText(job({ progress: { phase: 'search', processed: 3, total: 5, unit } }))
    expect(text('requests')).toBe('3 / 5 个请求')
    expect(text('pages')).toBe('3 / 5 页')
  })
})

describe('resultStages', () => {
  it('五格分开：保存、STRM、刷新、通知各看各的数据', () => {
    const stages = resultStages(
      job({
        state: 'succeeded',
        effects: { verified_files: 3, committed_artifacts: 3, unknown_operations: 0 },
        postprocess: { emby_refresh: [delivery('sent')], notify: [delivery('failed')] },
      }),
    )
    expect(stages.map((s) => [s.key, s.state])).toEqual([
      ['accepted', 'done'],
      ['saved', 'done'],
      ['strm', 'done'],
      ['refresh', 'done'],
      ['notify', 'failed'],
    ])
    expect(stages.find((s) => s.key === 'refresh')?.detail).toBe('已请求刷新')
    expect(stages.find((s) => s.key === 'saved')?.detail).toBe('3 个文件')
  })

  it('有待核实的写入时「保存」显示待核实，不显示失败', () => {
    const saved = resultStages(
      job({
        state: 'reconciling',
        effects: { verified_files: 1, committed_artifacts: 0, unknown_operations: 2 },
      }),
    ).find((s) => s.key === 'saved')
    expect(saved).toMatchObject({ state: 'unknown', detail: '2 项待核实' })
  })

  it('dry-run / dummy 通知显示「未实际发送」；没有回执显示无', () => {
    const stages = resultStages(
      job({ state: 'succeeded', postprocess: { emby_refresh: [], notify: [delivery('skipped')] } }),
    )
    expect(stages.find((s) => s.key === 'notify')).toMatchObject({
      state: 'skipped',
      detail: '未实际发送',
    })
    expect(stages.find((s) => s.key === 'refresh')).toMatchObject({ state: 'none' })
  })

  it('「受理」格写任务状态，颜色跟着状态走：失败不标成完成的绿色', () => {
    const accepted = (state: string) =>
      resultStages(job({ state })).find((s) => s.key === 'accepted')
    expect(accepted('failed')).toMatchObject({ state: 'failed', detail: '失败' })
    expect(accepted('succeeded')).toMatchObject({ state: 'done', detail: '完成' })
    expect(accepted('running')).toMatchObject({ state: 'active', detail: '进行中' })
    expect(accepted('queued')).toMatchObject({ state: 'pending', detail: '排队中' })
    expect(accepted('waiting_review')).toMatchObject({ state: 'unknown', detail: '待人工确认' })
    expect(accepted('partial_success')).toMatchObject({ state: 'partial', detail: '部分完成' })
    expect(accepted('cancelled')).toMatchObject({ state: 'none', detail: '已取消' })
  })

  it('排队中、等待重试的任务还没开始：保存和 STRM 写「未开始」，不写进行中', () => {
    for (const state of ['queued', 'waiting_retry']) {
      const stages = resultStages(job({ state }))
      const pending = { state: 'pending', detail: '未开始' }
      expect(stages.find((s) => s.key === 'saved')).toMatchObject(pending)
      expect(stages.find((s) => s.key === 'strm')).toMatchObject(pending)
    }
  })

  it('进行中时还没结果的环节显示进行中，结束后没有产出的显示无', () => {
    const running = resultStages(job({ state: 'running' }))
    expect(running.find((s) => s.key === 'saved')?.state).toBe('active')
    const finished = resultStages(job({ state: 'succeeded' }))
    expect(finished.find((s) => s.key === 'saved')?.state).toBe('none')
  })

  it('回执里有结果未知的，整格显示待核实', () => {
    const stages = resultStages(
      job({
        state: 'succeeded',
        postprocess: { emby_refresh: [delivery('sent'), delivery('unknown')], notify: [] },
      }),
    )
    expect(stages.find((s) => s.key === 'refresh')?.state).toBe('unknown')
  })
})
