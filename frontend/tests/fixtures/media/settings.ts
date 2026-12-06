// 订阅设置用的全局配置夹具：取值照后端 services/media_workflows/config.py 的默认值，
// 只放订阅设置读写的那几块（cron、timezone、subscription_defaults、organization、search.validation）。
import type { ConfigView, MediaConfig, SubscriptionDefaults } from '@/types/media'

export function makeSubscriptionDefaults(
  overrides: Partial<SubscriptionDefaults> = {},
): SubscriptionDefaults {
  return {
    cleanup: {
      archive_cloud: false,
      archive_strm: false,
      mode: 'global',
      accounts: {},
      upgrade_cloud: false,
      upgrade_strm: false,
      upgrade_accounts: {},
      inactive_days: null,
    },
    target: { binding_id: 'binding_115', root_id: '2345' },
    quality: {
      min_resolution: '1080p',
      excluded_keywords: [],
      preferred_hdr: [],
      preferred_video_codecs: [],
      legacy_scoring: null,
    },
    search_keywords: [],
    search_sources: null,
    validation_budget: null,
    enable_rapid: false,
    source_providers: null,
    file_filter: { extensions: null, min_bytes: null, max_bytes: null },
    space_guard: { enabled: false, min_free_bytes: 0 },
    ...overrides,
  }
}

export function makeMediaConfig(overrides: Partial<MediaConfig> = {}): MediaConfig {
  return {
    cron: '0 */6 * * *',
    timezone: 'Asia/Shanghai',
    subscription_defaults: makeSubscriptionDefaults(),
    organization: {
      default_operation_mode: 'none',
      delete_source_directory: false,
      source_cleanup_mode: 'empty_only',
      year_strategy: 'first_air_date',
      season_directory_format: 'season_padded',
      rules: [],
      mediahelp_source: null,
      templates: [],
    },
    search: {
      validation: { max_attempted: 20, max_valid_discovered: 5, interval_seconds: 1 },
    },
    ...overrides,
  } as unknown as MediaConfig
}

export function makeConfigView(revision = 7, overrides: Partial<MediaConfig> = {}): ConfigView {
  return { revision, secret_status: {}, values: makeMediaConfig(overrides) }
}
