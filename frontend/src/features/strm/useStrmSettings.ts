// features/strm/useStrmSettings.ts —— STRM 设置页的读写（设计 6.3「设置」）
// 三块各自保存：STRM 默认值（PATCH /config 的 strm）、分享播放和并发（PATCH /config 的 playback）、
// STRM 链接的参数名（PUT /config-tools/strm-url-params）。三块共用全局配置的版本号，哪块存了都换成新版本。
// 409 版本冲突：重读配置，三块草稿都做三方合并（自己没改的换成新的，改了的留着），两边都改了的写出来，
// 再点保存只交自己改过的字段。后端 422 的字段对到格子；没收到结果时页面顶部可以用同一个请求再试。
import { computed, reactive, ref, shallowRef } from 'vue'
import { ApiError } from '@/api/errors'
import { describeMediaError, type MediaErrorView } from '@/api/media/errors'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useMediaSystemApi } from '@/api/media/system'
import { useToast } from '@/composables/useToast'
import type { ConfigView, StrmUrlParameterView } from '@/types/media'
import { useStrmApi } from './api'
import {
  URL_PARAMS,
  paramsBody,
  paramsChanged,
  paramsDraftOf,
  playbackDraftOf,
  playbackPatch,
  rebase,
  settingsField,
  strmDraftOf,
  strmPatch,
  validateParams,
  validatePlayback,
  validateStrm,
  type FormErrors,
  type ParamsDraft,
  type PlaybackConfig,
  type PlaybackDraft,
  type StrmConfig,
  type StrmDraft,
} from './strmSettings'
import { errorText } from './useStrmTasks'

export type SettingsSection = 'strm' | 'playback' | 'params'

interface SectionState {
  saving: boolean
  /** 点过保存才显示本地校验的错 */
  submitted: boolean
  message: string | null
  server: FormErrors
}

interface Pending {
  section: SettingsSection
  intent: WriteIntent<unknown>
}

const LABELS: Record<string, string> = {
  base_url: '默认播放地址',
  play_mode: '播放方式',
  simple_naming: '简洁文件名',
  min_file_size_bytes: '最小文件',
  max_streams: '同时播放上限',
  bandwidth_mib: '总带宽上限',
  concurrent_copy_enabled: '同时播放时复制',
  share_target_path: '分享播放的网盘目录',
  share_output_root: '分享 STRM 的输出目录',
  cleanup_enabled: '定时清理',
  cleanup_cron: '清理时间',
  copy_retention_days: '保留天数',
  ...Object.fromEntries(URL_PARAMS.map((p) => [p.key, `参数名「${p.label}」`])),
}
const SAVED: Record<SettingsSection, string> = {
  strm: '已保存 STRM 默认值：新建的映射用新的，已有的保留自己的',
  playback: '已保存分享播放和并发的设置',
  params: '已保存参数名：新生成或修复的 STRM 用新名字，已经生成的照旧能播',
}
const DESCRIPTIONS: Record<SettingsSection, string> = {
  strm: '保存 STRM 默认值',
  playback: '保存分享播放和并发设置',
  params: '保存 STRM 的 URL 参数',
}

const emptyStrm = (): StrmConfig => ({
  base_url: '',
  play_mode: 'auto',
  simple_naming: true,
  min_file_size_bytes: 0,
})

export function useStrmSettings() {
  const system = useMediaSystemApi()
  const api = useStrmApi()
  const toast = useToast()

  const loading = ref(false)
  const loadError = shallowRef<MediaErrorView | null>(null)
  const revision = ref(0)
  const strmBase = shallowRef<StrmConfig>(emptyStrm())
  const playbackBase = shallowRef<PlaybackConfig | null>(null)
  const paramsBase = shallowRef<StrmUrlParameterView | null>(null)
  const strm = ref<StrmDraft>(strmDraftOf(emptyStrm()))
  const playback = ref<PlaybackDraft | null>(null)
  const params = ref<ParamsDraft | null>(null)
  const timezone = ref('Asia/Shanghai')
  const state = reactive<Record<SettingsSection, SectionState>>({
    strm: { saving: false, submitted: false, message: null, server: {} },
    playback: { saving: false, submitted: false, message: null, server: {} },
    params: { saving: false, submitted: false, message: null, server: {} },
  })
  const pending = shallowRef<Pending | null>(null)

  const errors = computed<Record<SettingsSection, FormErrors>>(() => ({
    strm: validateStrm(strm.value),
    playback: playback.value ? validatePlayback(playback.value) : {},
    params:
      params.value && paramsBase.value
        ? validateParams(params.value, paramsBase.value.defaults)
        : {},
  }))
  const changed = computed<Record<SettingsSection, boolean>>(() => ({
    strm: Object.keys(strmPatch(strmBase.value, strm.value)).length > 0,
    playback:
      !!playback.value &&
      !!playbackBase.value &&
      Object.keys(playbackPatch(playbackBase.value, playback.value)).length > 0,
    params: !!params.value && !!paramsBase.value && paramsChanged(paramsBase.value, params.value),
  }))

  function adopt(config: ConfigView): void {
    revision.value = Math.max(revision.value, config.revision)
    strmBase.value = config.values.strm ?? emptyStrm()
    playbackBase.value = config.values.playback ?? null
    timezone.value = config.values.timezone ?? timezone.value
  }

  async function load(): Promise<void> {
    loading.value = true
    loadError.value = null
    try {
      const [config, urlParams] = await Promise.all([system.config(), api.urlParams()])
      revision.value = 0
      adopt(config)
      paramsBase.value = urlParams
      revision.value = Math.max(revision.value, urlParams.revision)
      strm.value = strmDraftOf(strmBase.value)
      playback.value = playbackBase.value ? playbackDraftOf(playbackBase.value) : null
      params.value = paramsDraftOf(urlParams)
    } catch (err) {
      loadError.value = describeMediaError(err)
    } finally {
      loading.value = false
    }
  }

  /** 冲突以后重读，三块草稿做三方合并；返回两边都改了的项 */
  async function reloadAndRebase(): Promise<string[]> {
    const [config, urlParams] = await Promise.all([system.config(), api.urlParams()])
    const oldStrm = strmBase.value
    const oldPlayback = playbackBase.value
    const oldParams = paramsBase.value
    revision.value = 0
    adopt(config)
    paramsBase.value = urlParams
    revision.value = Math.max(revision.value, urlParams.revision)
    const clashes: string[] = []
    const merged = rebase(strmDraftOf(oldStrm), strmDraftOf(strmBase.value), strm.value)
    strm.value = merged.draft
    clashes.push(...merged.clashes)
    if (oldPlayback && playbackBase.value && playback.value) {
      const m = rebase(
        playbackDraftOf(oldPlayback),
        playbackDraftOf(playbackBase.value),
        playback.value,
      )
      playback.value = m.draft
      clashes.push(...m.clashes)
    }
    if (oldParams && params.value) {
      const m = rebase(paramsDraftOf(oldParams), paramsDraftOf(urlParams), params.value)
      params.value = m.draft
      clashes.push(...m.clashes)
    }
    return clashes.map((key) => LABELS[key] ?? key)
  }

  function intentFor(section: SettingsSection): WriteIntent<unknown> | null {
    if (section === 'params') {
      if (!params.value || !paramsBase.value) return null
      return api.urlParamsIntent(
        revision.value,
        paramsBody(params.value, paramsBase.value.defaults),
      )
    }
    const patch =
      section === 'strm'
        ? { strm: strmPatch(strmBase.value, strm.value) }
        : playbackBase.value && playback.value
          ? { playback: playbackPatch(playbackBase.value, playback.value) }
          : null
    return patch ? system.configIntent(revision.value, patch, DESCRIPTIONS[section]) : null
  }

  /** 写成以后：换成新的底和新版本号，这一块的草稿按保存结果重取 */
  function done(section: SettingsSection, result: unknown): void {
    if (section === 'params') {
      const view = result as StrmUrlParameterView
      paramsBase.value = view
      revision.value = Math.max(revision.value, view.revision)
      params.value = paramsDraftOf(view)
    } else {
      adopt(result as ConfigView)
      if (section === 'strm') strm.value = strmDraftOf(strmBase.value)
      else if (playbackBase.value) playback.value = playbackDraftOf(playbackBase.value)
    }
    Object.assign(state[section], { submitted: false, message: null, server: {} })
    toast.success(SAVED[section])
  }

  async function failed(section: SettingsSection, err: unknown): Promise<void> {
    const box = state[section]
    if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
      try {
        const clashes = await reloadAndRebase()
        box.message =
          '设置刚被别处改过，已经重新读取。你的改动还在，再点一次保存会按最新版本提交' +
          (clashes.length > 0 ? `；这几项两边都改了，会用你的：${clashes.join('、')}` : '')
      } catch (reloadErr) {
        box.message = `设置刚被别处改过，重新读取也失败了：${errorText(reloadErr)}`
      }
      box.server = {}
      return
    }
    const view = describeMediaError(err)
    const server: FormErrors = {}
    const general: string[] = []
    for (const field of view.fields) {
      const key = section === 'params' ? null : settingsField(field.path)
      if (key && !server[key]) server[key] = field.message
      else general.push(field.message)
    }
    box.server = server
    box.message =
      view.fields.length > 0 && general.length === 0
        ? '有几项填得不对，看标红的地方'
        : errorText(err)
  }

  async function send(section: SettingsSection, intent: WriteIntent<unknown>): Promise<void> {
    const box = state[section]
    box.saving = true
    try {
      const result = await (section === 'params' ? api.send(intent) : system.send(intent))
      pending.value = null
      done(section, result)
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = { section, intent }
        return
      }
      pending.value = null
      await failed(section, err)
    } finally {
      box.saving = false
    }
  }

  async function save(section: SettingsSection): Promise<void> {
    const box = state[section]
    box.submitted = true
    if (Object.keys(errors.value[section]).length > 0 || !changed.value[section]) return
    const intent = intentFor(section)
    if (intent) await send(section, intent)
  }

  async function resend(): Promise<void> {
    const job = pending.value
    if (job) await send(job.section, job.intent)
  }

  async function dismiss(): Promise<void> {
    const job = pending.value
    if (job) forgetPending(job.intent.key)
    pending.value = null
    try {
      await reloadAndRebase()
    } catch (err) {
      toast.error(`重新读取失败：${errorText(err)}`)
    }
  }

  /** 参数名恢复默认：草稿全空，保存后交空对象 */
  function resetParams(): void {
    if (!params.value) return
    for (const { key } of URL_PARAMS) params.value[key] = ''
  }

  return {
    loading,
    loadError,
    revision,
    strmBase,
    playbackBase,
    paramsBase,
    strm,
    playback,
    params,
    timezone,
    state,
    errors,
    changed,
    pending,
    load,
    save,
    resend,
    dismiss,
    resetParams,
  }
}
