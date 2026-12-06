// tests/fixtures/media/subscriptions.ts —— 原生订阅的测试夹具
// 类型直接用生成的 schema，取值按后端代码里的真实取值写（状态、来源、步骤……），单测和 e2e 共用。
import type {
  BatchRunItem,
  CatalogSeason,
  CatalogTitle,
  CleanupPreview,
  CloudAccountView,
  DirEntry,
  ManualSourceView,
  SearchCandidate,
  SearchSourceOutcome,
  SearchSummary,
  StrmProfileView,
  SubscriptionDefaultsView,
  SubscriptionItemView,
  SubscriptionPage,
  SubscriptionPolicy,
  SubscriptionRecommendation,
  SubscriptionView,
} from '../../../src/types/media'

const T0 = '2026-12-04T08:00:00Z'

/** 新建时不填策略，后端把这些路径都记为「跟随默认」（application/usecases/media_workflows/subscriptions.py） */
export const ALL_INHERITED = [
  'enable_rapid',
  'file_filter.extensions',
  'file_filter.max_bytes',
  'file_filter.min_bytes',
  'postprocess.emby_refresh',
  'postprocess.notify',
  'quality',
  'search_keywords',
  'search_sources',
  'source_providers',
  'space_guard.enabled',
  'space_guard.min_free_bytes',
  'validation_budget.interval_seconds',
  'validation_budget.max_attempted',
  'validation_budget.max_valid_discovered',
]

/** 订阅详情里的 policy 是套上全局默认之后的生效值 */
export function makePolicy(overrides: Partial<SubscriptionPolicy> = {}): SubscriptionPolicy {
  return {
    inherit_defaults: [...ALL_INHERITED],
    quality: {
      min_resolution: '1080p',
      excluded_keywords: [],
      preferred_hdr: [],
      preferred_video_codecs: [],
      legacy_scoring: null,
    },
    file_filter: { extensions: null, min_bytes: null, max_bytes: null },
    space_guard: { enabled: false, min_free_bytes: 0 },
    enable_rapid: false,
    source_providers: null,
    search_sources: null,
    search_keywords: [],
    validation_budget: null,
    organize: null,
    generate_strm: true,
    continue_ongoing: true,
    pause_when_complete: true,
    postprocess: { emby_refresh: true, notify: false },
    task_timeout_seconds: null,
    ...overrides,
  }
}

export function makeSubscription(overrides: Partial<SubscriptionView> = {}): SubscriptionView {
  return {
    subscription_id: 'sub_1',
    owner_key: 'library:default',
    created_by: 'admin:admin',
    created_origin: 'admin_api',
    created_at: T0,
    updated_at: T0,
    display_name: null,
    title: '绝命毒师',
    tmdb_id: 1396,
    media_type: 'tv',
    variant: 'default',
    lifecycle: 'active',
    completion: 'incomplete',
    revision: 3,
    latest_job_id: 'job_1',
    latest_job_state: 'succeeded',
    last_outcome: 'updated',
    last_run_at: '2026-12-04T10:00:00Z',
    last_saved_at: '2026-12-04T10:00:00Z',
    next_run_at: '2026-12-04T16:00:00Z',
    progress: { wanted: 62, verified: 40, strm_committed: 38, unknown: 1 },
    policy: makePolicy() as SubscriptionView['policy'],
    schedule: { enabled: true, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' },
    selection: { mode: 'explicit', seasons: [1, 2], include_specials: false },
    strm_profile_id: 'profile_1',
    target: { binding_id: 'binding_115', root_id: '2345' },
    effective_sources: ['tg_public', 'pansou'],
    excluded_sources: [],
    warnings: [],
    ...overrides,
  }
}

export function makeMovieSubscription(overrides: Partial<SubscriptionView> = {}): SubscriptionView {
  return makeSubscription({
    subscription_id: 'sub_movie',
    title: '沙丘',
    tmdb_id: 438631,
    media_type: 'movie',
    selection: { mode: 'all', seasons: [], include_specials: false },
    progress: { wanted: 1, verified: 1, strm_committed: 1, unknown: 0 },
    completion: 'complete',
    last_outcome: 'complete',
    ...overrides,
  })
}

export function makeSubscriptionPage(
  items: SubscriptionView[],
  next: string | null = null,
): SubscriptionPage {
  return { items, next_cursor: next, total: null, event_cursor: 200 }
}

export function makeItem(overrides: Partial<SubscriptionItemView> = {}): SubscriptionItemView {
  return {
    subscription_id: 'sub_1',
    season: 1,
    episode: 1,
    acquisition_state: 'verified',
    artifact_state: 'committed',
    binding_id: 'binding_115',
    file_id: 'file_1',
    artifact_id: 'artifact_1',
    expected_air_at: '2008-01-20T00:00:00Z',
    verified_at: T0,
    ...overrides,
  }
}

export function makeManualSource(overrides: Partial<ManualSourceView> = {}): ManualSourceView {
  return {
    source_id: 'src_1',
    enabled: true,
    // 后端 subscription_sources.py 的 _new_source：网盘（磁力写 magnet）+ 身份哈希后 8 位
    masked_ref: 'pan115 …9f3c2a1b',
    provider_id: 'pan115',
    resource_kind: 'share',
    revision: 1,
    validation_state: 'valid',
    reason: null,
    checked_at: T0,
    next_check_at: '2026-12-05T08:00:00Z',
    ...overrides,
  }
}

export function makeSourceOutcome(
  overrides: Partial<SearchSourceOutcome> = {},
): SearchSourceOutcome {
  return {
    source_id: 'pansou',
    status: 'success',
    hits_count: 3,
    pages: 1,
    requests: 2,
    truncated: false,
    error_code: null,
    retry_at: null,
    channel_errors: {},
    ...overrides,
  }
}

export function makeSearchSummary(overrides: Partial<SearchSummary> = {}): SearchSummary {
  return {
    job_state: 'succeeded',
    complete: true,
    truncated: false,
    counts: { accepted: 1, rejected: 2 },
    effective_sources: ['pansou'],
    enable_rapid: false,
    expires_at: '2026-12-05T08:00:00Z',
    policy_revision: 3,
    search_status: 'success',
    selection_status: 'complete',
    source_outcomes: [makeSourceOutcome()],
    ...overrides,
  }
}

export function makeCandidate(overrides: Partial<SearchCandidate> = {}): SearchCandidate {
  return {
    candidate_id: 'cand_1',
    decision: 'accepted',
    reason_code: null,
    resource_kind: 'share',
    access_state: 'ready',
    acquisition_mode: 'pan115_receive',
    estimated_unlock_cost: null,
    provider_id: 'pan115',
    secret_configured: false,
    source_hint: 'pansou',
    verification_stage: null,
    media: {
      title: 'Breaking.Bad.S01.1080p.BluRay',
      year: 2008,
      episodes: [{ tmdb_id: 1396, media_type: 'tv', season: 1, episode: 1 }],
      // candidate_view 只留 resolution / hdr / video_codec
      quality: { resolution: '1080p', video_codec: 'hevc' },
    },
    provenance: [
      {
        source_id: 'pansou',
        query: '绝命毒师',
        page: 1,
        channel_id: null,
        message_id: null,
        published_at_ms: null,
      },
    ],
    quality_decision: {
      allowed: true,
      policy_revision: 3,
      reason_codes: [],
      // evaluate_quality：resolution 是高度，其余是偏好名次或片源 / 音轨等级
      rank_components: {
        resolution: 1080,
        hdr: null,
        video_codec: 2,
        release_source: 3,
        audio_codec: null,
      },
    },
    ...overrides,
  }
}

export function makeCatalogTitle(overrides: Partial<CatalogTitle> = {}): CatalogTitle {
  return {
    id: 1396,
    media_type: 'tv',
    name: '绝命毒师',
    original_name: 'Breaking Bad',
    first_air_date: '2008-01-20',
    poster_path: '/ggFHVNu6YYI5L9pCfOacjizRGt.jpg',
    backdrop_path: '/tsRy63Mu5cu8etL1X7ZLyf7UP1M.jpg',
    overview: '一位化学老师得知自己身患绝症后走上了制毒之路。',
    vote_average: 8.9,
    number_of_episodes: 62,
    seasons: [
      { season_number: 0, name: '特别篇', episode_count: 9 },
      { season_number: 1, name: '第 1 季', episode_count: 7 },
      { season_number: 2, name: '第 2 季', episode_count: 13 },
    ],
    ...overrides,
  }
}

export function makeCatalogSeason(season: number, episodes: number): CatalogSeason {
  return {
    tmdb_id: 1396,
    season_number: season,
    name: season === 0 ? '特别篇' : `第 ${season} 季`,
    air_date: '2008-01-20',
    episodes: Array.from({ length: episodes }, (_, i) => ({
      episode_number: i + 1,
      name: `第 ${i + 1} 集`,
      air_date: '2008-01-20',
      overview: null,
    })),
  }
}

export function makeRecommendation(
  overrides: Partial<SubscriptionRecommendation> = {},
): SubscriptionRecommendation {
  return {
    id: 438631,
    media_type: 'movie',
    title: '沙丘',
    original_title: 'Dune',
    release_date: '2021-09-15',
    poster_path: '/d5NXSklXo0qyIYkgV94XAgMIckC.jpg',
    vote_average: 7.8,
    ...overrides,
  }
}

export function makeDefaults(
  overrides: Partial<SubscriptionDefaultsView> = {},
): SubscriptionDefaultsView {
  return {
    revision: 5,
    target: { binding_id: 'binding_115', root_id: '2345' },
    policy: makePolicy({ inherit_defaults: [] }),
    schedule: { enabled: false, cron: '0 */6 * * *', timezone: 'Asia/Shanghai' },
    cleanup: {
      mode: 'global',
      archive_cloud: false,
      archive_strm: false,
      accounts: {},
      upgrade_cloud: false,
      upgrade_strm: false,
      upgrade_accounts: {},
      inactive_days: null,
    },
    organization: {
      default_operation_mode: 'move',
      delete_source_directory: false,
      season_directory_format: 'season_padded',
      source_cleanup_mode: 'empty_only',
      year_strategy: 'first_air_date',
      rules: [],
      templates: [],
    },
    ...overrides,
  }
}

export function makeCloudAccount(overrides: Partial<CloudAccountView> = {}): CloudAccountView {
  return {
    binding_id: 'binding_115',
    provider_id: 'pan115',
    name: '115 主账号',
    state: 'verified',
    enabled: true,
    is_default: true,
    default_root_id: '2345',
    credential_revision: 1,
    credential_source: 'integration_bus',
    revision: 2,
    ...overrides,
  }
}

export function makeDirEntry(overrides: Partial<DirEntry> = {}): DirEntry {
  return {
    binding_id: 'binding_115',
    file_id: 'dir_tv',
    parent_id: '0',
    name: '剧集',
    is_dir: true,
    size: 0,
    sha1: null,
    modified_at_ms: null,
    ...overrides,
  }
}

export function makeStrmProfile(overrides: Partial<StrmProfileView> = {}): StrmProfileView {
  return {
    profile_id: 'profile_1',
    name: '115 剧集 STRM',
    binding_id: 'binding_115',
    cloud_root_id: '2345',
    base_url: 'http://192.168.1.10:8000',
    output_root: '/strm/tv',
    enabled: true,
    mode: 'raw',
    play_mode: 'auto',
    filename_template: '{title}.S{season:02d}E{episode:02d}',
    min_file_size_bytes: 0,
    simple_naming: true,
    created_at: T0,
    updated_at: T0,
    archived_at: null,
    last_job_id: null,
    last_outcome: null,
    last_run_at: null,
    next_run_at: null,
    revision: 1,
    ...overrides,
  }
}

export function makeBatchRunItem(overrides: Partial<BatchRunItem> = {}): BatchRunItem {
  return {
    subscription_id: 'sub_1',
    observed_revision: 3,
    status: 'created',
    state: 'confirmed',
    child_job_id: 'job_9',
    reason: null,
    ...overrides,
  }
}

export function makeCleanupPreview(overrides: Partial<CleanupPreview> = {}): CleanupPreview {
  return {
    subscription_id: 'sub_1',
    preview_id: 'preview_1',
    digest: 'a'.repeat(64),
    revision: 3,
    expires_at_ms: Date.parse('2026-12-04T08:30:00Z'),
    reason: 'archive',
    actions: [],
    ...overrides,
  }
}
