// features/hotlist/api.ts —— Hotlist API 薄封装
// 后端：admin/routes_hotlist.py
//   GET  /admin/api/hotlist/list            -> { builtins, subscriptions, snapshots, ignores, pref_chat_id, default_rules, degraded? }
//   POST /admin/api/hotlist/add             -> { chat_id, url|list_url|list_key, mode, sub_policy?, backfill_first?, filters? }
//   POST /admin/api/hotlist/delete          -> { chat_id, list_key }
//   POST /admin/api/hotlist/patch           -> { chat_id, list_key, patch }
//   POST /admin/api/hotlist/backfill-next   -> { chat_id, list_key }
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
  recent_error_count?: number
  last_items?: SnapshotItem[]
  [key: string]: unknown
}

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
}

export interface SubscriptionFilters {
  auto_rules?: AutoRules
  notify_new_items?: boolean
  top_n?: number
  [key: string]: unknown
}

export interface Subscription {
  chat_id: number
  list_key: string
  mode?: 'incremental' | 'digest'
  sub_policy?: 'new_only' | 'paged'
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
  degraded?: boolean
  detail?: string
}

export interface AddSubscriptionInput {
  chat_id: number
  url?: string
  list_key?: string
  mode?: 'incremental' | 'digest'
  sub_policy?: 'new_only' | 'paged'
  backfill_first?: boolean
  filters?: SubscriptionFilters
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

    async backfillNext(chat_id: number, list_key: string): Promise<MutationResult> {
      return api.post<MutationResult>(`${PREFIX}/backfill-next`, { chat_id, list_key })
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
