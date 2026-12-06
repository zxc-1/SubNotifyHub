// features/strm/useStrmTasks.ts —— STRM 任务页的数据和动作
// 任务整表读（不分页），profile 按游标读完（上限 20 页），账号用来写「网盘 · 账号名」。
// 每条映射的产物数用 GET /artifacts?profile_id=…&limit=1 的 total，读完列表后在后台慢慢补（同时最多 4 个）。
// 动作都走写意图：409 版本冲突时重读这个任务并提示再操作一次；运行中改任务回 409 JOB_ALREADY_ACTIVE；
// 没收到结果时页面顶部提示，可以用同一个请求再试，不再试就重新读取。
import { computed, reactive, ref, shallowRef } from 'vue'
import { ApiError } from '@/api/errors'
import { useMediaDirectoriesApi } from '@/api/media/directories'
import { describeMediaError, type MediaErrorView } from '@/api/media/errors'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import type {
  CloudAccountView,
  StrmProfileView,
  StrmRunMode,
  StrmTaskMapping,
  StrmTaskView,
} from '@/types/media'
import { useStrmApi } from './api'
import { looseProfiles, taskRows } from './strmView'

const PROFILE_PAGES = 20
const COUNT_CONCURRENCY = 4

export function errorText(err: unknown): string {
  const view = describeMediaError(err)
  return view.message && view.message !== view.title ? `${view.title}：${view.message}` : view.title
}

const isCode = (err: unknown, code: string) => err instanceof ApiError && err.code === code

interface Pending {
  intent: WriteIntent<unknown>
  /** 写成后要做的（更新列表、提示） */
  done: (result: unknown) => void
}
export function useStrmTasks() {
  const api = useStrmApi()
  const dirs = useMediaDirectoriesApi()
  const toast = useToast()
  const { confirm } = useConfirm()

  const loading = ref(false)
  const loadError = shallowRef<MediaErrorView | null>(null)
  const tasks = shallowRef<StrmTaskView[]>([])
  const profiles = shallowRef<StrmProfileView[]>([])
  const accounts = shallowRef<CloudAccountView[]>([])
  /** profile_id → 产物数；还没读到是 undefined，读失败是 null */
  const counts = reactive<Record<string, number | null>>({})
  /** 正在写的对象（任务 ID 或 profile ID） */
  const busy = reactive<Record<string, boolean>>({})
  const pending = shallowRef<Pending | null>(null)

  const rows = computed(() => taskRows(tasks.value, profiles.value))
  const loose = computed(() => looseProfiles(tasks.value, profiles.value))

  async function allProfiles(): Promise<StrmProfileView[]> {
    const out: StrmProfileView[] = []
    let cursor: string | null = null
    for (let page = 0; page < PROFILE_PAGES; page++) {
      const view = await api.profiles({ cursor, limit: 200 })
      out.push(...view.items)
      if (!view.next_cursor) break
      cursor = view.next_cursor
    }
    return out
  }

  async function loadCounts(): Promise<void> {
    const queue = profiles.value.map((p) => p.profile_id).filter((id) => !(id in counts))
    const worker = async () => {
      for (let id = queue.shift(); id !== undefined; id = queue.shift()) {
        try {
          counts[id] = (await api.artifacts({ profile_id: id, limit: 1 })).total ?? null
        } catch {
          // 数不出来只影响这一格，写成「?」，不打断列表
          counts[id] = null
        }
      }
    }
    await Promise.all(Array.from({ length: COUNT_CONCURRENCY }, worker))
  }

  async function load(): Promise<void> {
    loading.value = true
    loadError.value = null
    try {
      const [taskPage, profileList, accountList] = await Promise.all([
        api.tasks(),
        allProfiles(),
        dirs.cloudAccounts(),
      ])
      tasks.value = taskPage.items
      profiles.value = profileList
      accounts.value = accountList
    } catch (err) {
      loadError.value = describeMediaError(err)
      return
    } finally {
      loading.value = false
    }
    void loadCounts()
  }

  /** 冲突或说不准之后只重读任务和 profile（账号不变） */
  async function refresh(): Promise<void> {
    try {
      const [taskPage, profileList] = await Promise.all([api.tasks(), allProfiles()])
      tasks.value = taskPage.items
      profiles.value = profileList
      void loadCounts()
    } catch (err) {
      toast.error(`重新读取失败：${errorText(err)}`)
    }
  }
  function replaceTask(view: StrmTaskView): void {
    const exists = tasks.value.some((t) => t.task_id === view.task_id)
    tasks.value = exists
      ? tasks.value.map((t) => (t.task_id === view.task_id ? view : t))
      : [...tasks.value, view]
  }

  /** 发一个写请求；成功返回 true。key 是这一行的忙碌标记 */
  async function act<T>(
    key: string,
    intent: WriteIntent<T>,
    done: (result: T) => void,
  ): Promise<boolean> {
    busy[key] = true
    try {
      done(await api.send(intent))
      pending.value = null
      return true
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = {
          intent: intent as WriteIntent<unknown>,
          done: done as (r: unknown) => void,
        }
      } else if (isCode(err, 'REVISION_CONFLICT')) {
        await refresh()
        toast.error('刚被别处改过，已经重新读取，请再操作一次')
      } else if (isCode(err, 'JOB_ALREADY_ACTIVE')) {
        toast.error('这个任务正在运行，等这一轮跑完再改')
      } else {
        toast.error(errorText(err))
      }
      return false
    } finally {
      busy[key] = false
    }
  }

  function runTask(task: StrmTaskView): Promise<boolean> {
    return act(task.task_id, api.runTaskIntent(task, task.name), (receipt) => {
      toast.success(
        receipt.created
          ? `「${task.name}」开始运行`
          : `「${task.name}」已经有一轮在跑，已关联到那一轮`,
      )
      void api.task(task.task_id).then(replaceTask, () => undefined)
    })
  }

  function runProfile(
    profile: StrmProfileView,
    mode: StrmRunMode,
    title: string,
  ): Promise<boolean> {
    return act(profile.profile_id, api.profileRunIntent(profile, mode, title), (receipt) => {
      toast.success(receipt.created ? `「${title}」开始运行` : `「${title}」已经有一轮在跑`)
    })
  }

  function patchTask(task: StrmTaskView, changes: Parameters<typeof api.patchTaskIntent>[1]) {
    return act(task.task_id, api.patchTaskIntent(task, changes, task.name), (view) => {
      replaceTask(view)
      void refresh()
    })
  }

  const toggleTask = (task: StrmTaskView, enabled: boolean) => patchTask(task, { enabled })

  function toggleMapping(task: StrmTaskView, mappingId: string, enabled: boolean) {
    const path_mappings: StrmTaskMapping[] = (task.path_mappings ?? []).map((m) =>
      m.mapping_id === mappingId ? { ...m, enabled } : m,
    )
    return patchTask(task, { path_mappings })
  }

  async function archiveTask(task: StrmTaskView): Promise<boolean> {
    const ok = await confirm({
      title: '归档 STRM 任务',
      message: `归档「${task.name}」？以后不再定时生成，已经生成的 STRM 文件不删。`,
      okText: '归档',
      danger: true,
    })
    if (!ok) return false
    return act(task.task_id, api.archiveTaskIntent(task, task.name), () => {
      tasks.value = tasks.value.filter((t) => t.task_id !== task.task_id)
      toast.success(`「${task.name}」已归档`)
      void refresh()
    })
  }

  async function archiveProfile(profile: StrmProfileView): Promise<boolean> {
    const ok = await confirm({
      title: '归档生成配置',
      message: `归档「${profile.name}」？以后不再用它生成，已经生成的 STRM 文件不删。`,
      okText: '归档',
      danger: true,
    })
    if (!ok) return false
    return act(profile.profile_id, api.archiveProfileIntent(profile, profile.name), () => {
      profiles.value = profiles.value.filter((p) => p.profile_id !== profile.profile_id)
      toast.success(`「${profile.name}」已归档`)
    })
  }

  async function resend(): Promise<void> {
    const job = pending.value
    if (job) await act('pending', job.intent, job.done)
  }

  async function dismiss(): Promise<void> {
    const job = pending.value
    if (job) forgetPending(job.intent.key)
    pending.value = null
    await refresh()
  }

  return {
    loading,
    loadError,
    tasks,
    profiles,
    accounts,
    counts,
    busy,
    pending,
    rows,
    loose,
    load,
    refresh,
    replaceTask,
    runTask,
    runProfile,
    toggleTask,
    toggleMapping,
    archiveTask,
    archiveProfile,
    resend,
    dismiss,
  }
}

export type StrmTasksStore = ReturnType<typeof useStrmTasks>
