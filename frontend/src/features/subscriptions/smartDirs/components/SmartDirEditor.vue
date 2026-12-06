<script lang="ts">
import type { PickerOption } from './ValuePicker.vue'

/** 一个 TMDB 字典的读取状态（页面打开时在后台读） */
export interface DictionaryState {
  state: 'loading' | 'ready' | 'failed'
  options: PickerOption[]
}
</script>

<script setup lang="ts">
// features/subscriptions/smartDirs/components/SmartDirEditor.vue —— 新建或编辑一条 TMDB 智能目录（抽屉）
// 草稿只在这里改；「保存这条」把写回的规则交给页面整表保存（PUT legacy-rules），失败时草稿留着，
// 页面把原因传回来。打开时按传进来的规则重新取草稿；打开期间页面重新读取不会冲掉正在填的内容。
// 条件按字段加：有 TMDB 字典的（类型、语言、地区）从字典里选，字典没读到时直接填代码。
import { computed, nextTick, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import type { OrganizationDictionaryName } from '@/api/media/organization'
import OptionalNumber from '@/features/media/components/OptionalNumber.vue'
import type { OrganizationReference } from '@/types/media'
import {
  CONDITION_FIELDS,
  MEDIA_KINDS,
  MEDIA_LABELS,
  TITLE_PRESETS,
  conditionLabel,
  dictionariesFor,
  directoryOf,
  draftOf,
  isTitlePreset,
  newDraft,
  parseValue,
  sameDirectory,
  templateGroups,
  templateText,
  titleStyleLabel,
  validateDraft,
  type DraftField,
  type MediaKind,
  type SmartDirDraft,
  type SmartDirEntry,
} from '../smartDirs'
import ValuePicker, { type FreeParse } from './ValuePicker.vue'

const props = withDefaults(
  defineProps<{
    open: boolean
    /** null 是新建 */
    entry: SmartDirEntry | null
    entries: readonly SmartDirEntry[]
    reference: OrganizationReference
    dictionaries: Partial<Record<OrganizationDictionaryName, DictionaryState>>
    busy?: boolean
    error?: string | null
  }>(),
  { busy: false, error: null },
)
const emit = defineEmits<{ close: []; save: [next: SmartDirEntry] }>()
const fresh = (): SmartDirDraft => (props.entry ? draftOf(props.entry) : newDraft(props.entries))
const draft = ref<SmartDirDraft>(fresh())
/** 点过保存才显示错误，免得新建时一打开就满屏红字 */
const submitted = ref(false)
const form = ref<HTMLElement | null>(null)

watch(
  () => props.open,
  (open) => {
    if (!open) return
    draft.value = fresh()
    submitted.value = false
  },
)

const isNew = computed(() => props.entry === null)
const title = computed(() => (props.entry ? `编辑「${props.entry.name}」` : '新增智能目录'))
const templateIds = computed<Record<MediaKind, readonly string[]>>(() => ({
  movie: props.reference.rule_templates.movie ?? [],
  tv: props.reference.rule_templates.tv ?? [],
}))
const errors = computed(() =>
  validateDraft(draft.value, {
    otherNames: props.entries.filter((e) => e.name !== props.entry?.name).map((e) => e.name),
    templates: templateIds.value,
  }),
)
const shown = (field: DraftField): string | undefined =>
  submitted.value ? errors.value[field] : undefined
const output = computed(() => directoryOf(draft.value, props.entry?.dir ?? null))
const unchanged = computed(
  () =>
    props.entry !== null &&
    draft.value.name.trim() === props.entry.name &&
    sameDirectory(output.value, props.entry.dir),
)

async function save(): Promise<void> {
  submitted.value = true
  if (Object.keys(errors.value).length > 0) {
    await nextTick()
    form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
    return
  }
  // 交出去时草稿是对的；保存成功后列表里多了这条，抽屉关上的过程中不要按新列表报「同名」
  submitted.value = false
  emit('save', { name: draft.value.name.trim(), dir: output.value })
}

function toggleMedia(media: MediaKind, on: boolean): void {
  const set = new Set(draft.value.media_types)
  if (on) set.add(media)
  else set.delete(media)
  draft.value.media_types = MEDIA_KINDS.filter((m) => set.has(m))
}
// ---- 标题格式：三个预设或自定义 ----
const CUSTOM = '__custom__'
const titleChoice = computed({
  get: () => (isTitlePreset(draft.value.title_style) ? draft.value.title_style : CUSTOM),
  set: (choice: string) => {
    if (choice !== CUSTOM) draft.value.title_style = choice
    else if (isTitlePreset(draft.value.title_style)) {
      // 从预设的写法开始改
      draft.value.title_style =
        props.reference.title_styles[draft.value.title_style] ?? '{title} ({year})'
    }
  },
})
const presetPattern = (style: string) => props.reference.title_styles[style] ?? ''

function setTemplate(media: MediaKind, value: string): void {
  draft.value.templates = { ...draft.value.templates, [media]: value || null }
}

// ---- 条件 ----
const addable = computed(() =>
  CONDITION_FIELDS.filter(
    (f) =>
      props.reference.legacy_condition_fields.includes(f) &&
      !draft.value.conditions.some((c) => c.field === f),
  ),
)

function addCondition(event: Event): void {
  const select = event.target as HTMLSelectElement
  if (select.value) draft.value.conditions.push({ field: select.value, include: [], exclude: [] })
  select.value = ''
}

interface Choices {
  kind: 'dictionary' | 'loading' | 'free'
  options: PickerOption[]
}
const FREE: Choices = { kind: 'free', options: [] }

/** 这个条件的值从哪来：字典读好了用字典（几本合并），在读就等，全没读到就直接填 */
function choicesOf(field: string): Choices {
  const media = draft.value.media_types.length > 0 ? draft.value.media_types : MEDIA_KINDS
  const states = dictionariesFor(field, media).map((name) => props.dictionaries[name])
  if (states.length === 0) return FREE
  if (states.some((s) => !s || s.state === 'loading')) return { kind: 'loading', options: [] }
  const ready = states.filter((s) => s?.state === 'ready')
  if (ready.length === 0) return FREE
  const seen = new Map<string, PickerOption>()
  for (const option of ready.flatMap((s) => s?.options ?? [])) {
    if (!seen.has(option.value)) seen.set(option.value, option)
  }
  return { kind: 'dictionary', options: [...seen.values()] }
}
const usesDictionary = (field: string) => dictionariesFor(field, MEDIA_KINDS).length > 0
const parserOf =
  (field: string): FreeParse =>
  (entry) =>
    parseValue(field, entry)

const PLACEHOLDERS: Record<string, [dictionary: string, free: string]> = {
  genre_ids: ['例如 动画', '填 TMDB 类型 ID，例如 16'],
  original_language: ['例如 日语', '填语言代码，例如 ja'],
  production_countries: ['例如 日本', '填地区代码，例如 JP'],
  origin_country: ['例如 日本', '填地区代码，例如 JP'],
  release_year: ['', '2020 或 2000-2010'],
  title_keyword: ['', '片名里的词'],
  tmdb_keyword: ['', 'TMDB 关键词 ID 或名称'],
}
function placeholderOf(field: string, choices: Choices): string {
  const pair = PLACEHOLDERS[field] ?? ['', '']
  return choices.kind === 'dictionary' ? pair[0] : pair[1]
}
</script>

<template>
  <Drawer :open="open" :title="title" width="640px" @close="emit('close')">
    <div ref="form" class="sde" data-test="smart-dir-editor">
      <section class="sde-section">
        <label class="sde-field">
          <span class="sde-label">名称</span>
          <input
            v-model="draft.name"
            class="m-input"
            data-field="name"
            maxlength="256"
            placeholder="例如 日韩剧"
            :aria-invalid="!!shown('name')"
            :disabled="busy"
          />
          <span v-if="shown('name')" class="sde-error">{{ shown('name') }}</span>
        </label>
        <label class="sde-field">
          <span class="sde-label">目录</span>
          <input
            v-model="draft.path"
            class="m-input"
            data-field="path"
            maxlength="512"
            placeholder="例如 剧集/日韩"
            :aria-invalid="!!shown('path')"
            :disabled="busy"
          />
          <span v-if="shown('path')" class="sde-error">{{ shown('path') }}</span>
          <span class="sde-note">放在订阅的目标目录下；以 / 开头的从网盘根目录算。</span>
        </label>
        <div class="sde-pair">
          <label class="sde-field">
            <span class="sde-label">优先级</span>
            <OptionalNumber
              v-model="draft.priority"
              data-field="priority"
              inputmode="decimal"
              label="优先级"
              :aria-invalid="!!shown('priority')"
              :disabled="busy"
            />
            <span v-if="shown('priority')" class="sde-error">{{ shown('priority') }}</span>
            <span class="sde-note">数字小的先试，一样时按列表顺序。</span>
          </label>
          <div class="sde-field" role="group" aria-label="适用于">
            <span class="sde-label">适用于</span>
            <div class="sde-checks">
              <label v-for="m in MEDIA_KINDS" :key="m" class="sde-check">
                <input
                  type="checkbox"
                  :data-media="m"
                  :checked="draft.media_types.includes(m)"
                  :aria-invalid="!!shown('media_types')"
                  :disabled="busy"
                  @change="toggleMedia(m, ($event.target as HTMLInputElement).checked)"
                />
                {{ MEDIA_LABELS[m] }}
              </label>
            </div>
            <span v-if="shown('media_types')" class="sde-error">{{ shown('media_types') }}</span>
          </div>
        </div>
      </section>
      <section class="sde-section" aria-labelledby="sde-conditions">
        <h4 id="sde-conditions" class="sde-heading">条件</h4>
        <p class="sde-note">
          条件全符合才用这条；一项里填几个值，符合其中一个就行；命中任何一个排除的值就不用这条。没有条件时所有作品都用这条。
        </p>
        <div
          v-for="c in draft.conditions"
          :key="c.field"
          class="sde-cond"
          :data-condition="c.field"
        >
          <div class="sde-cond-head">
            <span class="sde-cond-name">{{ conditionLabel(c.field) }}</span>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="remove-condition"
              :disabled="busy"
              @click="draft.conditions = draft.conditions.filter((x) => x !== c)"
            >
              移除
            </button>
          </div>
          <p v-if="choicesOf(c.field).kind === 'loading'" class="sde-note" data-test="dict-loading">
            正在读取 TMDB 字典…
          </p>
          <template v-else>
            <p
              v-if="usesDictionary(c.field) && choicesOf(c.field).kind === 'free'"
              class="sde-note is-warn"
              data-test="dict-failed"
            >
              TMDB 字典没读到，直接填代码。
            </p>
            <div v-for="side in ['include', 'exclude'] as const" :key="side" class="sde-side">
              <span class="sde-side-label">{{ side === 'include' ? '包含' : '排除' }}</span>
              <ValuePicker
                v-model="c[side]"
                :data-side="side"
                :options="
                  choicesOf(c.field).kind === 'dictionary' ? choicesOf(c.field).options : null
                "
                :parse="parserOf(c.field)"
                :label="`${conditionLabel(c.field)}：${side === 'include' ? '包含' : '排除'}`"
                :placeholder="placeholderOf(c.field, choicesOf(c.field))"
                :disabled="busy"
              />
            </div>
          </template>
        </div>
        <span v-if="shown('conditions')" class="sde-error" role="alert">
          {{ shown('conditions') }}
        </span>
        <select
          v-if="addable.length > 0"
          class="m-input sde-add"
          data-test="add-condition"
          aria-label="添加条件"
          :disabled="busy"
          @change="addCondition"
        >
          <option value="">＋ 添加条件…</option>
          <option v-for="f in addable" :key="f" :value="f">{{ conditionLabel(f) }}</option>
        </select>
      </section>
      <section class="sde-section" aria-labelledby="sde-naming">
        <h4 id="sde-naming" class="sde-heading">命名</h4>
        <label class="sde-field">
          <span class="sde-label">作品目录名</span>
          <select v-model="titleChoice" class="m-input" data-field="title_style" :disabled="busy">
            <option v-for="s in TITLE_PRESETS" :key="s" :value="s">{{ titleStyleLabel(s) }}</option>
            <option :value="CUSTOM">自定义</option>
          </select>
          <input
            v-if="titleChoice === CUSTOM"
            v-model="draft.title_style"
            class="m-input"
            data-field="title_custom"
            maxlength="512"
            aria-label="自定义的作品目录名"
            :aria-invalid="!!shown('title_style')"
            :disabled="busy"
          />
          <span v-if="shown('title_style')" class="sde-error">{{ shown('title_style') }}</span>
          <span class="sde-note">
            {{
              titleChoice === CUSTOM
                ? '可以用 {title}、{year}、{tmdb_id} 等，例如 {title} ({year})'
                : `写法 ${presetPattern(draft.title_style)}`
            }}
          </span>
        </label>
        <label v-for="m in draft.media_types" :key="m" class="sde-field">
          <span class="sde-label">{{ MEDIA_LABELS[m] }}文件名</span>
          <select
            class="m-input"
            :data-template="m"
            :value="draft.templates[m] ?? ''"
            :aria-invalid="!!shown('templates')"
            :disabled="busy"
            @change="setTemplate(m, ($event.target as HTMLSelectElement).value)"
          >
            <option value="">{{ templateText(null, m) }}</option>
            <optgroup
              v-for="g in templateGroups(templateIds[m], draft.templates[m])"
              :key="g.label"
              :label="g.label"
            >
              <option v-for="o in g.options" :key="o.value" :value="o.value">{{ o.label }}</option>
            </optgroup>
          </select>
        </label>
        <span v-if="shown('templates')" class="sde-error">{{ shown('templates') }}</span>
      </section>

      <section class="sde-section" aria-labelledby="sde-size">
        <h4 id="sde-size" class="sde-heading">文件大小</h4>
        <div class="sde-size">
          <OptionalNumber
            v-model="draft.min_gb"
            data-field="min_gb"
            inputmode="decimal"
            label="最小（GB）"
            placeholder="不限"
            :aria-invalid="!!shown('size')"
            :disabled="busy"
          />
          <span>到</span>
          <OptionalNumber
            v-model="draft.max_gb"
            data-field="max_gb"
            inputmode="decimal"
            label="最大（GB）"
            placeholder="不限"
            :aria-invalid="!!shown('size')"
            :disabled="busy"
          />
          <span>GB</span>
        </div>
        <span v-if="shown('size')" class="sde-error">{{ shown('size') }}</span>
        <span class="sde-note">只收这个大小范围的文件；订阅自己设了大小时按订阅的。</span>
      </section>
    </div>
    <template #footer>
      <p v-if="error" class="sde-save-error" role="alert" data-test="save-error">{{ error }}</p>
      <div class="sde-actions">
        <button type="button" class="m-btn m-btn-glass" :disabled="busy" @click="emit('close')">
          取消
        </button>
        <button
          type="button"
          class="m-btn m-btn-primary"
          data-action="save-rule"
          :disabled="busy || unchanged"
          @click="save"
        >
          {{ busy ? '保存中…' : unchanged ? '没有改动' : isNew ? '添加这条' : '保存这条' }}
        </button>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
.sde {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.sde-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.sde-section + .sde-section {
  padding-top: 16px;
  border-top: 1px solid var(--m-line);
}
.sde-heading {
  margin: 0;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.sde-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.sde-label,
.sde-side-label {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sde-note {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.sde-note.is-warn {
  color: var(--state-warning);
}
.sde-error,
.sde-save-error {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--state-error);
}
.sde-pair {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 12px;
}
.sde-checks {
  display: flex;
  gap: 16px;
  min-height: 36px;
  align-items: center;
}
.sde-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.sde-check input {
  accent-color: var(--accent);
}
.sde-cond {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
}
.sde-cond-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.sde-cond-name {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text);
}
.sde-side {
  display: grid;
  grid-template-columns: 40px minmax(0, 1fr);
  align-items: start;
  gap: 8px;
}
.sde-side-label {
  line-height: 36px;
}
.sde-add {
  align-self: flex-start;
  width: auto;
}
.sde-size {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sde-size :deep(input) {
  width: 8em;
}
.sde-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
@media (max-width: 768px) {
  .sde-pair {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
