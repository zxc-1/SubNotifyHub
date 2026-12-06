// features/strm/useStrmTasks.ts —— STRM 任务页的数据和动作
// 任务整表读（不分页），profile 按游标读完（上限 20 页），账号用来写「网盘 · 账号名」。
// 每条映射的产物数用 GET /artifacts?profile_id=…&limit=1 的 total，读完列表后在后台慢慢补（同时最多 4 个）。
// 动作都走写意图：409 版本冲突时重读这个任务并提示再操作一次；有一轮在排队或在跑时改任务、归档回 409 JOB_ALREADY_ACTIVE；
// 没收到结果时页面顶部提示，可以用同一个请求再试，不再试就重新读取。
// 新建 / 编辑的保存（saveTask）把失败的原因交回表单：版本冲突时重读、表单留着；后端 422 的字段对到表单。
// 表单要的全局设置（默认播放地址、任务超时）读 /config，没读到不影响列表，表单就不带默认值。
import { computed, reactive, ref, shallowRef } from 'vue'
import { ApiError } from '@/api/errors'
import { useMediaDirectoriesApi } from '@/api/media/directories'
import { describeMediaError, type MediaErrorView } from '@/api/media/errors'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useMediaSystemApi } from '@/api/media/system'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import { toastReceipt } from '@/features/media/receipt'
import type {
  CloudAccountView,
  StrmProfileView,
  StrmRunMode,
  StrmTaskMapping,
  StrmTaskView,
} from '@/types/media'
import { useStrmApi } from './api'
import { looseProfiles, taskRows } from './strmView'
import {
  defaultsOf,
  serverErrors,
  submittedMappingIds,
  type DraftErrors,
  type StrmDefaults,
  type TaskSave,
} from './taskDraft'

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

/** 保存任务的结果：失败时的原因交回表单；没收到结果时（unknown）页面顶部接手 */
export interface SaveResult {
  ok: boolean
  unknown?: boolean
  message?: string
  errors?: DraftErrors
}

const SAVE_CONFLICT =
  '这个任务刚被别处改过，已经重新读取。你的改动还在，再点一次保存会按最新版本提交，同样几项会盖掉别处的改动。'
const SAVE_MESSAGES: Record<string, string> = {
  JOB_ALREADY_ACTIVE: '这个任务有一轮在排队或在跑，等它跑完再保存',
  PATH_OUTSIDE_ALLOWED_ROOT:
    '输出目录不在允许的范围内：要放在服务器 MEDIA_STRM_ALLOWED_ROOTS 设置的目录下',
  CREDENTIAL_UNAVAILABLE: '这个网盘账号现在用不了：先到「配置 → 网盘」重新核验',
}
const RUN_LABELS: Record<StrmRunMode, string> = {
  full: '全量生成',
  repair: '修复',
  incremental: '增量生成',
}

export interface StrmActionOptions {
  /** 回执提示上的「查看任务」打开这个作业；不传就不带按钮 */
  openJob?: (jobId: string) => void
}

export function useStrmTasks(options: StrmActionOptions = {}) {
  const api = useStrmApi()
  const dirs = useMediaDirectoriesApi()
  const system = useMediaSystemApi()
  const toast = useToast()
  const { confirm } = useConfirm()

  const loading = ref(false)
  const loadError = shallowRef<MediaErrorView | null>(null)
  const tasks = shallowRef<StrmTaskView[]>([])
  const profiles = shallowRef<StrmProfileView[]>([])
  const accounts = shallowRef<CloudAccountView[]>([])
  /** 表单用的全局设置；没读到是 null */
  const defaults = shallowRef<StrmDefaults | null>(null)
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

  async function loadDefaults(): Promise<void> {
    try {
      defaults.value = defaultsOf(await system.config())
    } catch {
      // 只影响表单里的默认值说明，列表照常
      defaults.value = null
    }
  }

  async function load(): Promise<void> {
    loading.value = true
    loadError.value = null
    void loadDefaults()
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
        // 任务和单独的生成配置都会回这个；排队中的也算
        toast.error('有一轮生成在排队或在跑，等它跑完再操作')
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
      // 202 只是受理（设计 4.3）：说进了队列，不说开始运行；调度暂停时会一直排着
      toastReceipt(toast, `运行「${task.name}」`, 'run', receipt, options.openJob)
      void api.task(task.task_id).then(replaceTask, () => undefined)
    })
  }

  function runProfile(
    profile: StrmProfileView,
    mode: StrmRunMode,
    title: string,
  ): Promise<boolean> {
    return act(profile.profile_id, api.profileRunIntent(profile, mode, title), (receipt) => {
      toastReceipt(toast, `${RUN_LABELS[mode]}「${title}」`, 'run', receipt, options.openJob)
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
      message: `归档「${profile.name}」？以后不再用它生成，已经生成的 STRM 文件不删。如果有订阅用它生成 STRM，那些订阅以后生成会失败，要先到订阅里换一个。`,
      okText: '归档',
      danger: true,
    })
    if (!ok) return false
    return act(profile.profile_id, api.archiveProfileIntent(profile, profile.name), () => {
      profiles.value = profiles.value.filter((p) => p.profile_id !== profile.profile_id)
      toast.success(`「${profile.name}」已归档`)
    })
  }

  function saveMessage(err: unknown, fields: number, general: string[]): string {
    const code = err instanceof ApiError ? err.code : null
    if (code && SAVE_MESSAGES[code]) return SAVE_MESSAGES[code]
    if (fields > 0) {
      return general.length > 0
        ? `${describeMediaError(err).title}：${general.join('；')}`
        : '有几项填得不对，看上面标红的地方'
    }
    return errorText(err)
  }

  /** 新建或保存一个任务；task 是修改时页面上最新的那份（版本号用它的） */
  async function saveTask(task: StrmTaskView | null, save: TaskSave): Promise<SaveResult> {
    let intent: WriteIntent<StrmTaskView>
    if (save.kind === 'create') intent = api.createTaskIntent(save.definition)
    else if (task) intent = api.patchTaskIntent(task, save.changes, task.name)
    else return { ok: false, message: '这个任务已经不在了，关掉表单重新打开', errors: {} }
    const done = (view: StrmTaskView) => {
      replaceTask(view)
      if (save.kind === 'create') toast.success(`已新建「${view.name}」，点「立即运行」开始生成`)
      else {
        toast.success(`「${view.name}」已保存`)
        if ('base_url' in save.changes) {
          toast.info('改了播放地址：在映射上点「修复」才会重写已经生成的文件')
        }
      }
      void refresh()
    }
    const key = task?.task_id ?? 'new-task'
    busy[key] = true
    try {
      done(await api.send(intent))
      return { ok: true }
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = {
          intent: intent as WriteIntent<unknown>,
          done: done as (r: unknown) => void,
        }
        return { ok: false, unknown: true }
      }
      if (isCode(err, 'REVISION_CONFLICT')) {
        await refresh()
        return { ok: false, message: SAVE_CONFLICT, errors: {} }
      }
      const view = describeMediaError(err)
      const mapped = serverErrors(view.fields, submittedMappingIds(save))
      return {
        ok: false,
        message: saveMessage(err, view.fields.length, mapped.general),
        errors: mapped.errors,
      }
    } finally {
      busy[key] = false
    }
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
    defaults,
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
    saveTask,
    resend,
    dismiss,
  }
}

export type StrmTasksStore = ReturnType<typeof useStrmTasks>
