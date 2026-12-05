// features/subscriptions/api.ts —— 订阅页用到的原生媒体接口
// 后端：admin/routes_media_subscriptions.py、routes_media_subscription_lifecycle.py、routes_media_catalog.py、
// routes_media_search.py、routes_media_cloud_accounts.py、routes_media_strm.py，都挂在 /api/media。
// 写请求一律走意图对象（幂等键、结果未知），见 api/media/request.ts；DELETE 的版本号放查询参数（不带请求体）；
// 带分享链接或密码的请求标成敏感，结果未知时只记描述、不落盘请求体。
import type { ApiClient } from '@/api/client'
import { MEDIA_API } from '@/api/media/system'
import { createIntent, sendIntent, type WriteIntent } from '@/api/media/request'
import { useApi } from '@/composables/useApi'
import type {
  BatchEditResult,
  BatchRunPage,
  CatalogPage,
  CatalogSeason,
  CatalogTitle,
  CleanupPreview,
  CloudAccountView,
  DirPage,
  JobReceipt,
  ManualSourceChange,
  ManualSourcesView,
  ReceiptView,
  RefetchScope,
  SearchCandidatePage,
  SearchSummary,
  StrmProfilePage,
  SubscriptionCreateBody,
  SubscriptionCreateResult,
  SubscriptionDefaultsView,
  SubscriptionItemPage,
  SubscriptionPage,
  SubscriptionPatch,
  SubscriptionRecommendations,
  SubscriptionRunPage,
  SubscriptionView,
} from '@/types/media'

export type Lifecycle = SubscriptionView['lifecycle']
export type MediaType = SubscriptionView['media_type']
export type BatchAction = 'pause' | 'resume' | 'archive'
export type DiscoverCollection = 'popular-movies' | 'popular-tv' | 'trending-mixed'

export interface SubscriptionsQuery {
  /** 同时搜 title 和 display_name */
  title?: string
  lifecycle?: Lifecycle
  media_type?: MediaType
  binding_id?: string
  progress?: 'complete' | 'incomplete'
  limit?: number
  cursor?: string | null
}

export interface ItemsQuery {
  season?: number
  acquisition_state?: 'wanted' | 'waiting' | 'verified' | 'unknown'
  limit?: number
  cursor?: string | null
}

export interface CursorQuery {
  limit?: number
  cursor?: string | null
}

export interface CandidatesQuery extends CursorQuery {
  decision?: 'accepted' | 'rejected' | 'review' | 'unavailable'
  resource_kind?: 'share' | 'magnet' | 'unknown'
}

export interface CatalogQuery {
  query: string
  media_type?: MediaType
  year?: number
}

export interface DirectoriesQuery extends CursorQuery {
  binding_id: string
  parent_id: string
  include_files?: boolean
}

export interface SourceInput {
  url: string
  password?: string | null
  resource_kind?: 'share' | 'magnet' | null
}

export interface SourceChanges {
  enabled?: boolean
  url?: string
  password?: string | null
  resource_kind?: 'share' | 'magnet' | null
}

const BATCH_RUN_PAGE = 50
const enc = encodeURIComponent
const BATCH_LABEL: Record<BatchAction, string> = { pause: '暂停', resume: '恢复', archive: '归档' }

type SubRef = Pick<SubscriptionView, 'subscription_id' | 'revision'>

export function subscriptionsApi(api: ApiClient) {
  const get = <T>(path: string, params?: Record<string, unknown>, signal?: AbortSignal) =>
    api.get<T>(`${MEDIA_API}${path}`, params, { signal, noCache: true })
  const sub = (id: string) => `/subscriptions/${enc(id)}`

  return {
    list: (query: SubscriptionsQuery, signal?: AbortSignal) =>
      get<SubscriptionPage>('/subscriptions', { ...query }, signal),
    get: (id: string, signal?: AbortSignal) => get<SubscriptionView>(sub(id), undefined, signal),
    items: (id: string, query: ItemsQuery = {}, signal?: AbortSignal) =>
      get<SubscriptionItemPage>(`${sub(id)}/items`, { ...query }, signal),
    runs: (id: string, query: CursorQuery = {}, signal?: AbortSignal) =>
      get<SubscriptionRunPage>(`${sub(id)}/runs`, { ...query }, signal),
    sources: (id: string, signal?: AbortSignal) =>
      get<ManualSourcesView>(`${sub(id)}/sources`, undefined, signal),
    searchSummary: (jobId: string, signal?: AbortSignal) =>
      get<SearchSummary>(`/search-results/${enc(jobId)}`, undefined, signal),
    candidates: (jobId: string, query: CandidatesQuery = {}, signal?: AbortSignal) =>
      get<SearchCandidatePage>(`/search-results/${enc(jobId)}/candidates`, { ...query }, signal),
    batchRunItems: (batchId: string, cursor: string | null, signal?: AbortSignal) =>
      get<BatchRunPage>(
        `/subscriptions/batch-runs/${enc(batchId)}/items`,
        { cursor, limit: BATCH_RUN_PAGE },
        signal,
      ),
    defaults: (signal?: AbortSignal) =>
      get<SubscriptionDefaultsView>('/subscription-defaults', undefined, signal),
    catalogSearch: (query: CatalogQuery, signal?: AbortSignal) =>
      get<CatalogPage>('/catalog/search', { ...query }, signal),
    catalogTitle: (mediaType: MediaType, tmdbId: number, signal?: AbortSignal) =>
      get<CatalogTitle>(`/catalog/${mediaType}/${tmdbId}`, undefined, signal),
    catalogSeason: (tmdbId: number, season: number, signal?: AbortSignal) =>
      get<CatalogSeason>(`/catalog/tv/${tmdbId}`, { season }, signal),
    discover: (collection: DiscoverCollection, page = 1, signal?: AbortSignal) =>
      get<SubscriptionRecommendations>(`/subscriptions/discover/${collection}`, { page }, signal),
    videoExtensions: (signal?: AbortSignal) =>
      get<string[]>('/subscriptions/video-extensions', undefined, signal),
    cloudAccounts: (signal?: AbortSignal) =>
      get<CloudAccountView[]>('/cloud-accounts', undefined, signal),
    directories: (query: DirectoriesQuery, signal?: AbortSignal) =>
      get<DirPage>('/directories', { ...query }, signal),
    strmProfiles: (query: CursorQuery = {}, signal?: AbortSignal) =>
      get<StrmProfilePage>('/strm-profiles', { ...query }, signal),
    ...subscriptionIntents,
    send: <T>(intent: WriteIntent<T>) => sendIntent(api, intent),
  }
}

export function useSubscriptionsApi() {
  return subscriptionsApi(useApi())
}

export type SubscriptionsApi = ReturnType<typeof subscriptionsApi>

/** 只拼请求、不发请求的部分，单测可以直接用真的 */
export const subscriptionIntents = {
  createIntent: (body: SubscriptionCreateBody, title: string) =>
    createIntent<SubscriptionCreateResult>({
      method: 'POST',
      path: `${MEDIA_API}/subscriptions`,
      body,
      description: `新建订阅：${title}`,
    }),
  /** 只带改动的字段；版本号用订阅自己的 */
  patchIntent: (
    sub: SubRef,
    changes: Omit<SubscriptionPatch, 'expected_revision'>,
    title: string,
  ) =>
    createIntent<SubscriptionView>({
      method: 'PATCH',
      path: subPath(sub),
      body: { expected_revision: sub.revision, ...changes },
      description: `保存订阅：${title}`,
    }),
  runIntent: (sub: SubRef, title: string) => action<ReceiptView>(sub, 'run', `立即运行：${title}`),
  pauseIntent: (sub: SubRef, title: string) =>
    action<SubscriptionView>(sub, 'pause', `暂停订阅：${title}`),
  resumeIntent: (sub: SubRef, title: string) =>
    action<SubscriptionView>(sub, 'resume', `恢复订阅：${title}`),
  searchIntent: (sub: SubRef, title: string) =>
    action<JobReceipt>(sub, 'search', `搜索预览：${title}`),
  /** 归档：有活动任务时后端回 409；不删文件 */
  archiveIntent: (sub: SubRef, title: string) =>
    createIntent<SubscriptionView>({
      method: 'DELETE',
      path: `${subPath(sub)}?expected_revision=${sub.revision}`,
      description: `归档订阅：${title}`,
    }),
  batchIntent: (batch: BatchAction, subs: readonly SubRef[]) =>
    createIntent<BatchEditResult>({
      method: 'POST',
      path: `${MEDIA_API}/subscriptions/batch-${batch}`,
      body: {
        items: subs.map((s) => ({
          subscription_id: s.subscription_id,
          expected_revision: s.revision,
        })),
      },
      description: `批量${BATCH_LABEL[batch]} ${subs.length} 个订阅`,
    }),
  batchRunIntent: () =>
    createIntent<ReceiptView>({
      method: 'POST',
      path: `${MEDIA_API}/subscriptions/batch-runs`,
      body: { scope: 'all_active' },
      description: '运行全部启用的订阅',
    }),
  /** 剧集带季和集的范围（每季 all 或集号）；电影不带范围 */
  refetchIntent: (sub: SubRef, scope: RefetchScope | null, title: string) =>
    createIntent<ReceiptView>({
      method: 'POST',
      path: `${subPath(sub)}/refetch`,
      body: scope
        ? { expected_revision: sub.revision, seasons_episodes: scope }
        : { expected_revision: sub.revision },
      description: `重找：${title}`,
    }),
  addSourceIntent: (sub: SubRef, source: SourceInput, title: string) =>
    createIntent<ManualSourceChange>({
      method: 'POST',
      path: `${subPath(sub)}/sources`,
      body: { expected_revision: sub.revision, ...source },
      description: `添加自选链接：${title}`,
      sensitive: true,
    }),
  patchSourceIntent: (sub: SubRef, sourceId: string, changes: SourceChanges, title: string) =>
    createIntent<ManualSourceChange>({
      method: 'PATCH',
      path: sourcePath(sub, sourceId),
      body: { expected_revision: sub.revision, ...changes },
      description: `修改自选链接：${title}`,
      sensitive: changes.url !== undefined || changes.password !== undefined,
    }),
  deleteSourceIntent: (sub: SubRef, sourceId: string, title: string) =>
    createIntent<ManualSourceChange>({
      method: 'DELETE',
      path: `${sourcePath(sub, sourceId)}?expected_revision=${sub.revision}`,
      description: `删除自选链接：${title}`,
    }),
  revalidateSourceIntent: (sub: SubRef, sourceId: string, title: string) =>
    createIntent<ReceiptView>({
      method: 'POST',
      path: `${sourcePath(sub, sourceId)}/revalidate`,
      body: { expected_revision: sub.revision },
      description: `重新核验自选链接：${title}`,
    }),
  cleanupPreviewIntent: (
    sub: SubRef,
    options: { cloud?: boolean | null; strm?: boolean | null },
    title: string,
  ) =>
    createIntent<CleanupPreview>({
      method: 'POST',
      path: `${subPath(sub)}/cleanup/previews`,
      body: { expected_revision: sub.revision, ...options },
      description: `预览归档清理：${title}`,
    }),
  cleanupConfirmIntent: (
    sub: SubRef,
    preview: Pick<CleanupPreview, 'preview_id' | 'digest'>,
    title: string,
  ) =>
    createIntent<ReceiptView>({
      method: 'POST',
      path: `${subPath(sub)}/cleanup/confirm`,
      body: { preview_id: preview.preview_id, digest: preview.digest },
      description: `归档并清理：${title}`,
    }),
}

function subPath(sub: SubRef): string {
  return `${MEDIA_API}/subscriptions/${enc(sub.subscription_id)}`
}

function sourcePath(sub: SubRef, sourceId: string): string {
  return `${subPath(sub)}/sources/${enc(sourceId)}`
}

function action<T>(sub: SubRef, verb: 'run' | 'pause' | 'resume' | 'search', description: string) {
  return createIntent<T>({
    method: 'POST',
    path: `${subPath(sub)}/${verb}`,
    body: { expected_revision: sub.revision },
    description,
  })
}
