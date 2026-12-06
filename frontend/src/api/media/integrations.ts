// api/media/integrations.ts —— 集成总线原生卡片用到的接口（设计 6.6）
// 后端：admin/routes_media_emby.py（Emby 行为设置）、routes_media_maintenance.py（回收站密码）、
// routes_media_config_tools.py（通知状态和测试推送）、routes_media_deliveries.py（投递结果）、
// routes_media_re0.py（HDHive OAuth）、routes_media_search.py（搜索来源的密钥），都挂在 /api/media。
// 网盘账号的读写在 directories.ts（订阅、STRM 的目录选择器也用）。
import type { ApiClient } from '@/api/client'
import { useApi } from '@/composables/useApi'
import type {
  DeliveryView,
  EmbyItemSyncView,
  EmbyServerSettings,
  EmbyServerView,
  NotificationChannel,
  NotificationStatus,
  NotificationTestResult,
  RecyclePasswordView,
  Re0Account,
  Re0Authorization,
  Re0Disconnect,
  SearchCredentialFields,
  SearchCredentialResponse,
  SearchSourcePage,
} from '@/types/media'
import { createIntent, sendIntent, type WriteIntent } from './request'
import { MEDIA_API } from './system'

/** Emby 设置只交改过的字段；没保存过时版本号是 0 */
export type EmbyServerChanges = Omit<EmbyServerSettings, 'expected_revision'>
/** 有密钥的搜索来源（application/usecases/media_workflows/search.py 的 _CREDENTIAL_FIELDS） */
export type CredentialSource = 'tg_private' | 'dian115' | 're0'

const enc = encodeURIComponent

export const integrationIntents = {
  embySaveIntent: (revision: number, changes: EmbyServerChanges) =>
    createIntent<EmbyServerView>({
      method: 'PATCH',
      path: `${MEDIA_API}/emby/server`,
      body: { expected_revision: revision, ...changes },
      description: '保存 Emby 原生设置',
    }),
  /** 核对集成设置里的地址和 Key 连的还是绑定的那台 Emby */
  embyVerifyIntent: (revision: number) =>
    createIntent<EmbyServerView>({
      method: 'POST',
      path: `${MEDIA_API}/emby/server/verify`,
      body: { expected_revision: revision },
      description: '核对 Emby 服务器',
    }),
  /** 立即读一遍 Emby 的条目，记下哪些是本项目生成的 STRM（同步删除靠它） */
  embySyncIntent: (revision: number) =>
    createIntent<EmbyItemSyncView>({
      method: 'POST',
      path: `${MEDIA_API}/emby/server/sync-items`,
      body: { expected_revision: revision },
      description: '同步 Emby 条目',
    }),
  /** password 为 null 是清掉；只收已核对的 115 账号 */
  recyclePasswordIntent: (
    bindingId: string,
    revision: number,
    password: string | null,
    label: string,
  ) =>
    createIntent<RecyclePasswordView>({
      method: 'PUT',
      path: `${MEDIA_API}/maintenance/recycle-passwords/${enc(bindingId)}`,
      body: { expected_revision: revision, password },
      description: `${password === null ? '清掉' : '设置'}回收站密码：${label}`,
      sensitive: password !== null,
    }),
  notificationTestIntent: (channel: NotificationChannel = 'all') =>
    createIntent<NotificationTestResult>({
      method: 'POST',
      path: `${MEDIA_API}/config-tools/notifications/test`,
      body: { channel },
      description: '发送测试推送',
    }),
  re0AuthorizeIntent: (account: Pick<Re0Account, 'account_revision'>) =>
    createIntent<Re0Authorization>({
      method: 'POST',
      path: `${MEDIA_API}/search/re0/authorize`,
      body: { expected_revision: account.account_revision },
      description: '开始 HDHive 授权',
    }),
  /** 粘回来的授权码和 state 都算机密 */
  re0ConfirmIntent: (
    challenge: Pick<Re0Authorization, 'challenge_id' | 'challenge_revision'>,
    code: string,
    state: string,
  ) =>
    createIntent<Re0Account>({
      method: 'POST',
      path: `${MEDIA_API}/search/re0/confirm`,
      body: {
        challenge_id: challenge.challenge_id,
        code,
        state,
        expected_revision: challenge.challenge_revision,
      },
      description: '完成 HDHive 授权',
      sensitive: true,
    }),
  re0DisconnectIntent: (account: Pick<Re0Account, 'account_revision'>) =>
    createIntent<Re0Disconnect>({
      method: 'POST',
      path: `${MEDIA_API}/search/re0/disconnect`,
      body: { expected_revision: account.account_revision },
      description: '断开 HDHive 授权',
    }),
  /** 版本号是全局配置的 revision：写进去的是密钥引用 */
  credentialIntent: (
    source: CredentialSource,
    revision: number,
    secret: SearchCredentialFields,
    description: string,
  ) =>
    createIntent<SearchCredentialResponse>({
      method: 'POST',
      path: `${MEDIA_API}/search/credentials/${source}`,
      body: { expected_revision: revision, secret },
      description,
      sensitive: true,
    }),
  /** 撤销要带现在的引用（/config 里这个来源的 credential_ref） */
  revokeCredentialIntent: (
    source: CredentialSource,
    revision: number,
    secretRef: string,
    description: string,
  ) =>
    createIntent<SearchCredentialResponse>({
      method: 'POST',
      path: `${MEDIA_API}/search/credentials/${source}/revoke`,
      body: { expected_revision: revision, secret_ref: secretRef },
      description,
    }),
}

export function mediaIntegrationsApi(api: ApiClient) {
  const get = <T>(path: string, signal?: AbortSignal) =>
    api.get<T>(`${MEDIA_API}${path}`, undefined, { signal, noCache: true })

  return {
    embyServer: (signal?: AbortSignal) => get<EmbyServerView>('/emby/server', signal),
    recyclePassword: (bindingId: string, signal?: AbortSignal) =>
      get<RecyclePasswordView>(`/maintenance/recycle-passwords/${enc(bindingId)}`, signal),
    notificationStatus: (signal?: AbortSignal) =>
      get<NotificationStatus>('/config-tools/notifications/status', signal),
    delivery: (eventId: string, signal?: AbortSignal) =>
      get<DeliveryView>(`/deliveries/${enc(eventId)}`, signal),
    re0Account: (signal?: AbortSignal) => get<Re0Account>('/search/re0/account', signal),
    /** 每个搜索来源现在能不能用、走哪种方式（只读，看本机配置，不去站点搜） */
    searchSources: (signal?: AbortSignal) => get<SearchSourcePage>('/search/sources', signal),
    ...integrationIntents,
    send: <T>(intent: WriteIntent<T>) => sendIntent(api, intent),
  }
}

export function useMediaIntegrationsApi() {
  return mediaIntegrationsApi(useApi())
}

export type MediaIntegrationsApi = ReturnType<typeof mediaIntegrationsApi>
