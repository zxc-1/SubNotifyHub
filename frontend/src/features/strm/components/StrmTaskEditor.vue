<script setup lang="ts">
// features/strm/components/StrmTaskEditor.vue —— 新建 / 编辑 STRM 任务（抽屉，设计 6.3）
// 草稿只在这里改（taskDraft.ts）；保存交给页面：新建交完整定义，修改只交改过的字段。
// 打开时按传进来的任务取草稿，记下这时的任务当作比较的底；打开期间页面重新读取（比如版本冲突后）不冲掉草稿，
// 再保存时只交自己改过的字段，用最新的版本号。
// 账号建好后不能换；映射的云盘目录用目录选择器，输出目录是服务器上的绝对路径（要在 MEDIA_STRM_ALLOWED_ROOTS 里）。
import { computed, nextTick, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import { bindingLabel, providerLabel } from '@/api/media/directories'
import CloudDirPicker from '@/features/media/components/CloudDirPicker.vue'
import CronField from '@/features/media/components/CronField.vue'
import OptionalNumber from '@/features/media/components/OptionalNumber.vue'
import type { CloudAccountView, StrmTaskView } from '@/types/media'
import {
  MAX_MAPPINGS,
  addMapping,
  changesOf,
  definitionOf,
  draftOf,
  durationText,
  mappingKey,
  newDraft,
  startDir,
  validateDraft,
  type DraftErrors,
  type StrmDefaults,
  type TaskDraft,
  type TaskSave,
} from '../taskDraft'

const props = withDefaults(
  defineProps<{
    open: boolean
    /** null 是新建 */
    task: StrmTaskView | null
    accounts: CloudAccountView[]
    /** 全局设置；null 是没读到 */
    defaults: StrmDefaults | null
    busy?: boolean
    error?: string | null
    /** 后端 422 对到表单的字段 */
    serverErrors?: DraftErrors
  }>(),
  { busy: false, error: null, serverErrors: () => ({}) },
)
const emit = defineEmits<{ close: []; save: [save: TaskSave] }>()

const draft = ref<TaskDraft>(props.task ? draftOf(props.task) : newDraft(props.accounts))
/** 打开时的任务：比较改了什么、哪些映射是原来就有的 */
const base = ref<StrmTaskView | null>(props.task)
const submitted = ref(false)
const form = ref<HTMLElement | null>(null)
const draftKey = () => JSON.stringify(draft.value)
/** 后端报错时的草稿：草稿改了就不再显示那一批错 */
const serverDraft = ref(draftKey())
const serverStale = computed(() => draftKey() !== serverDraft.value)

watch(
  () => props.open,
  (open) => {
    if (!open) return
    base.value = props.task
    draft.value = props.task ? draftOf(props.task) : newDraft(props.accounts)
    serverDraft.value = draftKey()
    submitted.value = false
  },
)
watch(
  () => props.serverErrors,
  () => {
    serverDraft.value = draftKey()
  },
)

const isNew = computed(() => base.value === null)
const title = computed(() => (base.value ? `编辑「${base.value.name}」` : '新建 STRM 任务'))
const account = computed(() => props.accounts.find((a) => a.binding_id === draft.value.binding_id))
const usable = computed(() => props.accounts.filter((a) => a.state === 'verified'))
const errors = computed(() =>
  validateDraft(draft.value, {
    accounts: props.accounts,
    defaultBaseUrl: props.defaults?.base_url ?? null,
    isNew: isNew.value,
  }),
)
const shown = (key: string): string | undefined =>
  (submitted.value ? errors.value[key] : undefined) ??
  (serverStale.value ? undefined : props.serverErrors[key])
const changes = computed(() => (base.value ? changesOf(base.value, draft.value) : null))
const unchanged = computed(() => changes.value !== null && Object.keys(changes.value).length === 0)

// ---- 映射 ----
const baseMappings = computed(() => base.value?.path_mappings ?? [])
const seenIds = computed(() => baseMappings.value.map((m) => m.mapping_id))
const before = (id: string) => baseMappings.value.find((m) => m.mapping_id === id)
const moved = (m: TaskDraft['mappings'][number]) => {
  const old = before(m.mapping_id)
  return (
    !!old && (old.cloud_root_id !== m.cloud_root_id || old.output_root !== m.output_root.trim())
  )
}
const removedCount = computed(
  () => seenIds.value.filter((id) => !draft.value.mappings.some((m) => m.mapping_id === id)).length,
)

function onAccount(event: Event): void {
  const id = (event.target as HTMLSelectElement).value
  if (id === draft.value.binding_id) return
  draft.value.binding_id = id
  // 目录是账号里的，换账号后回到新账号的默认目录
  const next = props.accounts.find((a) => a.binding_id === id)
  for (const m of draft.value.mappings) m.cloud_root_id = startDir(next)
}

function accountOption(a: CloudAccountView): string {
  return `${providerLabel(a.provider_id)} · ${a.name}${a.state === 'verified' ? '' : '（未核验）'}`
}

// ---- 播放地址、超时、定时 ----
const urlNote = computed(() => {
  const fallback = props.defaults?.base_url
  // 没有默认地址时「要填」由保存时的报错说，这里只说去哪里填默认值，免得两行写同一句话
  if (fallback === '') {
    return '播放器要能访问到的地址前缀。想以后空着这里，先在「STRM 设置」里填默认播放地址。'
  }
  const which = fallback ? `（${fallback}）` : ''
  return isNew.value
    ? `空着用 STRM 设置里的默认地址${which}。`
    : `空着时新加的映射用 STRM 设置里的默认地址${which}，已有的映射保留原来的地址。`
})
const urlChanged = computed(() => !!changes.value && 'base_url' in changes.value)
const timeoutNote = computed(() =>
  props.defaults
    ? `整个任务（所有映射）最多跑多久。空着按全局：${durationText(props.defaults.timeout_seconds)}。`
    : '整个任务（所有映射）最多跑多久。空着按全局设置。',
)
/** 定时没改时才写后端算的下次运行时间 */
const nextRunAt = computed(() => {
  const task = base.value
  if (!task?.next_run_at_ms || changes.value?.schedule || changes.value?.enabled !== undefined) {
    return null
  }
  return new Date(task.next_run_at_ms).toISOString()
})

async function save(): Promise<void> {
  submitted.value = true
  if (Object.keys(errors.value).length > 0) {
    await nextTick()
    form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
    return
  }
  if (base.value && changes.value) emit('save', { kind: 'update', changes: changes.value })
  else emit('save', { kind: 'create', definition: definitionOf(draft.value) })
}
</script>

<template>
  <Drawer :open="open" :title="title" width="680px" @close="emit('close')">
    <div ref="form" class="ste" data-test="strm-task-editor">
      <section class="ste-section">
        <label class="ste-field">
          <span class="ste-label">名称</span>
          <input
            v-model="draft.name"
            class="m-input"
            data-field="name"
            maxlength="256"
            placeholder="例如 115 电影"
            :aria-invalid="!!shown('name')"
            :disabled="busy"
          />
          <span v-if="shown('name')" class="ste-error">{{ shown('name') }}</span>
        </label>
        <label v-if="isNew" class="ste-field">
          <span class="ste-label">网盘账号</span>
          <select
            class="m-input"
            data-field="binding_id"
            :value="draft.binding_id"
            :aria-invalid="!!shown('binding_id')"
            :disabled="busy"
            @change="onAccount"
          >
            <option v-if="!account" value="" disabled>选择账号</option>
            <option
              v-for="a in accounts"
              :key="a.binding_id"
              :value="a.binding_id"
              :disabled="a.state !== 'verified'"
            >
              {{ accountOption(a) }}
            </option>
          </select>
          <span v-if="shown('binding_id')" class="ste-error">{{ shown('binding_id') }}</span>
          <span v-if="usable.length === 0" class="ste-note is-warn" data-test="no-accounts">
            没有核验过的网盘账号：先到「配置 → 网盘」核验一个。
          </span>
          <span v-else class="ste-note"
            >建好后不能换账号；换账号时映射的目录回到这个账号的默认目录。</span
          >
        </label>
        <div v-else class="ste-field">
          <span class="ste-label">网盘账号</span>
          <span class="ste-fixed" data-test="account">{{
            bindingLabel(draft.binding_id, accounts)
          }}</span>
          <span class="ste-note">建好后不能换账号；要用别的账号就新建一个任务。</span>
        </div>
        <label class="ste-check">
          <input v-model="draft.enabled" type="checkbox" data-field="enabled" :disabled="busy" />
          启用（停用后不定时运行，手动运行不受影响）
        </label>
      </section>

      <section class="ste-section" aria-labelledby="ste-mappings">
        <h4 id="ste-mappings" class="ste-heading">目录映射</h4>
        <p class="ste-note">
          每条映射把一个云盘目录生成到服务器上的一个输出目录。输出目录要写绝对路径，放在服务器
          MEDIA_STRM_ALLOWED_ROOTS 允许的目录下。
        </p>
        <div
          v-for="(m, i) in draft.mappings"
          :key="m.mapping_id"
          class="ste-map"
          :class="{ 'is-off': !m.enabled }"
          :data-mapping="m.mapping_id"
        >
          <div class="ste-map-head">
            <label class="ste-check">
              <input
                v-model="m.enabled"
                type="checkbox"
                data-field="map-enabled"
                :disabled="busy"
              />
              映射 {{ i + 1 }}
            </label>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="remove-mapping"
              :aria-label="`删掉映射 ${i + 1}`"
              :disabled="busy"
              @click="draft.mappings.splice(i, 1)"
            >
              删掉
            </button>
          </div>
          <div class="ste-field">
            <span class="ste-label">云盘目录</span>
            <CloudDirPicker
              :accounts="accounts"
              :model-value="{ binding_id: draft.binding_id, root_id: m.cloud_root_id }"
              hide-account
              :disabled="busy || !account"
              @update:model-value="m.cloud_root_id = $event.root_id"
            />
            <span v-if="shown(mappingKey(m.mapping_id, 'dir'))" class="ste-error" data-error="dir">
              {{ shown(mappingKey(m.mapping_id, 'dir')) }}
            </span>
          </div>
          <label class="ste-field">
            <span class="ste-label">输出目录</span>
            <input
              v-model="m.output_root"
              class="m-input m-num"
              data-field="output_root"
              maxlength="256"
              spellcheck="false"
              placeholder="/strm/电影"
              :aria-invalid="!!shown(mappingKey(m.mapping_id, 'output_root'))"
              :disabled="busy"
            />
            <span
              v-if="shown(mappingKey(m.mapping_id, 'output_root'))"
              class="ste-error"
              data-error="output_root"
            >
              {{ shown(mappingKey(m.mapping_id, 'output_root')) }}
            </span>
          </label>
          <p v-if="moved(m)" class="ste-note is-warn" data-test="moved">
            改了目录：下次运行按新目录生成，旧位置里已经换到新位置的文件会删掉。
          </p>
        </div>
        <p v-if="draft.mappings.length === 0" class="ste-note is-warn" data-test="no-mappings">
          没有映射时运行什么也不生成。
        </p>
        <p v-if="removedCount > 0" class="ste-note" data-test="removed">
          删掉的 {{ removedCount }} 条映射不再生成，已经生成的 STRM 文件留着。
        </p>
        <span v-if="shown('mappings')" class="ste-error" role="alert">{{ shown('mappings') }}</span>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-glass ste-add"
          data-action="add-mapping"
          :disabled="busy || draft.mappings.length >= MAX_MAPPINGS"
          @click="addMapping(draft, account, seenIds)"
        >
          ＋ 加一个目录
        </button>
      </section>

      <section class="ste-section" aria-labelledby="ste-play">
        <h4 id="ste-play" class="ste-heading">播放地址</h4>
        <label class="ste-field">
          <span class="ste-label">STRM 里写的地址</span>
          <input
            v-model="draft.base_url"
            class="m-input m-num"
            data-field="base_url"
            spellcheck="false"
            inputmode="url"
            :placeholder="defaults?.base_url || 'http://192.168.1.10:8000'"
            :aria-invalid="!!shown('base_url')"
            :disabled="busy"
          />
          <span v-if="shown('base_url')" class="ste-error">{{ shown('base_url') }}</span>
          <span class="ste-note" data-test="url-note">{{ urlNote }}</span>
          <span v-if="urlChanged" class="ste-note is-warn" data-test="url-changed">
            改了播放地址：已经生成的文件还是旧地址，保存后在映射上点「修复」才会重写。
          </span>
        </label>
      </section>

      <section class="ste-section" aria-labelledby="ste-schedule">
        <h4 id="ste-schedule" class="ste-heading">定时</h4>
        <label class="ste-check">
          <input
            v-model="draft.schedule.enabled"
            type="checkbox"
            data-field="schedule-enabled"
            :disabled="busy"
          />
          定时运行（开着的映射都全量生成）
        </label>
        <div v-if="draft.schedule.enabled" class="ste-pair">
          <div class="ste-field">
            <span class="ste-label">频率</span>
            <CronField
              v-model="draft.schedule.cron"
              :timezone="draft.schedule.timezone"
              :next-run-at="nextRunAt"
              :disabled="busy"
            />
            <span v-if="shown('cron')" class="ste-error">{{ shown('cron') }}</span>
          </div>
          <label class="ste-field">
            <span class="ste-label">时区</span>
            <input
              v-model="draft.schedule.timezone"
              class="m-input m-num"
              data-field="timezone"
              spellcheck="false"
              placeholder="Asia/Shanghai"
              :aria-invalid="!!shown('timezone')"
              :disabled="busy"
            />
            <span v-if="shown('timezone')" class="ste-error">{{ shown('timezone') }}</span>
          </label>
        </div>
        <p v-if="draft.schedule.enabled && !draft.enabled" class="ste-note is-warn">
          任务停用了，定时不会运行。
        </p>
      </section>

      <section class="ste-section" aria-labelledby="ste-run">
        <h4 id="ste-run" class="ste-heading">运行</h4>
        <label class="ste-field ste-short">
          <span class="ste-label">超时（分钟）</span>
          <OptionalNumber
            v-model="draft.timeout_minutes"
            data-field="timeout"
            inputmode="decimal"
            placeholder="按全局"
            :aria-invalid="!!shown('timeout')"
            :disabled="busy"
          />
          <span v-if="shown('timeout')" class="ste-error">{{ shown('timeout') }}</span>
          <span class="ste-note">{{ timeoutNote }}</span>
        </label>
        <label class="ste-check">
          <input
            v-model="draft.postprocess.emby_refresh"
            type="checkbox"
            data-field="emby_refresh"
            :disabled="busy"
          />
          生成的文件有变化时让 Emby 刷新媒体库
        </label>
        <label class="ste-check">
          <input
            v-model="draft.postprocess.notify"
            type="checkbox"
            data-field="notify"
            :disabled="busy"
          />
          生成的文件有变化时发通知
        </label>
      </section>
    </div>
    <template #footer>
      <p v-if="error" class="ste-save-error" role="alert" data-test="save-error">{{ error }}</p>
      <div class="ste-actions">
        <button type="button" class="m-btn m-btn-glass" :disabled="busy" @click="emit('close')">
          取消
        </button>
        <button
          type="button"
          class="m-btn m-btn-primary"
          data-action="save-task"
          :disabled="busy || unchanged"
          @click="save"
        >
          {{ busy ? '保存中…' : unchanged ? '没有改动' : isNew ? '新建任务' : '保存' }}
        </button>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
.ste {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.ste-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ste-section + .ste-section {
  padding-top: 16px;
  border-top: 1px solid var(--m-line);
}
.ste-heading {
  margin: 0;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.ste-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.ste-short {
  max-width: 240px;
}
.ste-label {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ste-fixed {
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.ste-note {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ste-note.is-warn {
  color: var(--state-warning);
}
.ste-error,
.ste-save-error {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--state-error);
}
.ste-check {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.ste-check input {
  accent-color: var(--accent);
}
.ste-map {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
}
.ste-map.is-off {
  opacity: 0.75;
}
.ste-map-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.ste-add {
  align-self: flex-start;
}
.ste-pair {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: 12px;
}
.ste-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
@media (max-width: 768px) {
  .ste-pair {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
