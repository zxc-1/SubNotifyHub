// api/media/organization.ts —— 原生媒体后端的整理规则：TMDB 智能目录（MediaHelp 旧格式）、参考和字典、导入导出
// 后端：admin/routes_media_organization_settings.py，挂在 /api/media/organization。订阅设置（P1b）和整理页（P3）共用。
// 旧格式规则整体保存：PUT /legacy-rules 带全局配置的版本号，后端按 MediaHelp 的 tmdbDirectoryConfig 换算成原生规则。
import type { ApiClient } from '@/api/client'
import { useApi } from '@/composables/useApi'
import type {
  LegacyDirectoryInput,
  OrganizationDictionary,
  OrganizationExportView,
  OrganizationImportBody,
  OrganizationImportView,
  OrganizationReference,
  OrganizationRulePage,
  LegacyRulesView,
} from '@/types/media'
import { createIntent, sendIntent, type WriteIntent } from './request'
import { MEDIA_API } from './system'

const BASE = `${MEDIA_API}/organization`

/** 条件里用到的 TMDB 字典 */
export type OrganizationDictionaryName = 'movie-genres' | 'tv-genres' | 'countries' | 'languages'

export function mediaOrganizationApi(api: ApiClient) {
  return {
    reference: (signal?: AbortSignal) =>
      api.get<OrganizationReference>(`${BASE}/reference`, undefined, { signal, noCache: true }),
    dictionary: (name: OrganizationDictionaryName, signal?: AbortSignal) =>
      api.get<OrganizationDictionary>(`${BASE}/reference/${name}`, undefined, {
        signal,
        noCache: true,
      }),
    legacyRules: (signal?: AbortSignal) =>
      api.get<LegacyRulesView>(`${BASE}/legacy-rules`, undefined, { signal, noCache: true }),
    exportDocument: (format: 'native' | 'mediahelp', signal?: AbortSignal) =>
      api.get<OrganizationExportView>(`${BASE}/export`, { format }, { signal, noCache: true }),
    /** 原生整理规则（只读）：旧格式读不出来时拿全局配置的版本号和规则条数 */
    nativeRules: (signal?: AbortSignal) =>
      api.get<OrganizationRulePage>(`${BASE}/rules`, undefined, { signal, noCache: true }),
    /** 整体保存 TMDB 智能目录（目录名 → 规则） */
    saveLegacyRulesIntent(
      revision: number,
      tmdbDirectoryConfig: Record<string, LegacyDirectoryInput>,
      description: string,
    ): WriteIntent<OrganizationImportView> {
      return createIntent<OrganizationImportView>({
        method: 'PUT',
        path: `${BASE}/legacy-rules`,
        body: { expected_revision: revision, tmdbDirectoryConfig },
        description,
      })
    },
    importIntent(
      revision: number,
      document: OrganizationImportBody['document'],
      description: string,
    ): WriteIntent<OrganizationImportView> {
      return createIntent<OrganizationImportView>({
        method: 'POST',
        path: `${BASE}/import`,
        body: { expected_revision: revision, document },
        description,
      })
    },
    send<T>(intent: WriteIntent<T>): Promise<T> {
      return sendIntent(api, intent)
    },
  }
}

export function useMediaOrganizationApi() {
  return mediaOrganizationApi(useApi())
}

export type MediaOrganizationApi = ReturnType<typeof mediaOrganizationApi>
