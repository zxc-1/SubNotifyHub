// features/subscriptions/settings/useSettingsForm.ts —— 订阅设置的读写（设计 6.2「设置」）
// 编辑 /config 的一份副本（settingsDraft.ts），只提交改过的字段。409 REVISION_CONFLICT 时重读：
// 服务端没动过自己改的字段就换新版本自动重提一次（请求体变了，是新的幂等键），动过就显示冲突、保留草稿；
// 没收到结果时可以用同一个请求再试（同任务中心·设置）。后端 422 的字段对到分区显示，改了草稿就清掉；
// 保存后响应里的 warnings[] 留在页面上，直到下次保存。
// 账号列表也在这里读：默认目标、按账号的开关、每个账号的默认目录都要用，改了账号的默认目录用 replaceAccount 换掉那一项。
import { computed, ref, shallowRef, toRaw, watch } from 'vue'
import { ApiError } from '@/api/errors'
import { cooldownFromError, cooldownLeft } from '@/api/media/cooldown'
import { useMediaDirectoriesApi } from '@/api/media/directories'
import { describeMediaError, type FieldError } from '@/api/media/errors'
import {
  forgetPending,
  reviseIntent,
  WriteOutcomeUnknownError,
  type WriteIntent,
} from '@/api/media/request'
import { useMediaSystemApi } from '@/api/media/system'
import { useToast } from '@/composables/useToast'
import type {
  CloudAccountView,
  ConfigView,
  SearchSourceWarning,
  ValidationBudget,
} from '@/types/media'
import { useSubscriptionsApi } from '../api'
import {
  buildPatch,
  changedPaths,
  conflictingPaths,
  copyDraft,
  defaultDraft,
  draftFromConfig,
  fieldLabel,
  sectionOfPath,
  validateSettings,
  withChanges,
  type FieldPath,
  type SettingsDraft,
  type SettingsSection,
} from './settingsDraft'

/** 和任务中心·设置共用：都是 PATCH /config，被限流（429）时一起倒计时 */
const SAVE_KEY = 'settings:config'

/** 页面上有的分区（other 没有自己的一块，后端报到那里的只在顶部的错误里列出） */
export const SETTINGS_SECTIONS: readonly SettingsSection[] = [
  'target',
  'schedule',
  'search',
  'files',
  'quality',
  'space',
  'organize',
  'cleanup',
]

function serverMessage(error: FieldError): string {
  return error.path ? `${fieldLabel(error.path.split('.'))}：${error.message}` : error.message
}

export function useSettingsForm() {
  const system = useMediaSystemApi()
  const dirs = useMediaDirectoriesApi()
  const subs = useSubscriptionsApi()
  const toast = useToast()

  const revision = ref(0)
  const base = ref<SettingsDraft | null>(null)
  const draft = ref<SettingsDraft | null>(null)
  /** 全局 search.validation：验链覆盖空着时按它，输入框的占位写出来 */
  const globalValidation = ref<ValidationBudget | null>(null)
  const accounts = ref<CloudAccountView[]>([])
  const extensions = ref<string[]>([])
  const loadError = ref<unknown>(null)
  const saveError = ref<unknown>(null)
  const fieldErrors = ref<FieldError[]>([])
  const warnings = ref<SearchSourceWarning[]>([])
  const saving = ref(false)
  const conflict = shallowRef<{ paths: FieldPath[]; latest: ConfigView } | null>(null)
  const intent = shallowRef<WriteIntent<ConfigView> | null>(null)

  function adopt(view: ConfigView): void {
    const values = toRaw(view).values
    revision.value = view.revision
    base.value = draftFromConfig(values)
    draft.value = draftFromConfig(values)
    globalValidation.value = values.search?.validation ?? null
  }

  async function load(): Promise<void> {
    loadError.value = null
    try {
      const [view, list, exts] = await Promise.all([
        system.config(),
        dirs.cloudAccounts(),
        subs.videoExtensions(),
      ])
      accounts.value = list
      extensions.value = exts
      adopt(view)
    } catch (err) {
      loadError.value = err
    }
  }

  // 后端 422 的字段只对那一次提交有效：改了草稿就不再显示
  watch(
    draft,
    () => {
      if (fieldErrors.value.length > 0) fieldErrors.value = []
    },
    { deep: true },
  )

  const dirty = computed(() =>
    base.value && draft.value ? changedPaths(base.value, draft.value) : [],
  )
  const dirtySections = computed(
    () => new Set(dirty.value.map((path) => sectionOfPath(path.join('.')))),
  )
  /** 前端查得出的错，有就不能保存 */
  const clientErrors = computed(() => (draft.value ? validateSettings(draft.value) : {}))
  /** 每个分区要显示的错：前端的加上后端 422 对到这个分区的 */
  const sectionErrors = computed(() => {
    const out: Partial<Record<SettingsSection, string>> = {}
    for (const section of SETTINGS_SECTIONS) {
      const server = fieldErrors.value
        .filter((f) => sectionOfPath(f.path) === section)
        .map(serverMessage)
      const parts = [clientErrors.value[section], ...server].filter((t): t is string => !!t)
      if (parts.length > 0) out[section] = parts.join('；')
    }
    return out
  })
  const cooldown = computed(() => cooldownLeft(SAVE_KEY))
  const canSave = computed(
    () =>
      dirty.value.length > 0 &&
      Object.keys(clientErrors.value).length === 0 &&
      !saving.value &&
      cooldown.value === 0,
  )

  /** rebase：409 后自动重提只做一次，免得两边来回改时无限重试 */
  async function save(rebase = true): Promise<void> {
    if (!base.value || !draft.value) return
    const patch = buildPatch(base.value, draft.value)
    const fresh = system.configIntent(revision.value, patch, '保存订阅设置')
    const previous = intent.value
    intent.value = previous?.state === 'unknown' ? reviseIntent(previous, fresh.body) : fresh
    await submit(rebase)
  }

  async function submit(rebase: boolean): Promise<void> {
    const current = intent.value
    if (!current) return
    saving.value = true
    saveError.value = null
    fieldErrors.value = []
    try {
      const view = await system.send(current)
      adopt(view)
      intent.value = null
      conflict.value = null
      warnings.value = view.warnings ?? []
      if (warnings.value.length > 0) {
        toast.warn(`订阅设置已保存，有 ${warnings.value.length} 条提醒，见「搜索」`)
      } else {
        toast.success('订阅设置已保存')
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        intent.value = null
        await onConflict(rebase)
      } else if (!(err instanceof WriteOutcomeUnknownError)) {
        intent.value = null
        saveError.value = err
        fieldErrors.value = describeMediaError(err).fields
        cooldownFromError(SAVE_KEY, err)
      }
    } finally {
      saving.value = false
    }
  }

  async function onConflict(rebase: boolean): Promise<void> {
    if (!base.value || !draft.value) return
    const mine = dirty.value
    let latest: ConfigView
    try {
      latest = await system.config()
    } catch (err) {
      saveError.value = err
      return
    }
    const clashes = conflictingPaths(base.value, draftFromConfig(latest.values), mine)
    if (clashes.length === 0 && rebase) {
      rebaseOnto(latest, mine)
      saving.value = false
      await save(false)
    } else {
      conflict.value = { paths: clashes, latest }
    }
  }

  /** 换到服务端的新版本，只保留自己改过的字段 */
  function rebaseOnto(latest: ConfigView, mine: readonly FieldPath[]): void {
    if (!draft.value) return
    const values = toRaw(latest).values
    const latestDraft = draftFromConfig(values)
    const kept = withChanges(latestDraft, draft.value, mine)
    revision.value = latest.revision
    base.value = latestDraft
    draft.value = kept
    globalValidation.value = values.search?.validation ?? null
  }

  async function overwrite(): Promise<void> {
    const current = conflict.value
    if (!current) return
    rebaseOnto(current.latest, dirty.value)
    conflict.value = null
    await save(false)
  }

  function reloadLatest(): void {
    const current = conflict.value
    if (!current) return
    adopt(current.latest)
    conflict.value = null
  }

  function discard(): void {
    if (base.value) draft.value = copyDraft(base.value)
  }

  /** 后端没有重置接口：把草稿换成后端的默认值，点保存才生效 */
  function restoreDefaults(): void {
    draft.value = defaultDraft()
  }

  function resend(): Promise<void> {
    return submit(true)
  }

  function dismissUnknown(): void {
    if (intent.value) forgetPending(intent.value.key)
    intent.value = null
  }

  function replaceAccount(view: CloudAccountView): void {
    accounts.value = accounts.value.map((a) => (a.binding_id === view.binding_id ? view : a))
  }

  /** 账号被别处改过（409）以后重读；读不到时提示，列表保持原样 */
  async function reloadAccounts(): Promise<void> {
    try {
      accounts.value = await dirs.cloudAccounts()
    } catch (err) {
      toast.error(`网盘账号没读到：${describeMediaError(err).message}`)
    }
  }

  const conflictLabels = computed(() => conflict.value?.paths.map(fieldLabel) ?? [])
  const unknownIntent = computed(() => (intent.value?.state === 'unknown' ? intent.value : null))

  return {
    draft,
    globalValidation,
    accounts,
    extensions,
    loadError,
    saveError,
    warnings,
    saving,
    conflict,
    dirty,
    dirtySections,
    clientErrors,
    sectionErrors,
    cooldown,
    canSave,
    conflictLabels,
    unknownIntent,
    load,
    save,
    resend,
    overwrite,
    reloadLatest,
    discard,
    restoreDefaults,
    dismissUnknown,
    replaceAccount,
    reloadAccounts,
  }
}

export type SettingsForm = ReturnType<typeof useSettingsForm>
