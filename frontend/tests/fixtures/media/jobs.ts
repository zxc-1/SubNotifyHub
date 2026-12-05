// tests/fixtures/media/jobs.ts —— 原生媒体任务的测试夹具
// 类型直接用生成的 schema：后端改了字段，vue-tsc 会在这里报错，单测和 e2e 共用。
import type {
  CapabilitiesView,
  DeliverySummary,
  DeliveryView,
  HealthView,
  JobView,
  TaskCenterDedupTask,
  TaskCenterRapidTask,
  TaskCenterSummary,
} from '../../../src/types/media'

const T0 = '2026-12-04T08:00:00Z'

export function makeJob(overrides: Partial<JobView> = {}): JobView {
  return {
    task_name: '绝命毒师',
    task_type: 'subscription',
    job_id: 'job_1',
    parent_job_id: null,
    kind: 'subscription.run',
    subject_ref: 'sub_1',
    state: 'running',
    context: {
      owner_key: 'library:default',
      actor_key: 'admin:admin',
      origin: 'admin_api',
      request_id: 'req_1',
      trace_id: 'trace_1',
      backend_instance_id: 'native:test',
    },
    revision: 1,
    attempt_no: 1,
    priority: 50,
    created_at: T0,
    updated_at: T0,
    available_at: T0,
    cancel_requested_at: null,
    started_at: T0,
    finished_at: null,
    active_duration_ms: 60_000,
    wall_duration_ms: 90_000,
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

export function makeDeliverySummary(overrides: Partial<DeliverySummary> = {}): DeliverySummary {
  return {
    event_id: 'dl_1',
    revision: 1,
    state: 'sent',
    counts: { sent: 1 },
    actions: { retry: false },
    ...overrides,
  }
}

export function makeDelivery(overrides: Partial<DeliveryView> = {}): DeliveryView {
  return {
    ...makeDeliverySummary(),
    source_event_id: 10,
    job_id: 'job_1',
    subscription_id: 'sub_1',
    kind: 'notify',
    attempt_count: 1,
    channels: ['telegram'],
    parts: [
      {
        part_id: 'p1',
        channel: 'telegram',
        state: 'sent',
        message_id: 42,
        code: null,
        retryable: false,
      },
    ],
    error: null,
    created_at: T0,
    ...overrides,
  }
}

export function makeHealth(overrides: Partial<HealthView> = {}): HealthView {
  return {
    subscription_backend: 'native',
    backend_instance_id: 'native:test',
    backend_ready: true,
    backend_reason: null,
    db: 'ok',
    // 后端 runtime.health()：worker.active 是 worker 循环数，不是正在跑的任务数
    worker: { active: 2, capacity: 1, last_tick_at: T0 },
    scheduler: { active: true },
    emby_sync: {},
    queue_paused: false,
    scheduler_paused: false,
    queue_revision: 7,
    oldest_queued_at: T0,
    last_finished_at: T0,
    job_counts: { running: 1, queued: 2 },
    recent_history: [],
    stale_lease_count: 0,
    pending_unknown_count: 0,
    scheduler_last_tick_at: T0,
    scheduler_idle_seconds: 3,
    outbox: {},
    event_cursor: 100,
    ...overrides,
  }
}

export function makeRapidTask(overrides: Partial<TaskCenterRapidTask> = {}): TaskCenterRapidTask {
  return {
    engine: 'rapid',
    task_id: 'rapid_1',
    native_state: 'uploading',
    version: 'v1',
    actions: { cancel: true, retry: false },
    provider: 'quark',
    created_at: T0,
    updated_at: T0,
    progress_bytes: 50,
    total_bytes: 100,
    error_code: null,
    display_name: null,
    ...overrides,
  }
}

export function makeDedupTask(overrides: Partial<TaskCenterDedupTask> = {}): TaskCenterDedupTask {
  return {
    engine: 'dedup',
    task_id: 'dedup_1',
    native_state: 'running',
    version: 'd1',
    actions: { cancel: true, retry: false },
    created_at: T0,
    started_at: T0,
    completed_at: null,
    // 去重扫描的 progress 是 0～100
    progress: 50,
    scanned_count: 10,
    total_count: 20,
    ...overrides,
  }
}

export function makeSummary(
  rapid: TaskCenterRapidTask[] = [],
  dedup: TaskCenterDedupTask[] = [],
): TaskCenterSummary {
  return {
    media: { available: true, pagination: 'cursor', next_cursor: null, total: null, items: [] },
    rapid: { available: true, pagination: 'cursor', next_cursor: null, total: null, items: rapid },
    dedup: {
      available: true,
      pagination: 'offset',
      next_cursor: null,
      total: dedup.length,
      items: dedup,
    },
    warnings: [],
    event_cursor: 100,
  }
}

const feature = (available = true) => ({ available, reason: null, actions: [] as string[] })

/** 能力表的全部功能；后端 B7 之后每一项都是必填 */
export function makeFeatures(
  overrides: Partial<CapabilitiesView['features']> = {},
): CapabilitiesView['features'] {
  return {
    tasks: { available: true, reason: null, actions: ['manage'] },
    acquisition: {
      native_receive: feature(),
      pan115_offline: feature(),
      pan115_receive: feature(),
      rapid: feature(),
    },
    automations: feature(),
    directory_scan: feature(),
    life_events: feature(),
    maintenance: feature(),
    notifications: {
      ...feature(),
      supports_images: true,
      tracked_channels: ['telegram'],
      unsupported_channels: [],
    },
    organization: feature(),
    playback: feature(),
    share_playback: feature(),
    strm: feature(),
    strm_conversion: feature(),
    strm_modes: { organized: feature(), raw: feature() },
    subscriptions: feature(),
    telegram_commands: feature(),
    ...overrides,
  }
}

export function makeCapabilities(overrides: Partial<CapabilitiesView> = {}): CapabilitiesView {
  return {
    enabled: true,
    contract_version: '1',
    subscription_backend: 'native',
    backend_instance_id: 'native:test',
    owner_key: 'library:default',
    features: makeFeatures(),
    search_sources: {},
    source_providers: ['pan115'],
    target_bindings: [],
    limits: { max_page_size: 200 },
    ...overrides,
  }
}
