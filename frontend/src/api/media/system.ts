// api/media/system.ts —— 原生媒体后端的能力、健康、全局配置和队列接口
// 后端：admin/routes_media_system.py，挂在 /api/media（不带 /admin 前缀）。
import { useApi } from '@/composables/useApi'
import type { CapabilitiesView, ConfigView, HealthView, QueueView } from '@/types/media'
import { createIntent, sendIntent, type WriteIntent } from './request'

export const MEDIA_API = '/api/media'

export interface QueuePatch {
  paused?: boolean
  scheduler_paused?: boolean
}

export function useMediaSystemApi() {
  const api = useApi()
  return {
    capabilities(signal?: AbortSignal): Promise<CapabilitiesView> {
      return api.get<CapabilitiesView>(`${MEDIA_API}/capabilities`, undefined, {
        signal,
        noCache: true,
      })
    },
    health(signal?: AbortSignal): Promise<HealthView> {
      return api.get<HealthView>(`${MEDIA_API}/health`, undefined, { signal, noCache: true })
    },
    config(signal?: AbortSignal): Promise<ConfigView> {
      return api.get<ConfigView>(`${MEDIA_API}/config`, undefined, { signal, noCache: true })
    },
    /** 暂停领取 / 暂停定时；revision 用 /health 返回的 queue_revision */
    queueIntent(revision: number, patch: QueuePatch, description: string): WriteIntent<QueueView> {
      return createIntent<QueueView>({
        method: 'PATCH',
        path: `${MEDIA_API}/queue`,
        body: { expected_revision: revision, ...patch },
        description,
      })
    },
    /** PATCH /config 是深合并：只提交改过的字段，字典里的键删不掉 */
    configIntent(
      revision: number,
      patch: Record<string, unknown>,
      description: string,
    ): WriteIntent<ConfigView> {
      return createIntent<ConfigView>({
        method: 'PATCH',
        path: `${MEDIA_API}/config`,
        body: { expected_revision: revision, patch },
        description,
      })
    },
    send<T>(intent: WriteIntent<T>): Promise<T> {
      return sendIntent(api, intent)
    },
  }
}
