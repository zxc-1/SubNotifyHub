// features/strm/api.ts —— STRM 页用到的原生媒体接口
// 后端：admin/routes_media_strm_tasks.py（任务）、routes_media_strm.py（profile、产物）、
// routes_media_share_playback.py（分享播放）、routes_media_config_tools.py（URL 参数），都挂在 /api/media。
// 写请求一律走意图对象（幂等键、结果未知），见 api/media/request.ts；DELETE 的版本号放查询参数。
import type { ApiClient } from '@/api/client'
import { MEDIA_API } from '@/api/media/system'
import { createIntent, sendIntent, type WriteIntent } from '@/api/media/request'
import { useApi } from '@/composables/useApi'
import type {
  ReceiptView,
  SharePlaybackGrant,
  SharePlaybackGrantList,
  SharePlaybackReceivePage,
  StrmArtifactPage,
  StrmArtifactState,
  StrmArtifactView,
  StrmProfilePage,
  StrmRunMode,
  StrmTaskDefinition,
  StrmTaskHistoryPage,
  StrmTaskPage,
  StrmTaskPatch,
  StrmTaskView,
  StrmUrlParameterView,
} from '@/types/media'

export interface CursorQuery {
  cursor?: string | null
  limit?: number
}
export interface ArtifactsQuery extends CursorQuery {
  profile_id?: string
  state?: StrmArtifactState
}
export interface ReceivesQuery extends CursorQuery {
  binding_id?: string
}

/** 修改任务时可以只带改的字段；schedule、postprocess 后端逐项合并 */
export type StrmTaskChanges = Omit<StrmTaskPatch, 'expected_revision'>

const enc = encodeURIComponent
const RUN_LABEL: Record<StrmRunMode, string> = {
  full: '全量生成',
  incremental: '增量生成',
  repair: '修复',
}

type TaskRef = Pick<StrmTaskView, 'task_id' | 'revision'>
type ProfileRef = { profile_id: string; revision: number }
type ArtifactRef = { artifact_id: string; revision: number }

const taskPath = (task: Pick<StrmTaskView, 'task_id'>) =>
  `${MEDIA_API}/strm-tasks/${enc(task.task_id)}`
const profilePath = (profile: ProfileRef) => `${MEDIA_API}/strm-profiles/${enc(profile.profile_id)}`
const grantPath = (sourceId: string) => `${MEDIA_API}/share-playback/grants/${enc(sourceId)}`

export const strmIntents = {
  createTaskIntent: (definition: Partial<StrmTaskDefinition> & Pick<StrmTaskDefinition, 'name'>) =>
    createIntent<StrmTaskView>({
      method: 'POST',
      path: `${MEDIA_API}/strm-tasks`,
      body: definition,
      description: `新建 STRM 任务：${definition.name}`,
    }),
  patchTaskIntent: (task: TaskRef, changes: StrmTaskChanges, title: string) =>
    createIntent<StrmTaskView>({
      method: 'PATCH',
      path: taskPath(task),
      body: { expected_revision: task.revision, ...changes },
      description: `保存 STRM 任务：${title}`,
    }),
  /** 归档：映射的 profile 一起归档，已经生成的 STRM 文件不删 */
  archiveTaskIntent: (task: TaskRef, title: string) =>
    createIntent<StrmTaskView>({
      method: 'DELETE',
      path: `${taskPath(task)}?expected_revision=${task.revision}`,
      description: `归档 STRM 任务：${title}`,
    }),
  /** 开着的映射都跑一次全量；已有一轮在跑时后端返回那一轮（created=false） */
  runTaskIntent: (task: TaskRef, title: string) =>
    createIntent<ReceiptView>({
      method: 'POST',
      path: `${taskPath(task)}/runs`,
      body: { expected_revision: task.revision },
      description: `运行 STRM 任务：${title}`,
    }),
  profileRunIntent: (profile: ProfileRef, mode: StrmRunMode, title: string) =>
    createIntent<ReceiptView>({
      method: 'POST',
      path: `${profilePath(profile)}/runs`,
      body: { expected_revision: profile.revision, mode },
      description: `${RUN_LABEL[mode]} STRM：${title}`,
    }),
  archiveProfileIntent: (profile: ProfileRef, title: string) =>
    createIntent<unknown>({
      method: 'DELETE',
      path: `${profilePath(profile)}?expected_revision=${profile.revision}`,
      description: `归档 STRM 生成配置：${title}`,
    }),
  /** 换一份播放授权：旧的 STRM 链接作废，文件重写 */
  rotateGrantIntent: (artifact: ArtifactRef, title: string) =>
    createIntent<ReceiptView>({
      method: 'POST',
      path: `${MEDIA_API}/artifacts/${enc(artifact.artifact_id)}/playback-grants/rotate`,
      body: { expected_revision: artifact.revision },
      description: `轮换播放授权：${title}`,
    }),
  revokeGrantIntent: (sourceId: string, title: string) =>
    createIntent<SharePlaybackGrant>({
      method: 'DELETE',
      path: grantPath(sourceId),
      description: `撤销分享播放授权：${title}`,
    }),
  reissueGrantIntent: (sourceId: string, title: string) =>
    createIntent<SharePlaybackGrantList>({
      method: 'POST',
      path: `${grantPath(sourceId)}/reissue`,
      description: `重签分享播放授权：${title}`,
    }),
  /** 立即清理过期的播放复制（和定时清理同一个任务） */
  cleanupIntent: () =>
    createIntent<ReceiptView>({
      method: 'POST',
      path: `${MEDIA_API}/share-playback/cleanup`,
      description: '清理分享播放的复制',
    }),
  /** 版本号和全局配置共用；空对象恢复默认 */
  urlParamsIntent: (revision: number, parameters: Record<string, string>) =>
    createIntent<StrmUrlParameterView>({
      method: 'PUT',
      path: `${MEDIA_API}/config-tools/strm-url-params`,
      body: { expected_revision: revision, parameters },
      description: '保存 STRM 的 URL 参数',
    }),
}

export function strmApi(api: ApiClient) {
  const get = <T>(path: string, params?: Record<string, unknown>, signal?: AbortSignal) =>
    api.get<T>(`${MEDIA_API}${path}`, params, { signal, noCache: true })
  const task = (id: string) => `/strm-tasks/${enc(id)}`

  return {
    tasks: (signal?: AbortSignal) => get<StrmTaskPage>('/strm-tasks', undefined, signal),
    task: (id: string, signal?: AbortSignal) => get<StrmTaskView>(task(id), undefined, signal),
    history: (id: string, query: CursorQuery = {}, signal?: AbortSignal) =>
      get<StrmTaskHistoryPage>(`${task(id)}/history`, { ...query }, signal),
    profiles: (query: CursorQuery = {}, signal?: AbortSignal) =>
      get<StrmProfilePage>('/strm-profiles', { ...query }, signal),
    artifacts: (query: ArtifactsQuery = {}, signal?: AbortSignal) =>
      get<StrmArtifactPage>('/artifacts', { ...query }, signal),
    artifact: (id: string, signal?: AbortSignal) =>
      get<StrmArtifactView>(`/artifacts/${enc(id)}`, undefined, signal),
    recentReceives: (query: ReceivesQuery = {}, signal?: AbortSignal) =>
      get<SharePlaybackReceivePage>('/share-playback/recent-receives', { ...query }, signal),
    urlParams: (signal?: AbortSignal) =>
      get<StrmUrlParameterView>('/config-tools/strm-url-params', undefined, signal),
    ...strmIntents,
    send: <T>(intent: WriteIntent<T>) => sendIntent(api, intent),
  }
}

export function useStrmApi() {
  return strmApi(useApi())
}

export type StrmApi = ReturnType<typeof strmApi>
