import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import JobStatus from '@/features/media/components/JobStatus.vue'
import ResultStrip from '@/features/media/components/ResultStrip.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import RevisionConflict from '@/features/media/components/RevisionConflict.vue'
import LoadMore from '@/features/media/components/LoadMore.vue'
import ErrorDetail from '@/features/media/components/ErrorDetail.vue'
import { ApiError } from '@/api/errors'
import type { JobView } from '@/types/media'

const baseJob = {
  task_name: 'Breaking Bad',
  task_type: 'subscription',
  job_id: 'job_1',
  parent_job_id: null,
  kind: 'subscription.run',
  subject_ref: 'sub_1',
  state: 'succeeded',
  context: {
    owner_key: 'o',
    actor_key: 'a',
    origin: 'admin_api',
    request_id: 'r',
    trace_id: 't',
    backend_instance_id: 'b',
  },
  revision: 1,
  attempt_no: 1,
  priority: 50,
  created_at: '2026-12-04T08:00:00Z',
  updated_at: '2026-12-04T08:00:00Z',
  available_at: '2026-12-04T08:00:00Z',
  cancel_requested_at: null,
  started_at: null,
  finished_at: '2026-12-04T08:05:00Z',
  active_duration_ms: 1,
  wall_duration_ms: 1,
  timeout_seconds: 60,
  result: null,
  error: null,
  actions: {},
  steps: [],
  attempts: [],
  effects: { verified_files: 2, committed_artifacts: 0, unknown_operations: 1 },
  postprocess: {
    emby_refresh: [],
    notify: [{ event_id: 'e', revision: 1, state: 'skipped', counts: {}, actions: {} }],
  },
  progress: null,
  queue_position: null,
} satisfies JobView

describe('JobStatus', () => {
  it('显示中文状态和进度，色调跟着状态走', () => {
    const wrapper = mount(JobStatus, { props: { state: 'failed', progress: '3 / 5 个文件' } })
    expect(wrapper.text()).toContain('失败')
    expect(wrapper.text()).toContain('3 / 5 个文件')
    expect(wrapper.classes()).toContain('is-danger')
  })

  it('没见过的状态原样显示，灰色', () => {
    const wrapper = mount(JobStatus, { props: { state: 'brand_new' } })
    expect(wrapper.text()).toContain('brand_new')
    expect(wrapper.classes()).toContain('is-neutral')
  })

  it('秒传、去重这类非媒体任务可以给自己的文案和色调，不当成未知状态', () => {
    const wrapper = mount(JobStatus, {
      props: { state: 'uploading', label: '上传中', tone: 'info' },
    })
    expect(wrapper.text()).toBe('上传中')
    expect(wrapper.classes()).toContain('is-info')
    expect(wrapper.attributes('title')).toBeUndefined()
  })
})

describe('ResultStrip', () => {
  it('五格结果各自显示，带状态类名', () => {
    const wrapper = mount(ResultStrip, { props: { job: baseJob } })
    const cells = wrapper.findAll('[data-stage]')
    expect(cells.map((c) => c.attributes('data-stage'))).toEqual([
      'accepted',
      'saved',
      'strm',
      'refresh',
      'notify',
    ])
    expect(cells[1].classes()).toContain('is-unknown')
    expect(cells[1].text()).toContain('1 项待核实')
    expect(cells[4].text()).toContain('未实际发送')
  })
})

describe('UnknownOutcome', () => {
  it('说明哪个操作没收到结果，可以用同一个请求再试或标记已核对', async () => {
    const wrapper = mount(UnknownOutcome, {
      props: { description: '取消任务：绝命毒师', canResend: true },
    })
    expect(wrapper.text()).toContain('取消任务：绝命毒师')
    await wrapper.find('button[data-action="resend"]').trigger('click')
    await wrapper.find('button[data-action="dismiss"]').trigger('click')
    expect(wrapper.emitted('resend')).toHaveLength(1)
    expect(wrapper.emitted('dismiss')).toHaveLength(1)
  })

  it('不能重发时不给重发按钮', () => {
    const wrapper = mount(UnknownOutcome, {
      props: { description: '添加自选来源', canResend: false },
    })
    expect(wrapper.find('button[data-action="resend"]').exists()).toBe(false)
  })
})

describe('RevisionConflict', () => {
  it('列出服务端变了的字段，给重新读取和覆盖两个选择', async () => {
    const wrapper = mount(RevisionConflict, {
      props: { fields: ['worker_concurrency', 'jobs.default_timeout_seconds'] },
    })
    expect(wrapper.text()).toContain('worker_concurrency')
    expect(wrapper.text()).toContain('jobs.default_timeout_seconds')
    await wrapper.find('button[data-action="reload"]').trigger('click')
    await wrapper.find('button[data-action="overwrite"]').trigger('click')
    expect(wrapper.emitted('reload')).toHaveLength(1)
    expect(wrapper.emitted('overwrite')).toHaveLength(1)
  })
})

describe('LoadMore', () => {
  it('还有下一页时显示按钮，total 为 null 只说已加载条数', async () => {
    const wrapper = mount(LoadMore, {
      props: { hasMore: true, loading: false, loaded: 50, total: null },
    })
    expect(wrapper.text()).toContain('已加载 50 条')
    expect(wrapper.text()).not.toContain('共')
    await wrapper.find('button').trigger('click')
    expect(wrapper.emitted('more')).toHaveLength(1)
  })

  it('没有更多时不显示按钮；有 total 时写共几条', () => {
    const wrapper = mount(LoadMore, {
      props: { hasMore: false, loading: false, loaded: 3, total: 3 },
    })
    expect(wrapper.find('button').exists()).toBe(false)
    expect(wrapper.text()).toContain('共 3 条')
  })
})

describe('ErrorDetail', () => {
  it('显示标题、说明、字段错误和可复制的 trace_id', () => {
    const error = new ApiError(
      '请求字段不符合合同',
      422,
      'VALIDATION_ERROR',
      { fields: [{ loc: ['body', 'patch', 'worker_concurrency'], type: 'less_than_equal' }] },
      'trace_42',
    )
    const wrapper = mount(ErrorDetail, { props: { error } })
    expect(wrapper.text()).toContain('填写的内容不符合要求')
    expect(wrapper.text()).toContain('patch.worker_concurrency')
    expect(wrapper.text()).toContain('超过上限')
    expect(wrapper.text()).toContain('VALIDATION_ERROR')
    expect(wrapper.text()).toContain('trace_42')
  })
})
