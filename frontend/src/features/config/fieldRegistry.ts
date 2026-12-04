// features/config/fieldRegistry.ts —— 扁平 field id 与嵌套 config 路径的双向映射
// 后端 build_unified_config 返回 { config: { settings: {...}, notifier: {...}, telegram: {...},
//   cloud115: {...}, forward: {...}, hdhive: {...} } }。
// 前端为方便 v-model，使用扁平 id（settings_emby_base_url / telegram_bot_token 等）。
// 此文件提供 id ↔ (group, field) 映射 + flatten / unflatten 工具。

import type { ServiceId } from './api'

export type FieldType = 'string' | 'number' | 'checkbox' | 'list' | 'enum' | 'time'

export interface FieldMeta {
  group: string
  field: string
  service: ServiceId
  type: FieldType
  sensitive?: boolean
  // 后端 Settings 是 str、前端按列表编辑的字段：提交时拼成逗号分隔字符串。
  // 直接提交数组会被 codec 写成 JSON 字面量（如 ["telegram"]），严格重载失败后整体回滚。
  submitAs?: 'csv'
}

export const FIELD_REGISTRY: Record<string, FieldMeta> = {
  // ===== Emby =====
  settings_emby_base_url: {
    group: 'settings',
    field: 'emby_base_url',
    service: 'emby',
    type: 'string',
  },
  settings_emby_api_key: {
    group: 'settings',
    field: 'emby_api_key',
    service: 'emby',
    type: 'string',
    sensitive: true,
  },
  settings_emby_wait_image: {
    group: 'settings',
    field: 'emby_wait_image',
    service: 'emby',
    type: 'checkbox',
  },
  settings_emby_wait_image_max: {
    group: 'settings',
    field: 'emby_wait_image_max',
    service: 'emby',
    type: 'number',
  },
  settings_emby_wait_image_interval: {
    group: 'settings',
    field: 'emby_wait_image_interval',
    service: 'emby',
    type: 'number',
  },

  // ===== TMDB =====
  settings_tmdb_api_key: {
    group: 'settings',
    field: 'tmdb_api_key',
    service: 'tmdb',
    type: 'string',
    sensitive: true,
  },
  settings_tmdb_safe_early_stop: {
    group: 'settings',
    field: 'tmdb_safe_early_stop',
    service: 'tmdb',
    type: 'checkbox',
  },
  settings_tmdb_enable_external_id_recall: {
    group: 'settings',
    field: 'tmdb_enable_external_id_recall',
    service: 'tmdb',
    type: 'checkbox',
  },
  settings_tmdb_external_id_recall_timeout_sec: {
    group: 'settings',
    field: 'tmdb_external_id_recall_timeout_sec',
    service: 'tmdb',
    type: 'number',
  },
  // 后端是逗号分隔的 str（imdb_suggest,douban_suggest），前端也按字符串存取。
  settings_tmdb_external_id_recall_providers: {
    group: 'settings',
    field: 'tmdb_external_id_recall_providers',
    service: 'tmdb',
    type: 'string',
  },

  // ===== Webhook =====
  settings_webhook_secret: {
    group: 'settings',
    field: 'webhook_secret',
    service: 'webhook',
    type: 'string',
    sensitive: true,
  },
  settings_webhook_allowed_ips: {
    group: 'settings',
    field: 'webhook_allowed_ips',
    service: 'webhook',
    type: 'list',
  },
  settings_webhook_trust_proxy: {
    group: 'settings',
    field: 'webhook_trust_proxy',
    service: 'webhook',
    type: 'checkbox',
  },
  settings_webhook_trusted_proxy_ips: {
    group: 'settings',
    field: 'webhook_trusted_proxy_ips',
    service: 'webhook',
    type: 'list',
  },
  // /metrics 的 Bearer Token（api/metrics.py）：没配时接口关闭（403），每次请求现读，保存后立即生效
  settings_metrics_token: {
    group: 'settings',
    field: 'metrics_token',
    service: 'webhook',
    type: 'string',
    sensitive: true,
  },

  // ===== Notifier =====
  notifier_notifier_types: {
    group: 'notifier',
    field: 'notifier_types',
    service: 'notifier',
    type: 'list',
    submitAs: 'csv',
  },
  notifier_notifier_queue_size: {
    group: 'notifier',
    field: 'notifier_queue_size',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_concurrency: {
    group: 'notifier',
    field: 'notifier_concurrency',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_timeout: {
    group: 'notifier',
    field: 'notifier_timeout',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_enqueue_timeout: {
    group: 'notifier',
    field: 'notifier_enqueue_timeout',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_parallel: {
    group: 'notifier',
    field: 'notifier_parallel',
    service: 'notifier',
    type: 'checkbox',
  },
  notifier_notifier_require_all: {
    group: 'notifier',
    field: 'notifier_require_all',
    service: 'notifier',
    type: 'checkbox',
  },
  notifier_notifier_dry_run: {
    group: 'notifier',
    field: 'notifier_dry_run',
    service: 'notifier',
    type: 'checkbox',
  },
  notifier_notifier_max_retry: {
    group: 'notifier',
    field: 'notifier_max_retry',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_backoff_base: {
    group: 'notifier',
    field: 'notifier_backoff_base',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_backoff_max: {
    group: 'notifier',
    field: 'notifier_backoff_max',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_jitter: {
    group: 'notifier',
    field: 'notifier_jitter',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_agg_window: {
    group: 'notifier',
    field: 'notifier_agg_window',
    service: 'notifier',
    type: 'number',
  },
  notifier_notifier_agg_max: {
    group: 'notifier',
    field: 'notifier_agg_max',
    service: 'notifier',
    type: 'number',
  },
  notifier_episode_dedup_strategy: {
    group: 'notifier',
    field: 'episode_dedup_strategy',
    service: 'notifier',
    type: 'enum',
  },
  notifier_dedup_ttl: {
    group: 'notifier',
    field: 'dedup_ttl',
    service: 'notifier',
    type: 'number',
  },
  notifier_dedup_max_size: {
    group: 'notifier',
    field: 'dedup_max_size',
    service: 'notifier',
    type: 'number',
  },
  notifier_dedup_persistent: {
    group: 'notifier',
    field: 'dedup_persistent',
    service: 'notifier',
    type: 'checkbox',
  },

  // ===== Telegram =====
  telegram_bot_token: {
    group: 'telegram',
    field: 'bot_token',
    service: 'telegram',
    type: 'string',
    sensitive: true,
  },
  telegram_chat_id: { group: 'telegram', field: 'chat_id', service: 'telegram', type: 'string' },
  telegram_bot_mode: { group: 'telegram', field: 'bot_mode', service: 'telegram', type: 'enum' },
  telegram_poll_timeout: {
    group: 'telegram',
    field: 'poll_timeout',
    service: 'telegram',
    type: 'number',
  },
  telegram_inbound_enabled: {
    group: 'telegram',
    field: 'inbound_enabled',
    service: 'telegram',
    type: 'checkbox',
  },
  telegram_outbox_enabled: {
    group: 'telegram',
    field: 'outbox_enabled',
    service: 'telegram',
    type: 'checkbox',
  },
  telegram_allowed_user_ids: {
    group: 'telegram',
    field: 'allowed_user_ids',
    service: 'telegram',
    type: 'list',
  },
  telegram_allowed_chat_ids: {
    group: 'telegram',
    field: 'allowed_chat_ids',
    service: 'telegram',
    type: 'list',
  },
  telegram_webhook_secret: {
    group: 'telegram',
    field: 'webhook_secret',
    service: 'telegram',
    type: 'string',
    sensitive: true,
  },

  // ===== Cloud115 =====
  cloud115_cookie: {
    group: 'cloud115',
    field: 'cookie',
    service: 'cloud115',
    type: 'string',
    sensitive: true,
  },
  cloud115_qr_app: { group: 'cloud115', field: 'qr_app', service: 'cloud115', type: 'enum' },
  cloud115_dup_mode: { group: 'cloud115', field: 'dup_mode', service: 'cloud115', type: 'enum' },
  cloud115_dup_window: {
    group: 'cloud115',
    field: 'dup_window',
    service: 'cloud115',
    type: 'number',
  },
  cloud115_health_enabled: {
    group: 'cloud115',
    field: 'health_enabled',
    service: 'cloud115',
    type: 'checkbox',
  },
  cloud115_poll_on_submit: {
    group: 'cloud115',
    field: 'poll_on_submit',
    service: 'cloud115',
    type: 'checkbox',
  },

  // ===== Rapid 转存（独立 rail 入口，但 group 仍属 cloud115，后端 payload 不变） =====
  cloud115_rapid_enabled: {
    group: 'cloud115',
    field: 'rapid_enabled',
    service: 'rapid',
    type: 'checkbox',
  },
  cloud115_rapid_batch_max_concurrency: {
    group: 'cloud115',
    field: 'rapid_batch_max_concurrency',
    service: 'rapid',
    type: 'number',
  },
  cloud115_rapid_temp_resource_ttl_seconds: {
    group: 'cloud115',
    field: 'rapid_temp_resource_ttl_seconds',
    service: 'rapid',
    type: 'number',
  },
  cloud115_rapid_cleanup_batch_size: {
    group: 'cloud115',
    field: 'rapid_cleanup_batch_size',
    service: 'rapid',
    type: 'number',
  },
  cloud115_rapid_cleanup_interval_seconds: {
    group: 'cloud115',
    field: 'rapid_cleanup_interval_seconds',
    service: 'rapid',
    type: 'number',
  },
  // 本地缓存（spool）：字节数，界面按 GB 展示与输入。
  cloud115_rapid_spool_max_bytes: {
    group: 'cloud115',
    field: 'rapid_spool_max_bytes',
    service: 'rapid',
    type: 'number',
  },
  cloud115_rapid_spool_min_free_bytes: {
    group: 'cloud115',
    field: 'rapid_spool_min_free_bytes',
    service: 'rapid',
    type: 'number',
  },

  // ===== CloudDrive2（cd2）投递（独立 rail 入口，后端 group=crawler_cd2 / .env） =====
  crawler_cd2_enabled: { group: 'crawler_cd2', field: 'enabled', service: 'cd2', type: 'checkbox' },
  crawler_cd2_mode: { group: 'crawler_cd2', field: 'mode', service: 'cd2', type: 'string' },
  crawler_cd2_base_url: { group: 'crawler_cd2', field: 'base_url', service: 'cd2', type: 'string' },
  crawler_cd2_save_path: {
    group: 'crawler_cd2',
    field: 'save_path',
    service: 'cd2',
    type: 'string',
  },
  crawler_cd2_username: { group: 'crawler_cd2', field: 'username', service: 'cd2', type: 'string' },
  crawler_cd2_password: {
    group: 'crawler_cd2',
    field: 'password',
    service: 'cd2',
    type: 'string',
    sensitive: true,
  },
  crawler_cd2_grpc_addr: {
    group: 'crawler_cd2',
    field: 'grpc_addr',
    service: 'cd2',
    type: 'string',
  },
  crawler_cd2_token: {
    group: 'crawler_cd2',
    field: 'token',
    service: 'cd2',
    type: 'string',
    sensitive: true,
  },
  crawler_cd2_cloud_name: {
    group: 'crawler_cd2',
    field: 'cloud_name',
    service: 'cd2',
    type: 'string',
  },
  crawler_cd2_cloud_account_id: {
    group: 'crawler_cd2',
    field: 'cloud_account_id',
    service: 'cd2',
    type: 'string',
  },
  crawler_cd2_auto_mkdir: {
    group: 'crawler_cd2',
    field: 'auto_mkdir',
    service: 'cd2',
    type: 'checkbox',
  },
  crawler_cd2_webhook_secret: {
    group: 'crawler_cd2',
    field: 'webhook_secret',
    service: 'cd2',
    type: 'string',
    sensitive: true,
  },

  // ===== Forward =====
  forward_enabled: { group: 'forward', field: 'enabled', service: 'forward', type: 'checkbox' },
  forward_debug: { group: 'forward', field: 'debug', service: 'forward', type: 'checkbox' },
  forward_season_filter: {
    group: 'forward',
    field: 'season_filter',
    service: 'forward',
    type: 'checkbox',
  },
  forward_sub_cache_ttl: {
    group: 'forward',
    field: 'sub_cache_ttl',
    service: 'forward',
    type: 'number',
  },
  forward_mediahelp_base: {
    group: 'forward',
    field: 'mediahelp_base',
    service: 'forward',
    type: 'string',
  },
  forward_mediahelp_username: {
    group: 'forward',
    field: 'mediahelp_username',
    service: 'forward',
    type: 'string',
  },
  forward_mediahelp_password: {
    group: 'forward',
    field: 'mediahelp_password',
    service: 'forward',
    type: 'string',
    sensitive: true,
  },
  forward_token: {
    group: 'forward',
    field: 'token',
    service: 'forward',
    type: 'string',
    sensitive: true,
  },
  forward_allow_no_token: {
    group: 'forward',
    field: 'allow_no_token',
    service: 'forward',
    type: 'checkbox',
  },
  forward_rex_session_ttl_days: {
    group: 'forward',
    field: 'rex_session_ttl_days',
    service: 'forward',
    type: 'number',
  },
  forward_rex_session_auto_renew: {
    group: 'forward',
    field: 'rex_session_auto_renew',
    service: 'forward',
    type: 'checkbox',
  },
  forward_allow_public_notify: {
    group: 'forward',
    field: 'allow_public_notify',
    service: 'forward',
    type: 'checkbox',
  },

  // ===== HDHive =====
  hdhive_checkin_enabled: {
    group: 'hdhive',
    field: 'checkin_enabled',
    service: 'hdhive',
    type: 'checkbox',
  },
  hdhive_login_discovery_enabled: {
    group: 'hdhive',
    field: 'login_discovery_enabled',
    service: 'hdhive',
    type: 'checkbox',
  },
  hdhive_login_action_id_override: {
    group: 'hdhive',
    field: 'login_action_id_override',
    service: 'hdhive',
    type: 'string',
  },
  hdhive_login_discovery_ttl_sec: {
    group: 'hdhive',
    field: 'login_discovery_ttl_sec',
    service: 'hdhive',
    type: 'number',
  },
  hdhive_checkin_schedule_mode: {
    group: 'hdhive',
    field: 'checkin_schedule_mode',
    service: 'hdhive',
    type: 'enum',
  },
  hdhive_checkin_random_window_start: {
    group: 'hdhive',
    field: 'checkin_random_window_start',
    service: 'hdhive',
    type: 'time',
  },
  hdhive_checkin_random_window_end: {
    group: 'hdhive',
    field: 'checkin_random_window_end',
    service: 'hdhive',
    type: 'time',
  },
  hdhive_checkin_cron: {
    group: 'hdhive',
    field: 'checkin_cron',
    service: 'hdhive',
    type: 'string',
  },
  hdhive_checkin_discovery_enabled: {
    group: 'hdhive',
    field: 'checkin_discovery_enabled',
    service: 'hdhive',
    type: 'checkbox',
  },
  hdhive_checkin_action_id_override: {
    group: 'hdhive',
    field: 'checkin_action_id_override',
    service: 'hdhive',
    type: 'string',
  },
  hdhive_checkin_discovery_ttl_sec: {
    group: 'hdhive',
    field: 'checkin_discovery_ttl_sec',
    service: 'hdhive',
    type: 'number',
  },
}

// hdhive_accounts 是数组（不进 FieldInput），但作为"额外字段"参与 flatten/unflatten 与 dirty 检测
const EXTRA_FIELDS: Array<{ id: string; group: string; field: string; service: ServiceId }> = [
  { id: 'hdhive_accounts', group: 'hdhive', field: 'hdhive_accounts', service: 'hdhive' },
  {
    id: 'hdhive_checkin_next_run_at',
    group: 'hdhive',
    field: 'checkin_next_run_at',
    service: 'hdhive',
  },
  {
    id: 'hdhive_checkin_planned_for_date',
    group: 'hdhive',
    field: 'checkin_planned_for_date',
    service: 'hdhive',
  },
]

interface FlatEntry {
  group: string
  field: string
  service: ServiceId
}

const ID_TO_ENTRY: Record<string, FlatEntry> = {}
for (const [id, meta] of Object.entries(FIELD_REGISTRY)) {
  ID_TO_ENTRY[id] = { group: meta.group, field: meta.field, service: meta.service }
}
for (const x of EXTRA_FIELDS) {
  ID_TO_ENTRY[x.id] = { group: x.group, field: x.field, service: x.service }
}

const GROUP_FIELD_TO_ID: Record<string, string> = {}
for (const [id, entry] of Object.entries(ID_TO_ENTRY)) {
  GROUP_FIELD_TO_ID[`${entry.group}:${entry.field}`] = id
}

export function serviceForFieldId(id: string): ServiceId | null {
  return ID_TO_ENTRY[id]?.service ?? null
}

/** 后端报错里的 group.field → 前端字段 id */
export function fieldIdFor(group: string, field: string): string | null {
  return GROUP_FIELD_TO_ID[`${group}:${field}`] ?? null
}

export function fieldsForService(serviceId: ServiceId): Array<{ id: string } & FieldMeta> {
  return Object.entries(FIELD_REGISTRY)
    .filter(([, meta]) => meta.service === serviceId)
    .map(([id, meta]) => ({ id, ...meta }))
}

/** 把后端 nested config 拉平成 { 字段id: 值 } */
export function flattenConfig(config: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const [id, entry] of Object.entries(ID_TO_ENTRY)) {
    const group = config?.[entry.group] as Record<string, unknown> | undefined
    if (!group || typeof group !== 'object') continue
    const v = group[entry.field]
    if (v !== undefined) out[id] = v
  }
  return out
}

function toSubmitValue(id: string, v: unknown): unknown {
  if (FIELD_REGISTRY[id]?.submitAs !== 'csv' || !Array.isArray(v)) return v
  return v
    .map((item) => String(item ?? '').trim())
    .filter(Boolean)
    .join(',')
}

/** 把扁平 dirty payload 重新嵌成 { group: { field: 值 } } */
export function unflattenPayload(
  flat: Record<string, unknown>,
): Record<string, Record<string, unknown>> {
  const out: Record<string, Record<string, unknown>> = {}
  for (const [id, v] of Object.entries(flat)) {
    const entry = ID_TO_ENTRY[id]
    if (!entry) continue
    if (!out[entry.group]) out[entry.group] = {}
    out[entry.group][entry.field] = toSubmitValue(id, v)
  }
  return out
}

/** list 类型字段：后端可能返回逗号字符串或数组，统一归一为数组（与 dataLayer 对齐） */
export function normalizeListFields(flat: Record<string, unknown>): void {
  for (const [id, v] of Object.entries(flat)) {
    const meta = FIELD_REGISTRY[id]
    if (!meta || meta.type !== 'list') continue
    if (typeof v === 'string') {
      flat[id] = v
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
    } else if (v == null) {
      flat[id] = []
    }
  }
}

export const KNOWN_FIELD_IDS: ReadonlySet<string> = new Set(Object.keys(ID_TO_ENTRY))
