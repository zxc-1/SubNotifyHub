// features/subscriptions/smartDirs/useSmartDirs.ts —— TMDB 智能目录页的读写
// 后端整表保存（PUT /organization/legacy-rules），版本号是全局配置的（和订阅设置共用），所以：
// - 每次增、改、删都马上保存整张表；409 时重新读，规则没变（只是别处改了别的设置）就按新版本再发一次，
//   规则变了就换成最新的列表，请用户再操作一次；
// - 原生整理规则在别处直接改过时旧格式读不出来（422），这时只能导入一份 MediaHelp 文件或清空重来，
//   版本号和条数从 GET /organization/rules 拿；
// - 没收到结果的写入保留同一个请求，可以再试；不再试就重新读取看结果。
// 四本 TMDB 字典在后台读，读不到时条件直接填代码。
import { reactive, ref, shallowRef } from 'vue'
import { ApiError } from '@/api/errors'
import { describeMediaError, type MediaErrorView } from '@/api/media/errors'
import { useMediaOrganizationApi, type OrganizationDictionaryName } from '@/api/media/organization'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import type {
  LegacyRulesView,
  OrganizationImportReport,
  OrganizationImportView,
  OrganizationReference,
} from '@/types/media'
import type { DictionaryState } from './components/SmartDirEditor.vue'
import { entriesOf, legacyDocument, mapOf, type SmartDirEntry } from './smartDirs'

const DICTIONARIES: OrganizationDictionaryName[] = [
  'movie-genres',
  'tv-genres',
  'countries',
  'languages',
]
const CONFLICT = '智能目录刚被别处改过，已经换成最新的列表，请确认后再操作一次。'

export type WriteOutcome = 'saved' | 'unknown' | 'failed'
type SendOutcome = WriteOutcome | 'conflict'

interface Pending {
  intent: WriteIntent<OrganizationImportView>
  next: SmartDirEntry[] | null
  success: string
}

function errorText(err: unknown): string {
  const view = describeMediaError(err)
  return view.message && view.message !== view.title ? `${view.title}：${view.message}` : view.title
}

const isCode = (err: unknown, code: string) => err instanceof ApiError && err.code === code
export function useSmartDirs() {
  const api = useMediaOrganizationApi()
  const toast = useToast()
  const { confirm } = useConfirm()

  const loading = ref(false)
  const loadError = shallowRef<MediaErrorView | null>(null)
  /** 旧格式读不出来：后端的原因、全局配置的版本号、现在的原生规则条数 */
  const diverged = shallowRef<{ message: string; revision: number; count: number } | null>(null)
  const revision = ref<number | null>(null)
  const entries = shallowRef<SmartDirEntry[]>([])
  const reference = shallowRef<OrganizationReference | null>(null)
  const dictionaries = reactive<Partial<Record<OrganizationDictionaryName, DictionaryState>>>({})
  const saving = ref(false)
  const saveError = ref<string | null>(null)
  const pending = shallowRef<Pending | null>(null)
  const warnings = shallowRef<OrganizationImportReport['warnings']>([])

  function adopt(view: LegacyRulesView): void {
    revision.value = view.revision
    entries.value = entriesOf(view.tmdbDirectoryConfig)
    diverged.value = null
  }

  async function divergedState(err: unknown): Promise<void> {
    const page = await api.nativeRules()
    revision.value = null
    diverged.value = {
      message: describeMediaError(err).message,
      revision: page.revision,
      count: page.items.length,
    }
  }

  /** 读规则：旧格式读不出来时转成 diverged，别的错误抛给调用方 */
  async function readRules(): Promise<void> {
    try {
      adopt(await api.legacyRules())
    } catch (err) {
      if (!isCode(err, 'VALIDATION_ERROR')) throw err
      await divergedState(err)
    }
  }

  async function load(): Promise<void> {
    loading.value = true
    loadError.value = null
    try {
      const [, view] = await Promise.all([readRules(), api.reference()])
      reference.value = view
    } catch (err) {
      loadError.value = describeMediaError(err)
    } finally {
      loading.value = false
    }
  }

  /** 写完或冲突后重新读；失败时保留现在的列表，写明原因 */
  async function refresh(): Promise<boolean> {
    try {
      await readRules()
      return true
    } catch (err) {
      saveError.value = `重新读取失败：${errorText(err)}`
      return false
    }
  }

  function loadDictionaries(): void {
    for (const name of DICTIONARIES) {
      if (dictionaries[name]?.state === 'ready') continue
      dictionaries[name] = { state: 'loading', options: [] }
      api.dictionary(name).then(
        (view) => {
          const options = view.items.map((i) => ({ value: String(i.value), label: i.label }))
          dictionaries[name] = { state: 'ready', options }
        },
        () => {
          dictionaries[name] = { state: 'failed', options: [] }
        },
      )
    }
  }
  /** 发一个写请求。next 是写成后的列表；导入时是 null，写成后重新读 */
  async function send(
    intent: WriteIntent<OrganizationImportView>,
    next: SmartDirEntry[] | null,
    success: string,
  ): Promise<SendOutcome> {
    saving.value = true
    saveError.value = null
    try {
      const view = await api.send(intent)
      pending.value = null
      warnings.value = view.report.warnings
      if (next) {
        revision.value = view.revision
        entries.value = next
        diverged.value = null
      } else {
        await refresh()
      }
      toast.success(success)
      return 'saved'
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = { intent, next, success }
        return 'unknown'
      }
      if (isCode(err, 'REVISION_CONFLICT')) return 'conflict'
      saveError.value = errorText(err)
      return 'failed'
    } finally {
      saving.value = false
    }
  }

  const sameRules = (a: readonly SmartDirEntry[], b: readonly SmartDirEntry[]) =>
    JSON.stringify(mapOf(a)) === JSON.stringify(mapOf(b))

  /** 改整张表并保存；版本变了但规则没变时按新版本再发一次 */
  async function commit(
    change: (list: readonly SmartDirEntry[]) => SmartDirEntry[],
    description: string,
    success: string,
  ): Promise<WriteOutcome> {
    if (revision.value === null) return 'failed'
    const base = entries.value
    const next = change(base)
    const first = await send(
      api.saveLegacyRulesIntent(revision.value, mapOf(next), description),
      next,
      success,
    )
    if (first !== 'conflict') return first
    if (!(await refresh())) return 'failed'
    if (revision.value === null || !sameRules(entries.value, base)) {
      saveError.value = CONFLICT
      return 'failed'
    }
    const again = await send(
      api.saveLegacyRulesIntent(revision.value, mapOf(next), description),
      next,
      success,
    )
    if (again === 'conflict') saveError.value = CONFLICT
    return again === 'conflict' ? 'failed' : again
  }

  /** 新增（original 是 null）或替换一条；改名时留在原来的位置 */
  function saveRule(original: SmartDirEntry | null, next: SmartDirEntry): Promise<WriteOutcome> {
    const replace = (list: readonly SmartDirEntry[]) => {
      const index = original ? list.findIndex((e) => e.name === original.name) : -1
      return index < 0 ? [...list, next] : list.map((e, i) => (i === index ? next : e))
    }
    return original
      ? commit(replace, `保存智能目录「${next.name}」`, `「${next.name}」已保存`)
      : commit(replace, `添加智能目录「${next.name}」`, `「${next.name}」已添加`)
  }

  async function removeRule(entry: SmartDirEntry): Promise<WriteOutcome | null> {
    const ok = await confirm({
      title: '删除智能目录',
      message: `删掉「${entry.name}」？以后的文件不再按这条分类，已经放好的文件不动。`,
      okText: '删除',
      danger: true,
    })
    if (!ok) return null
    return commit(
      (list) => list.filter((e) => e.name !== entry.name),
      `删除智能目录「${entry.name}」`,
      `「${entry.name}」已删除`,
    )
  }
  /** 导入 MediaHelp 导出的文件：整张表换掉，确认后才发 */
  async function importText(fileName: string, text: string): Promise<void> {
    let value: unknown
    try {
      value = JSON.parse(text)
    } catch {
      toast.error(`「${fileName}」不是有效的 JSON 文件`)
      return
    }
    const check = legacyDocument(value)
    if ('error' in check) {
      toast.error(check.error)
      return
    }
    const current = diverged.value
      ? { revision: diverged.value.revision, count: diverged.value.count }
      : { revision: revision.value, count: entries.value.length }
    if (current.revision === null) return
    const ok = await confirm({
      title: '导入 TMDB 智能目录',
      message: `用「${fileName}」里的 ${check.count} 条规则替换现在的 ${current.count} 条？`,
      okText: '导入并替换',
      danger: true,
    })
    if (!ok) return
    const intent = api.importIntent(
      current.revision,
      check.document,
      `导入 TMDB 智能目录「${fileName}」`,
    )
    const outcome = await send(intent, null, `已导入 ${check.count} 条智能目录`)
    if (outcome === 'conflict') {
      await refresh()
      toast.error('刚被别处改过，已经换成最新的列表，请再导入一次')
    } else if (outcome === 'failed') {
      toast.error(saveError.value ?? '导入失败')
    }
  }

  /** 原生规则在别处改过时：清空，之后在这里重新添加 */
  async function startOver(): Promise<void> {
    const state = diverged.value
    if (!state) return
    const ok = await confirm({
      title: '清空整理规则',
      message: `会删掉现在的 ${state.count} 条整理规则（在别处直接改过的），之后在这里重新添加智能目录。`,
      okText: '清空',
      danger: true,
    })
    if (!ok) return
    const intent = api.saveLegacyRulesIntent(state.revision, {}, '清空整理规则')
    const outcome = await send(intent, [], '整理规则已清空')
    if (outcome === 'conflict') await refresh()
    if (outcome === 'conflict' || outcome === 'failed') toast.error(saveError.value ?? CONFLICT)
  }

  /** 没收到结果：用同一个请求再试（后端按幂等键返回第一次的结果） */
  async function resend(): Promise<void> {
    const job = pending.value
    if (!job) return
    const outcome = await send(job.intent, job.next, job.success)
    if (outcome === 'conflict') {
      pending.value = null
      await refresh()
      toast.error(CONFLICT)
    } else if (outcome === 'failed') {
      toast.error(saveError.value ?? '保存失败')
    }
  }

  /** 不再试：放下这个请求，重新读取看它到底生效没有 */
  async function dismiss(): Promise<void> {
    const job = pending.value
    if (job) forgetPending(job.intent.key)
    pending.value = null
    await refresh()
  }

  async function exportFile(): Promise<void> {
    try {
      const view = await api.exportDocument('mediahelp')
      const blob = new Blob([JSON.stringify(view.document, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `tmdb-smart-dirs-${new Date().toISOString().slice(0, 10)}.json`
      link.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      toast.error(`导出失败：${errorText(err)}`)
    }
  }

  return {
    loading,
    loadError,
    diverged,
    revision,
    entries,
    reference,
    dictionaries,
    saving,
    saveError,
    pending,
    warnings,
    load,
    loadDictionaries,
    saveRule,
    removeRule,
    importText,
    startOver,
    resend,
    dismiss,
    exportFile,
  }
}

export type SmartDirsStore = ReturnType<typeof useSmartDirs>
