// features/config/components/native/useConfigSection.ts —— 原生卡片改 /api/media/config 的某一块
// 草稿从页面共用的配置（nativeConfig.ts）来，保存只交这一块改过的（PATCH /config 是深合并），
// 版本号用页面里最新的。别的卡片存了、或者 409 以后重读：这一块没改的格子换成新的，改了的留着，
// 两边都改了的写出来（三方合并，同 STRM 设置）。后端 422 按配置路径对到格子；没收到结果时
// 记下这次请求，可以用同一个请求再试。
import { computed, onMounted, ref, shallowRef, watch, type Ref } from 'vue'
import { ApiError } from '@/api/errors'
import { describeMediaError, errorLine } from '@/api/media/errors'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useMediaSystemApi } from '@/api/media/system'
import { useToast } from '@/composables/useToast'
import { rebase } from '@/features/media/rebase'
import type { ConfigView, MediaConfig } from '@/types/media'
import { useNativeConfig } from './nativeConfig'

export type SectionErrors<D> = Partial<Record<keyof D, string>>

export interface SectionOptions<D extends object> {
  /** 从配置取这一块的草稿（返回新对象） */
  read(values: MediaConfig): D
  /** 要交的深合并补丁；没改是 null */
  patch(base: D, draft: D): Record<string, unknown> | null
  validate?(draft: D): SectionErrors<D>
  /** 两边都改了时怎么称呼这一项 */
  labels: Partial<Record<keyof D, string>>
  /** 后端 422 的配置路径（search.re0.bot_username 这样）对到草稿的哪一项 */
  fields?: Record<string, keyof D>
  description: string
  saved: string
}

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)
const isCode = (err: unknown, code: string) => err instanceof ApiError && err.code === code

export function useConfigSection<D extends object>(opts: SectionOptions<D>) {
  const store = useNativeConfig()
  const system = useMediaSystemApi()
  const toast = useToast()

  const draft = ref(null) as Ref<D | null>
  const baseline = shallowRef<D | null>(null)
  const saving = ref(false)
  const submitted = ref(false)
  const message = ref<string | null>(null)
  const server = ref<SectionErrors<D>>({})
  const pending = shallowRef<WriteIntent<ConfigView> | null>(null)
  /**
   * 合并时两边都改了的项。重读以后由监听配置的回调先合并还是 failed() 先合并说不准，
   * 所以两处找到的都记在这里，failed() 重读前清空、合并后取用。
   */
  let clashes: string[] = []

  /** 跟上配置的新取值 */
  function sync(): void {
    const values = store.values
    if (!values) return
    const next = opts.read(values)
    if (!draft.value || !baseline.value) {
      draft.value = clone(next)
      baseline.value = next
      return
    }
    if (same(baseline.value, next)) return
    const merged = rebase<D>(baseline.value, next, draft.value)
    draft.value = merged.draft
    baseline.value = next
    clashes.push(...merged.clashes.map((key) => opts.labels[key] ?? String(key)))
  }

  watch(() => store.view, sync, { immediate: true })
  watch(draft, () => (server.value = {}), { deep: true })
  onMounted(() => void store.load())

  const local = computed<SectionErrors<D>>(() =>
    draft.value && opts.validate ? opts.validate(draft.value) : {},
  )
  const errors = computed<SectionErrors<D>>(() => ({
    ...(submitted.value ? local.value : {}),
    ...server.value,
  }))
  const patch = computed(() =>
    draft.value && baseline.value ? opts.patch(baseline.value, draft.value) : null,
  )
  const changed = computed(() => patch.value !== null)

  async function failed(err: unknown): Promise<void> {
    if (isCode(err, 'REVISION_CONFLICT')) {
      clashes = []
      await store.load()
      if (store.error) {
        message.value = `设置刚被别处改过，重新读取也失败了：${errorLine(store.error)}`
        return
      }
      sync()
      const both = [...new Set(clashes)]
      clashes = []
      message.value =
        '设置刚被别处改过，已经重新读取。你的改动还在，再点一次保存会按最新版本提交' +
        (both.length > 0 ? `；这几项两边都改了，会用你的：${both.join('、')}` : '')
      return
    }
    const view = describeMediaError(err)
    const mapped: SectionErrors<D> = {}
    const general: string[] = []
    for (const field of view.fields) {
      const key = opts.fields?.[field.path]
      if (key && !mapped[key]) mapped[key] = field.message
      else general.push(field.message)
    }
    server.value = mapped
    message.value =
      view.fields.length > 0 && general.length === 0
        ? '有几项填得不对，看标红的地方'
        : errorLine(err)
  }

  /** 写成了返回 true（调用方据此刷新相关的状态） */
  async function send(intent: WriteIntent<ConfigView>): Promise<boolean> {
    saving.value = true
    message.value = null
    try {
      const view = await system.send(intent)
      pending.value = null
      store.adopt(view)
      const next = opts.read(view.values)
      baseline.value = next
      draft.value = clone(next)
      submitted.value = false
      server.value = {}
      toast.success(opts.saved)
      return true
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = intent
        return false
      }
      pending.value = null
      await failed(err)
      return false
    } finally {
      saving.value = false
    }
  }

  async function save(): Promise<boolean> {
    submitted.value = true
    const body = patch.value
    if (saving.value || !body || Object.keys(local.value).length > 0) return false
    return send(system.configIntent(store.revision, body, opts.description))
  }

  async function resend(): Promise<boolean> {
    return pending.value ? send(pending.value) : false
  }

  async function dismiss(): Promise<void> {
    if (pending.value) forgetPending(pending.value.key)
    pending.value = null
    await store.load()
    sync()
  }

  function discard(): void {
    if (baseline.value) draft.value = clone(baseline.value)
    submitted.value = false
    server.value = {}
    message.value = null
  }

  return {
    draft,
    baseline,
    saving,
    message,
    errors,
    changed,
    pending,
    save,
    resend,
    dismiss,
    discard,
  }
}
