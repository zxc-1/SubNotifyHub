// api/media/directories.ts —— 原生媒体后端的网盘账号和目录（订阅、STRM、整理都要选网盘目录）
// 后端：admin/routes_media_cloud_accounts.py、routes_media_directories.py，挂在 /api/media。
import type { ApiClient } from '@/api/client'
import { useApi } from '@/composables/useApi'
import type {
  BindingView,
  CloudAccountPatch,
  CloudAccountUsageView,
  CloudAccountView,
  CloudProvider,
  DirPage,
} from '@/types/media'
import { createIntent, sendIntent, type WriteIntent } from './request'
import { MEDIA_API } from './system'

export interface DirectoriesQuery {
  binding_id: string
  parent_id: string
  cursor?: string | null
  limit?: number
  include_files?: boolean
}

/** 账号和分享链接的网盘（services/netdisk_rapid/provider_registry.py 的 connection ID） */
const PROVIDERS: Record<string, string> = {
  pan115: '115',
  quark: '夸克',
  uc: 'UC',
  cloud189: '天翼',
  aliyun: '阿里云盘',
  pan123: '123 云盘',
  baidu: '百度网盘',
  pikpak: 'PikPak',
  thunder: '迅雷',
  guangya: '光鸭',
}

/** 网盘的中文名；没见过的原样显示 */
export function providerLabel(provider: string): string {
  return PROVIDERS[provider] ?? provider
}

/**
 * 网盘账号怎么显示：和目录选择器一样写「网盘 · 账号名」，账号名来自 cloud-accounts。
 * 没有账号名（账号列表没读到、账号已经删了）时用 capabilities 里的绑定：后端的 account_hint 是
 * 「provider_id · 绑定 ID 后 6 位」（services/media_workflows/stores/library.py），去掉重复的网盘；
 * 都没有就原样写绑定 ID。
 */
export function bindingLabel(
  bindingId: string,
  accounts: readonly CloudAccountView[],
  bindings: readonly BindingView[] = [],
): string {
  const account = accounts.find((a) => a.binding_id === bindingId)
  if (account) return `${providerLabel(account.provider_id)} · ${account.name}`
  const binding = bindings.find((b) => b.binding_id === bindingId)
  if (!binding) return bindingId
  const prefix = `${binding.provider_id} · `
  const hint = binding.account_hint ?? ''
  const short = hint.startsWith(prefix) ? hint.slice(prefix.length) : hint
  return `${providerLabel(binding.provider_id)} · ${short || bindingId}`
}

/** 网盘根目录的 ID：天翼是 -11，其他网盘是 0（integrations/media_workflows/cloud_drive.py） */
export function rootIdOf(provider: CloudAccountView['provider_id']): string {
  return provider === 'cloud189' ? '-11' : '0'
}

type AccountRef = Pick<CloudAccountView, 'binding_id' | 'revision'>
const accountPath = (bindingId: string) =>
  `${MEDIA_API}/cloud-accounts/${encodeURIComponent(bindingId)}`

export function mediaDirectoriesApi(api: ApiClient) {
  return {
    cloudAccounts: (signal?: AbortSignal) =>
      api.get<CloudAccountView[]>(`${MEDIA_API}/cloud-accounts`, undefined, {
        signal,
        noCache: true,
      }),
    /** 账号还被哪些订阅、STRM、自动任务、分享播放用着（删除前列出来） */
    accountUsage: (bindingId: string, signal?: AbortSignal) =>
      api.get<CloudAccountUsageView>(`${accountPath(bindingId)}/usage`, undefined, {
        signal,
        noCache: true,
      }),
    directories: (query: DirectoriesQuery, signal?: AbortSignal) =>
      api.get<DirPage>(`${MEDIA_API}/directories`, { ...query }, { signal, noCache: true }),
    /** 添加账号不收凭据：后端用这个网盘唯一的凭据来源核对身份（115 是 CLOUD115_COOKIE，其他是秒传凭据库） */
    createAccountIntent(provider: CloudProvider, name: string): WriteIntent<CloudAccountView> {
      return createIntent<CloudAccountView>({
        method: 'POST',
        path: `${MEDIA_API}/cloud-accounts`,
        body: { provider_id: provider, name },
        description: `添加网盘账号：${name}`,
      })
    },
    verifyAccountIntent(account: AccountRef, label: string): WriteIntent<CloudAccountView> {
      return createIntent<CloudAccountView>({
        method: 'POST',
        path: `${accountPath(account.binding_id)}/verify`,
        body: { expected_revision: account.revision },
        description: `核对网盘账号：${label}`,
      })
    },
    defaultAccountIntent(account: AccountRef, label: string): WriteIntent<CloudAccountView> {
      return createIntent<CloudAccountView>({
        method: 'POST',
        path: `${accountPath(account.binding_id)}/set-default`,
        body: { expected_revision: account.revision },
        description: `设为默认网盘账号：${label}`,
      })
    },
    /** 还有在用的会回 ACCOUNT_IN_USE；force 照样删（订阅、STRM 会找不到账号） */
    deleteAccountIntent(
      account: AccountRef,
      label: string,
      force: boolean,
    ): WriteIntent<CloudAccountView> {
      const query = `expected_revision=${account.revision}${force ? '&force=true' : ''}`
      return createIntent<CloudAccountView>({
        method: 'DELETE',
        path: `${accountPath(account.binding_id)}?${query}`,
        description: `删除网盘账号：${label}`,
      })
    },
    /** 改账号（名字、默认目录、停用 / 启用）；版本号是账号自己的 revision */
    accountIntent(
      bindingId: string,
      revision: number,
      changes: Omit<CloudAccountPatch, 'expected_revision'>,
      description: string,
    ): WriteIntent<CloudAccountView> {
      return createIntent<CloudAccountView>({
        method: 'PATCH',
        path: accountPath(bindingId),
        body: { expected_revision: revision, ...changes },
        description,
      })
    },
    send<T>(intent: WriteIntent<T>): Promise<T> {
      return sendIntent(api, intent)
    },
  }
}

export function useMediaDirectoriesApi() {
  return mediaDirectoriesApi(useApi())
}

export type MediaDirectoriesApi = ReturnType<typeof mediaDirectoriesApi>
