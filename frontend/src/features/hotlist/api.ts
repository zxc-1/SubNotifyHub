// features/hotlist/api.ts —— Hotlist API 薄封装
// 后端：admin/routes_hotlist.py
//   GET  /admin/api/hotlist/list            -> { builtins, subscriptions, snapshots, ignores, pref_chat_id, default_rules,
//                                                hotlist_enabled, auto_create_enabled, poll_interval_sec, degraded? }
//   POST /admin/api/hotlist/add             -> { chat_id, url|list_url|list_key, filters? }（后端只读这几个键，mode 缺省为 incremental）
//   POST /admin/api/hotlist/delete          -> { chat_id, list_key }
//   POST /admin/api/hotlist/patch           -> { chat_id, list_key, patch }
//   POST /admin/api/hotlist/backfill-next   -> { chat_id, list_key }：同步补抓下一页，返回 BackfillResult；失败为 404 / 409 / 502
//   GET  /admin/api/hotlist/default-rules   -> { rules }
//   PUT  /admin/api/hotlist/default-rules   -> { rules }

import { useApi } from '@/composables/useApi'

const PREFIX = '/admin/api/hotlist'

export interface Builtin {
  key: string
  title: string
  url?: string
  [key: string]: unknown
}

export interface SnapshotItem {
  title?: string
  cover?: string
  url?: string
  rating?: number | string
  year?: number | string
  rank?: number | string
  [key: string]: unknown
}

export interface Snapshot {
  list_key?: string
  list_title?: string
  title?: string
  last_success_ts?: number | string | null
  last_error_ts?: number | string | null
  /** fetch_exception / empty_parse（poller_flow.py update_snapshot_error） */
  last_error_reason?: string
  last_error_detail?: string
  last_items?: SnapshotItem[]
  [key: string]: unknown
}

/** douban_hotlist/rules.py read_auto_rules 认的键；region 后端不读（保留旧数据，界面标「不生效」） */
export interface AutoRules {
  min_rating?: number
  auto_top_n?: number
  year_min?: number
  year_max?: number
  media?: 'movie' | 'tv'
  region?: string
  kw_white?: string[]
  kw_black?: string[]
  block_unrated?: boolean
  /** 豆瓣类型标签（Telegram 里设置，网页不编辑，保存时原样保留） */
  tag_white?: string[]
  tag_black?: string[]
  /** 抓不到条目详情时：缺省 / true 拦截，false 放行 */
  strict_meta?: boolean
}

export interface SubscriptionFilters {
  auto_rules?: AutoRules
  /** 旧版「暂停推送」标记：轮询和补抓都不读（方案 §7.3） */
  notify_new_items?: boolean
  top_n?: number
  /** 补抓游标与页大小（backfill_flow.py 维护） */
  backfill_cursor?: number
  page_size?: number
  [key: string]: unknown
}

export interface Subscription {
  chat_id: number
  list_key: string
  filters?: SubscriptionFilters
  [key: string]: unknown
}

export interface HotlistListPayload {
  builtins: Builtin[]
  subscriptions: Subscription[]
  snapshots: Record<string, Snapshot>
  /** 键为 "<chat_id>::<list_key>" */
  ignores?: Record<string, number>
  ignore_counts?: Record<string, number>
  pref_chat_id?: number | string
  default_rules?: AutoRules
  /** HOTLIST_ENABLED：关闭时不轮询 */
  hotlist_enabled?: boolean
  /** HOTLIST_AUTO_CREATE_SUBS：关闭时只抓榜单，不建订阅 */
  auto_create_enabled?: boolean
  /** HOTLIST_POLL_INTERVAL_SEC */
  poll_interval_sec?: number
  degraded?: boolean
  detail?: string
}

export interface AddSubscriptionInput {
  chat_id: number
  url?: string
  list_key?: string
  filters?: SubscriptionFilters
}

/** 补抓下一页的结果（backfill_flow.py run_backfill_next_page，去掉 ok） */
export interface BackfillResult {
  /** 这一页没有条目（到了榜单末尾），游标不推进 */
  empty?: boolean
  start?: number
  page_size?: number
  fetched?: number
  created_ok?: number
  created_fail?: number
  /** 不符合规则 */
  skipped?: number
  next_cursor?: number
  [key: string]: unknown
}

export interface MutationResult {
  ok?: boolean
  detail?: string
  [key: string]: unknown
}

export function useHotlistApi() {
  const api = useApi()

  return {
    async fetchList(chatId?: number): Promise<HotlistListPayload> {
      const params = chatId ? { chat_id: chatId } : undefined
      return api.get<HotlistListPayload>(`${PREFIX}/list`, params, { cacheMs: 0 })
    },

    async addSubscription(input: AddSubscriptionInput): Promise<MutationResult> {
      return api.post<MutationResult>(`${PREFIX}/add`, input)
    },

    async deleteSubscription(chat_id: number, list_key: string): Promise<MutationResult> {
      return api.post<MutationResult>(`${PREFIX}/delete`, { chat_id, list_key })
    },

    async patchSubscription(
      chat_id: number,
      list_key: string,
      // 值为 null 的键会被后端删除（用于清掉 top_n 等旧值）
      patch: { [K in keyof SubscriptionFilters]?: SubscriptionFilters[K] | null },
    ): Promise<MutationResult> {
      return api.post<MutationResult>(`${PREFIX}/patch`, { chat_id, list_key, patch })
    },

    // 同步执行：一页最多 100 条，每条都要解析豆瓣 → TMDB → 建订阅，默认 15s 超时不够
    async backfillNext(chat_id: number, list_key: string): Promise<BackfillResult> {
      return api.post<BackfillResult>(`${PREFIX}/backfill-next`, { chat_id, list_key }, { timeoutMs: 180_000 })
    },

    async fetchDefaultRules(): Promise<{ rules: AutoRules }> {
      return api.get<{ rules: AutoRules }>(`${PREFIX}/default-rules`)
    },

    async saveDefaultRules(rules: AutoRules): Promise<{ ok?: boolean; rules: AutoRules }> {
      return api.put<{ ok?: boolean; rules: AutoRules }>(`${PREFIX}/default-rules`, { rules })
    },
  }
}

export type HotlistApi = ReturnType<typeof useHotlistApi>
