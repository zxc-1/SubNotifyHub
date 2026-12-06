// features/strm/useStrmArtifacts.ts —— STRM 产物页的数据和动作（设计 6.3「产物」）
// GET /artifacts 只能按 profile 和状态筛，游标分页带 total，按产物 ID 排（stores/strm.py 的 list_artifacts）；
// 后端没有按文字搜索。absolute_path 是服务器上的路径，界面只显示相对路径。
// 筛选下拉里的配置名用任务和 profile 拼（任务名 · 映射 N）；读不到时直接写 profile ID。
// 换播放授权（rotate）只对已生成、文件不见了的产物（别的回 INVALID_STATE），配置有一轮生成在排队或在跑时回 JOB_ALREADY_ACTIVE；
// 换了以后产物先变成「文件不见了」，后台跑一次修复按新授权重写，所以写成后重读这一条。
import { computed, reactive, ref, shallowRef } from 'vue'
import { AbortError, ApiError } from '@/api/errors'
import { describeMediaError, type MediaErrorView } from '@/api/media/errors'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import { toastReceipt } from '@/features/media/receipt'
import type {
  ReceiptView,
  StrmArtifactState,
  StrmArtifactView,
  StrmProfileView,
  StrmTaskView,
} from '@/types/media'
import { useStrmApi, type ArtifactsQuery } from './api'
import { looseProfiles, taskRows } from './strmView'
import { errorText, type StrmActionOptions } from './useStrmTasks'

const PAGE = 50
const PROFILE_PAGES = 20
/** 换授权只对这两种状态（strm.py 的 rotate） */
export const ROTATABLE: readonly string[] = ['committed', 'missing']

/** 筛选；空字符串是全部 */
export interface ArtifactFilter {
  profile_id: string
  state: string
}

export interface ProfileOption {
  value: string
  label: string
}

interface Pending {
  intent: WriteIntent<ReceiptView>
  artifact: StrmArtifactView
}

const isCode = (err: unknown, code: string) => err instanceof ApiError && err.code === code
const ROTATE_MESSAGES: Record<string, string> = {
  JOB_ALREADY_ACTIVE: '这个配置有一轮生成在排队或在跑，等它跑完再换授权',
  INVALID_STATE: '这个文件现在不能换授权：只有已生成或文件不见了的能换',
}

export function useStrmArtifacts(initial: ArtifactFilter, options: StrmActionOptions = {}) {
  const api = useStrmApi()
  const toast = useToast()
  const { confirm } = useConfirm()

  const filter = reactive<ArtifactFilter>({ ...initial })
  const items = shallowRef<StrmArtifactView[]>([])
  const total = ref<number | null>(null)
  const cursor = ref<string | null>(null)
  const loading = ref(false)
  const loadingMore = ref(false)
  const loadError = shallowRef<MediaErrorView | null>(null)
  const busy = reactive<Record<string, boolean>>({})
  const pending = shallowRef<Pending | null>(null)
  const tasks = shallowRef<StrmTaskView[]>([])
  const profiles = shallowRef<StrmProfileView[]>([])
  let controller: AbortController | null = null
  /** 加载更多也会被换筛选打断：旧筛选的下一页不追加到新列表 */
  let moreController: AbortController | null = null

  const profileOptions = computed<ProfileOption[]>(() => {
    const out: ProfileOption[] = []
    for (const row of taskRows(tasks.value, profiles.value)) {
      row.mappings.forEach((m, i) => {
        if (m.profile)
          out.push({ value: m.profile.profile_id, label: `${row.task.name} · 映射 ${i + 1}` })
      })
    }
    for (const p of looseProfiles(tasks.value, profiles.value)) {
      out.push({ value: p.profile_id, label: `${p.name}（其他生成配置）` })
    }
    return out
  })
  /** 没在现有配置里的（已经归档的）写成「已归档的生成配置」 */
  const profileLabel = (id: string) =>
    profileOptions.value.find((o) => o.value === id)?.label ?? '已归档的生成配置'
  const filtered = computed(() => !!filter.profile_id || !!filter.state)

  /** 配置名只用来显示，读不到不影响列表 */
  async function loadCatalog(): Promise<void> {
    try {
      const all: StrmProfileView[] = []
      let next: string | null = null
      const taskPage = await api.tasks()
      for (let i = 0; i < PROFILE_PAGES; i++) {
        const view = await api.profiles({ cursor: next, limit: 200 })
        all.push(...view.items)
        if (!view.next_cursor) break
        next = view.next_cursor
      }
      tasks.value = taskPage.items
      profiles.value = all
    } catch {
      tasks.value = []
      profiles.value = []
    }
  }

  function query(extra: Partial<ArtifactsQuery> = {}): ArtifactsQuery {
    const q: ArtifactsQuery = { limit: PAGE, ...extra }
    if (filter.profile_id) q.profile_id = filter.profile_id
    if (filter.state) q.state = filter.state as StrmArtifactState
    return q
  }

  /** 按现在的筛选从头读；换得快时只认最后一次 */
  async function load(): Promise<void> {
    controller?.abort('superseded')
    moreController?.abort('superseded')
    moreController = null
    loadingMore.value = false
    const request = new AbortController()
    controller = request
    loading.value = true
    loadError.value = null
    try {
      const view = await api.artifacts(query(), request.signal)
      if (controller !== request) return
      items.value = view.items
      total.value = view.total ?? null
      cursor.value = view.next_cursor ?? null
    } catch (err) {
      if (controller !== request || err instanceof AbortError) return
      loadError.value = describeMediaError(err)
    } finally {
      if (controller === request) {
        loading.value = false
        controller = null
      }
    }
  }

  async function more(): Promise<void> {
    if (!cursor.value || loadingMore.value || loading.value) return
    const request = new AbortController()
    moreController = request
    loadingMore.value = true
    try {
      const view = await api.artifacts(query({ cursor: cursor.value }), request.signal)
      if (moreController !== request) return
      items.value = [...items.value, ...view.items]
      total.value = view.total ?? total.value
      cursor.value = view.next_cursor ?? null
    } catch (err) {
      if (moreController !== request || err instanceof AbortError) return
      toast.error(`没读到更多：${errorText(err)}`)
    } finally {
      if (moreController === request) {
        loadingMore.value = false
        moreController = null
      }
    }
  }

  async function reloadItem(id: string): Promise<void> {
    try {
      const fresh = await api.artifact(id)
      items.value = items.value.map((a) => (a.artifact_id === id ? fresh : a))
    } catch (err) {
      if (isCode(err, 'NOT_FOUND')) items.value = items.value.filter((a) => a.artifact_id !== id)
      else toast.error(`重新读取失败：${errorText(err)}`)
    }
  }

  async function sendRotate(intent: WriteIntent<ReceiptView>, artifact: StrmArtifactView) {
    const id = artifact.artifact_id
    busy[id] = true
    try {
      const receipt = await api.send(intent)
      pending.value = null
      // 202 只是受理：重写文件的修复排进了队列（确认框里已经说了旧链接马上作废）
      toastReceipt(toast, '换授权', 'run', receipt, options.openJob)
      await reloadItem(id)
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = { intent, artifact }
      } else if (isCode(err, 'REVISION_CONFLICT')) {
        await reloadItem(id)
        toast.error('这个文件刚被改过，已经重新读取，请再操作一次')
      } else {
        const code = (err instanceof ApiError && err.code) || ''
        toast.error(ROTATE_MESSAGES[code] ?? errorText(err))
      }
    } finally {
      busy[id] = false
    }
  }

  async function rotate(artifact: StrmArtifactView): Promise<void> {
    const ok = await confirm({
      title: '换播放授权',
      message: `给「${artifact.relative_path}」换一份播放授权？旧的 STRM 链接马上作废，后台会按新授权重写这个文件。`,
      okText: '换授权',
      danger: true,
    })
    if (!ok) return
    await sendRotate(api.rotateGrantIntent(artifact, artifact.relative_path), artifact)
  }

  async function resend(): Promise<void> {
    const job = pending.value
    if (job) await sendRotate(job.intent, job.artifact)
  }

  async function dismiss(): Promise<void> {
    const job = pending.value
    if (job) forgetPending(job.intent.key)
    pending.value = null
    await load()
  }

  return {
    filter,
    items,
    total,
    cursor,
    loading,
    loadingMore,
    loadError,
    busy,
    pending,
    profileOptions,
    profileLabel,
    filtered,
    loadCatalog,
    load,
    more,
    rotate,
    resend,
    dismiss,
  }
}
