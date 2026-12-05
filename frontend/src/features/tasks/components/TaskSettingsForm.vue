<script setup lang="ts">
// features/tasks/components/TaskSettingsForm.vue —— 任务中心·设置（设计 6.1、4.3）
// 编辑的是 /config 的一份副本：只提交改过的字段。409 REVISION_CONFLICT 时重读配置——
// 服务端没动过这些字段就换新版本自动重提一次（请求体变了，自然是新的幂等键），动过就显示冲突、保留草稿。
// 没收到结果时可以用同一个请求再试。
import { computed, onMounted, ref, shallowRef, toRaw, watch } from 'vue'
import { ApiError } from '@/api/errors'
import { cooldownFromError, cooldownLeft, cooldownText } from '@/api/media/cooldown'
import {
  forgetPending,
  reviseIntent,
  WriteOutcomeUnknownError,
  type WriteIntent,
} from '@/api/media/request'
import { useMediaSystemApi } from '@/api/media/system'
import { useToast } from '@/composables/useToast'
import ErrorDetail from '@/features/media/components/ErrorDetail.vue'
import RevisionConflict from '@/features/media/components/RevisionConflict.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { kindOptions } from '@/features/media/jobPresentation'
import type { ConfigView } from '@/types/media'
import {
  buildPatch,
  changedPaths,
  conflictingPaths,
  draftFrom,
  fieldLabel,
  KIND_TIMEOUT_DEFAULTS,
  PAN115_FIELDS,
  parseDelays,
  timeoutKeyLabel,
  validateDraft,
  withChanges,
  type FieldPath,
  type Pan115Field,
  type SettingsDraft,
} from '../taskSettings'
import { durationText } from '../taskView'

const system = useMediaSystemApi()
const toast = useToast()

const revision = ref(0)
const base = ref<SettingsDraft | null>(null)
const draft = ref<SettingsDraft | null>(null)
const delaysText = ref('')
const loadError = ref<unknown>(null)
const saveError = ref<unknown>(null)
const saving = ref(false)
const conflict = ref<{ paths: FieldPath[]; latest: ConfigView } | null>(null)
const intent = shallowRef<WriteIntent<ConfigView> | null>(null)

// structuredClone 不能克隆 Vue 的响应式代理，克隆前先取原始对象
function adopt(view: ConfigView): void {
  const fresh = draftFrom(view.values)
  revision.value = view.revision
  base.value = fresh
  draft.value = structuredClone(fresh)
  delaysText.value = fresh.retry_delays_seconds.join(', ')
}

async function load(): Promise<void> {
  try {
    adopt(await system.config())
    loadError.value = null
  } catch (err) {
    loadError.value = err
  }
}
onMounted(load)

const delays = computed(() => parseDelays(delaysText.value))
watch(delays, (parsed) => {
  if (parsed && draft.value) draft.value.retry_delays_seconds = parsed
})

const dirty = computed(() =>
  base.value && draft.value ? changedPaths(base.value, draft.value) : [],
)
const errors = computed(() => (draft.value ? validateDraft(draft.value) : {}))
const errorFor = (path: FieldPath) => errors.value[JSON.stringify(path)]
/** 被限流（429）时按 Retry-After 倒计时，到点才能再点 */
const SAVE_KEY = 'settings:config'
const cooldown = computed(() => cooldownLeft(SAVE_KEY))
const canSave = computed(
  () =>
    dirty.value.length > 0 &&
    Object.keys(errors.value).length === 0 &&
    delays.value !== null &&
    !saving.value &&
    cooldown.value === 0,
)

/** rebase：409 后自动重提只做一次，免得两边来回改时无限重试 */
async function save(rebase = true): Promise<void> {
  if (!base.value || !draft.value) return
  const patch = buildPatch(toRaw(base.value), toRaw(draft.value))
  const fresh = system.configIntent(revision.value, patch, '保存任务设置')
  const previous = intent.value
  intent.value = previous?.state === 'unknown' ? reviseIntent(previous, fresh.body) : fresh
  await submit(rebase)
}

async function submit(rebase: boolean): Promise<void> {
  const current = intent.value
  if (!current) return
  saving.value = true
  saveError.value = null
  try {
    adopt(await system.send(current))
    intent.value = null
    conflict.value = null
    toast.success('任务设置已保存')
  } catch (err) {
    if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
      intent.value = null
      await onConflict(rebase)
    } else if (!(err instanceof WriteOutcomeUnknownError)) {
      intent.value = null
      saveError.value = err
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
  const latestDraft = draftFrom(latest.values)
  const clashes = conflictingPaths(base.value, latestDraft, mine)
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
  const latestDraft = draftFrom(latest.values)
  const kept = withChanges(latestDraft, toRaw(draft.value), mine)
  revision.value = latest.revision
  base.value = latestDraft
  draft.value = kept
  delaysText.value = kept.retry_delays_seconds.join(', ')
}

async function overwrite(): Promise<void> {
  const current = conflict.value
  if (!current) return
  rebaseOnto(current.latest, dirty.value)
  conflict.value = null
  await save(false)
}

function reload(): void {
  const current = conflict.value
  if (!current) return
  adopt(current.latest)
  conflict.value = null
}

function discard(): void {
  if (!base.value) return
  draft.value = structuredClone(toRaw(base.value))
  delaysText.value = base.value.retry_delays_seconds.join(', ')
}

function dismissUnknown(): void {
  if (intent.value) forgetPending(intent.value.key)
  intent.value = null
}

const conflictLabels = computed(() => conflict.value?.paths.map(fieldLabel) ?? [])
const unknownIntent = computed(() => (intent.value?.state === 'unknown' ? intent.value : null))

// —— 按类型超时：键删不掉（深合并），只能改值或写回后端自带的默认值 ——
const kindRows = computed(() =>
  Object.entries(draft.value?.timeout_seconds_by_kind ?? {}).map(([kind, seconds]) => ({
    kind,
    seconds,
    path: ['jobs', 'timeout_seconds_by_kind', kind] as const,
    fallback: KIND_TIMEOUT_DEFAULTS[kind],
  })),
)
const addableKinds = computed(() =>
  kindOptions().filter((k) => !(k.value in (draft.value?.timeout_seconds_by_kind ?? {}))),
)
const newKind = ref('')
const newKindSeconds = ref<number | ''>('')

function addKind(): void {
  if (!draft.value || !newKind.value || typeof newKindSeconds.value !== 'number') return
  draft.value.timeout_seconds_by_kind[newKind.value] = newKindSeconds.value
  newKind.value = ''
  newKindSeconds.value = ''
}

function hint(seconds: unknown): string {
  return typeof seconds === 'number' && seconds > 0 ? `约 ${durationText(seconds * 1000)}` : ''
}

const PAN115_UNITS: Record<Pan115Field, { step: number; unit: string }> = Object.fromEntries(
  PAN115_FIELDS.map((f) => [
    f,
    f.endsWith('_multiplier') ? { step: 0.1, unit: '倍' } : { step: 0.5, unit: '秒' },
  ]),
) as Record<Pan115Field, { step: number; unit: string }>
</script>

<template>
  <div class="ts">
    <ErrorDetail v-if="loadError" :error="loadError" />
    <p v-else-if="!draft" class="ts-loading">正在读取任务设置…</p>
    <form v-else class="ts-form" novalidate @submit.prevent="save()">
      <UnknownOutcome
        v-if="unknownIntent"
        :description="unknownIntent.description"
        can-resend
        :busy="saving"
        @resend="submit(true)"
        @dismiss="dismissUnknown"
      />
      <RevisionConflict
        v-if="conflict"
        :fields="conflictLabels"
        :busy="saving"
        @reload="reload"
        @overwrite="overwrite"
      />
      <ErrorDetail v-if="saveError" :error="saveError" />

      <section class="ts-section m-card">
        <h3 class="ts-title">执行</h3>
        <label class="ts-row">
          <span class="ts-label">同时执行的任务数</span>
          <input
            v-model.number="draft.worker_concurrency"
            class="m-input ts-input"
            type="number"
            min="1"
            max="8"
            step="1"
            data-field="worker_concurrency"
            :aria-invalid="Boolean(errorFor(['worker_concurrency']))"
          />
          <span v-if="errorFor(['worker_concurrency'])" class="ts-error">
            {{ errorFor(['worker_concurrency']) }}
          </span>
        </label>
        <label class="ts-row">
          <span class="ts-label">最多重试次数</span>
          <input
            v-model.number="draft.retry_max_attempts"
            class="m-input ts-input"
            type="number"
            min="1"
            step="1"
            data-field="retry_max_attempts"
            :aria-invalid="Boolean(errorFor(['retry_max_attempts']))"
          />
          <span v-if="errorFor(['retry_max_attempts'])" class="ts-error">
            {{ errorFor(['retry_max_attempts']) }}
          </span>
        </label>
        <label class="ts-row">
          <span class="ts-label">重试间隔（秒，逗号分隔）</span>
          <input
            v-model="delaysText"
            class="m-input ts-input ts-input-wide"
            type="text"
            inputmode="numeric"
            data-field="retry_delays_seconds"
            :aria-invalid="delays === null"
          />
          <span v-if="delays === null" class="ts-error">每一项都要是不小于 0 的整数</span>
          <span v-else class="ts-hint">第 N 次重试等第 N 个间隔，次数多于间隔时用最后一个</span>
        </label>
      </section>

      <section class="ts-section m-card">
        <h3 class="ts-title">超时</h3>
        <label class="ts-row">
          <span class="ts-label">默认超时（秒）</span>
          <input
            v-model.number="draft.default_timeout_seconds"
            class="m-input ts-input"
            type="number"
            min="1"
            step="1"
            data-field="default_timeout_seconds"
            :aria-invalid="Boolean(errorFor(['jobs', 'default_timeout_seconds']))"
          />
          <span class="ts-hint">{{ hint(draft.default_timeout_seconds) }}</span>
          <span v-if="errorFor(['jobs', 'default_timeout_seconds'])" class="ts-error">
            {{ errorFor(['jobs', 'default_timeout_seconds']) }}
          </span>
        </label>
        <div v-for="row in kindRows" :key="row.kind" class="ts-row" :data-kind="row.kind">
          <label class="ts-label" :for="`ts-kind-${row.kind}`">{{
            timeoutKeyLabel(row.kind)
          }}</label>
          <input
            :id="`ts-kind-${row.kind}`"
            v-model.number="draft.timeout_seconds_by_kind[row.kind]"
            class="m-input ts-input"
            type="number"
            min="1"
            step="1"
            :aria-invalid="Boolean(errorFor(row.path))"
          />
          <span class="ts-hint">{{ hint(row.seconds) }}</span>
          <button
            v-if="row.fallback !== undefined && row.fallback !== row.seconds"
            type="button"
            class="m-btn m-btn-sm m-btn-ghost"
            @click="draft.timeout_seconds_by_kind[row.kind] = row.fallback"
          >
            恢复默认（{{ durationText(row.fallback * 1000) }}）
          </button>
          <span v-if="errorFor(row.path)" class="ts-error">{{ errorFor(row.path) }}</span>
        </div>
        <div class="ts-row ts-add">
          <select
            v-model="newKind"
            class="m-select ts-input-wide"
            aria-label="给哪类任务单独设超时"
          >
            <option value="">给某类任务单独设超时…</option>
            <option v-for="k in addableKinds" :key="k.value" :value="k.value">{{ k.label }}</option>
          </select>
          <input
            v-model.number="newKindSeconds"
            class="m-input ts-input"
            type="number"
            min="1"
            step="1"
            placeholder="秒"
            aria-label="超时秒数"
          />
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-glass"
            :disabled="!newKind || typeof newKindSeconds !== 'number' || newKindSeconds < 1"
            @click="addKind"
          >
            添加
          </button>
          <span class="ts-hint">加上以后只能改值，不能删除（后端按深合并保存）</span>
        </div>
      </section>

      <section class="ts-section m-card">
        <h3 class="ts-title">115 网盘请求节奏</h3>
        <p class="ts-note">
          间隔是每类请求之间至少等多久；倍数乘在所有间隔上。触发风控时调大，平时保持 0 即可。
        </p>
        <label v-for="f in PAN115_FIELDS" :key="f" class="ts-row">
          <span class="ts-label">{{ fieldLabel(['pan115', f]) }}</span>
          <input
            v-model.number="draft.pan115[f]"
            class="m-input ts-input"
            type="number"
            min="0"
            :step="PAN115_UNITS[f].step"
            :data-field="`pan115.${f}`"
            :aria-invalid="Boolean(errorFor(['pan115', f]))"
          />
          <span class="ts-hint">{{ PAN115_UNITS[f].unit }}</span>
          <span v-if="errorFor(['pan115', f])" class="ts-error">{{ errorFor(['pan115', f]) }}</span>
        </label>
      </section>

      <footer class="ts-footer">
        <span class="ts-dirty">{{
          dirty.length > 0 ? `改了 ${dirty.length} 项` : '没有改动'
        }}</span>
        <button
          type="button"
          class="m-btn m-btn-ghost"
          :disabled="dirty.length === 0 || saving"
          @click="discard"
        >
          放弃修改
        </button>
        <button
          type="submit"
          class="m-btn m-btn-primary"
          data-test="settings-save"
          :disabled="!canSave"
        >
          {{ saving ? '保存中…' : cooldownText('保存', cooldown) }}
        </button>
      </footer>
    </form>
  </div>
</template>

<style scoped>
.ts-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.ts-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px 18px;
}
.ts-title {
  margin: 0 0 4px;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.ts-note {
  margin: 0 0 4px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ts-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
}
.ts-label {
  flex: 0 0 200px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ts-input.ts-input {
  width: 120px;
}
.ts-input-wide.ts-input-wide {
  width: 240px;
}
.ts-hint {
  font-size: 12px;
  color: var(--m-text-3);
}
.ts-error {
  flex-basis: 100%;
  padding-left: 212px;
  font-size: 12px;
  color: var(--state-error);
}
/* 吸底保存条会浮在表单上面：和热榜默认设置的未保存浮条一样用玻璃底，免得文字和后面的行叠在一起 */
.ts-footer {
  position: sticky;
  bottom: 12px;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding: 10px 12px 10px 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--m-line-2);
  background: var(--m-glass-bar);
  backdrop-filter: blur(18px) saturate(1.4);
  -webkit-backdrop-filter: blur(18px) saturate(1.4);
  box-shadow: var(--m-card-shadow-hover);
}
.ts-dirty {
  margin-right: auto;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ts-loading {
  color: var(--m-text-3);
}
@media (max-width: 768px) {
  .ts-label {
    flex-basis: 100%;
  }
  .ts-error {
    padding-left: 0;
  }
}
</style>
