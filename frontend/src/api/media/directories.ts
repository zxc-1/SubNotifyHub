// api/media/directories.ts —— 原生媒体后端的网盘账号和目录（订阅、STRM、整理都要选网盘目录）
// 后端：admin/routes_media_cloud_accounts.py、routes_media_directories.py，挂在 /api/media。
import type { ApiClient } from '@/api/client'
import { useApi } from '@/composables/useApi'
import type { CloudAccountView, DirPage } from '@/types/media'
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

/** 网盘根目录的 ID：天翼是 -11，其他网盘是 0（integrations/media_workflows/cloud_drive.py） */
export function rootIdOf(provider: CloudAccountView['provider_id']): string {
  return provider === 'cloud189' ? '-11' : '0'
}

export function mediaDirectoriesApi(api: ApiClient) {
  return {
    cloudAccounts: (signal?: AbortSignal) =>
      api.get<CloudAccountView[]>(`${MEDIA_API}/cloud-accounts`, undefined, {
        signal,
        noCache: true,
      }),
    directories: (query: DirectoriesQuery, signal?: AbortSignal) =>
      api.get<DirPage>(`${MEDIA_API}/directories`, { ...query }, { signal, noCache: true }),
  }
}

export function useMediaDirectoriesApi() {
  return mediaDirectoriesApi(useApi())
}

export type MediaDirectoriesApi = ReturnType<typeof mediaDirectoriesApi>
