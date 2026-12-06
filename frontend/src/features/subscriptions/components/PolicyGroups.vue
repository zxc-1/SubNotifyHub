<script setup lang="ts">
// features/subscriptions/components/PolicyGroups.vue —— 订阅策略的各分组（设计 6.2 第 3 步）
// 质量、文件、搜索来源、搜索关键词、秒传、验链、剩余空间、完成后。每组「跟随默认 / 自定义」，
// 来源多一个「不搜索」，秒传是「开 / 关」。后缀：null 是不限格式，「全选」回到不限，「清空」是空表（什么都不收）。
import { computed } from 'vue'
import ByteSize from '@/features/media/components/ByteSize.vue'
import OrderedToggleList from '@/features/media/components/OrderedToggleList.vue'
import type { SubscriptionPolicy } from '@/types/media'
import {
  COMMON_EXTENSIONS,
  defaultSummary,
  type DraftErrors,
  type FormDraft,
  type PolicyGroup,
  type SourceOption,
} from '../subscriptionForm'
import PolicyGroupCard from './PolicyGroupCard.vue'
import QualityPolicy from './QualityPolicy.vue'

const props = withDefaults(
  defineProps<{
    modelValue: FormDraft
    defaults: SubscriptionPolicy
    sources: SourceOption[]
    /** /subscriptions/video-extensions，带点的小写后缀 */
    extensions: string[]
    errors?: DraftErrors
    disabled?: boolean
  }>(),
  { errors: () => ({}), disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [draft: FormDraft] }>()

const d = computed(() => props.modelValue)
const summary = (group: PolicyGroup) => defaultSummary(group, props.defaults, props.sources)
const onOff = (on: boolean | null | undefined) => (on ? '开' : '关')

function update(patch: Partial<FormDraft>): void {
  emit('update:modelValue', { ...props.modelValue, ...patch })
}

// ---- 文件 ----
const allExtensions = computed(() => {
  const listed = d.value.files.extensions ?? []
  return [...props.extensions, ...listed.filter((e) => !props.extensions.includes(e))]
})
const common = computed(() => COMMON_EXTENSIONS.filter((e) => props.extensions.includes(e)))

function extensionOn(ext: string): boolean {
  const list = d.value.files.extensions
  return list === null || list.includes(ext)
}

function toggleExtension(ext: string): void {
  const current = d.value.files.extensions ?? [...allExtensions.value]
  const next = current.includes(ext) ? current.filter((e) => e !== ext) : [...current, ext]
  setFiles({ extensions: next })
}

function setFiles(patch: Partial<FormDraft['files']>): void {
  update({ files: { ...d.value.files, ...patch } })
}

// ---- 关键词、验链 ----
const keywordsText = computed(() => d.value.keywords.value.join(', '))

function onKeywords(event: Event): void {
  const words = (event.target as HTMLInputElement).value
    .split(/[,，、]/)
    .map((w) => w.trim())
    .filter(Boolean)
  update({ keywords: { ...d.value.keywords, value: words } })
}

function readNumber(event: Event): number | null {
  const text = (event.target as HTMLInputElement).value.trim()
  if (!text) return null
  const n = Number(text)
  return Number.isFinite(n) ? n : Number.NaN
}

function setValidation(
  key: 'max_attempted' | 'max_valid_discovered' | 'interval_seconds',
  event: Event,
): void {
  update({ validation: { ...d.value.validation, [key]: readNumber(event) } })
}
</script>

<template>
  <div class="pg">
    <PolicyGroupCard
      title="质量"
      section="quality"
      :mode="d.quality.mode"
      :summary="summary('quality')"
      :error="errors.quality"
      :disabled="disabled"
      @mode="update({ quality: { ...d.quality, mode: $event } })"
    >
      <QualityPolicy
        :model-value="d.quality.value"
        :disabled="disabled"
        @update:model-value="update({ quality: { ...d.quality, value: $event } })"
      />
    </PolicyGroupCard>

    <PolicyGroupCard
      title="文件"
      section="files"
      hint="只收这些格式、这个大小范围里的文件"
      :mode="d.files.mode"
      :summary="summary('files')"
      :error="errors.files"
      :disabled="disabled"
      @mode="setFiles({ mode: $event })"
    >
      <div class="pg-row">
        <span class="pg-label">格式</span>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          data-test="ext-all"
          :disabled="disabled"
          @click="setFiles({ extensions: null })"
        >
          不限
        </button>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          data-test="ext-common"
          :disabled="disabled"
          @click="setFiles({ extensions: [...common] })"
        >
          常用
        </button>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          data-test="ext-none"
          :disabled="disabled"
          @click="setFiles({ extensions: [] })"
        >
          清空
        </button>
      </div>
      <div class="pg-chips" role="group" aria-label="收哪些格式">
        <button
          v-for="ext in allExtensions"
          :key="ext"
          type="button"
          class="pg-chip"
          :class="{ 'is-on': extensionOn(ext) }"
          :aria-pressed="extensionOn(ext)"
          :data-ext="ext"
          :disabled="disabled"
          @click="toggleExtension(ext)"
        >
          {{ ext }}
        </button>
      </div>
      <p v-if="d.files.extensions === null" class="pg-note">不限格式：所有视频格式都收。</p>
      <p v-else-if="d.files.extensions.length === 0" class="pg-note is-warn">
        一种格式都没选，什么文件都不会收。
      </p>
      <div class="pg-row">
        <span class="pg-label">大小</span>
        <ByteSize
          :model-value="d.files.min_bytes"
          label="最小文件"
          :disabled="disabled"
          @update:model-value="setFiles({ min_bytes: $event })"
        />
        <span class="pg-dash">到</span>
        <ByteSize
          :model-value="d.files.max_bytes"
          label="最大文件"
          :disabled="disabled"
          @update:model-value="setFiles({ max_bytes: $event })"
        />
        <span class="pg-note">空着是不限</span>
      </div>
    </PolicyGroupCard>

    <PolicyGroupCard
      title="搜索来源"
      section="sources"
      hint="全局停用的来源在这里打开也不会用；有自选链接时总是先用自选链接"
      :mode="d.sources.mode"
      off-label="不搜索"
      :summary="summary('sources')"
      :error="errors.sources"
      :disabled="disabled"
      @mode="update({ sources: { ...d.sources, mode: $event } })"
    >
      <OrderedToggleList
        v-if="d.sources.mode === 'custom'"
        :model-value="d.sources.items"
        label="搜索来源的顺序"
        :disabled="disabled"
        @update:model-value="update({ sources: { ...d.sources, items: $event } })"
      />
      <p v-else class="pg-note" data-test="no-search">不自动搜索，只用这个订阅的自选链接。</p>
    </PolicyGroupCard>

    <PolicyGroupCard
      title="搜索关键词"
      section="keywords"
      hint="除了片名以外再搜的词，例如英文名、别名"
      :mode="d.keywords.mode"
      :summary="summary('keywords')"
      :error="errors.keywords"
      :disabled="disabled"
      @mode="update({ keywords: { ...d.keywords, mode: $event } })"
    >
      <input
        class="m-input"
        data-field="keywords"
        :value="keywordsText"
        :disabled="disabled"
        placeholder="用逗号分开，例如 Breaking Bad, 绝命毒师"
        aria-label="搜索关键词"
        @input="onKeywords"
      />
    </PolicyGroupCard>

    <PolicyGroupCard
      title="秒传"
      section="rapid"
      hint="找到的资源先试秒传到网盘"
      :mode="d.rapid"
      :default-label="`跟随默认（${onOff(defaults.enable_rapid)}）`"
      custom-label="开"
      off-label="关"
      :summary="summary('rapid')"
      :error="errors.rapid"
      :disabled="disabled"
      @mode="update({ rapid: $event })"
    />

    <PolicyGroupCard
      title="验链"
      section="validation"
      hint="每轮最多核验多少个链接、找到几个有效的就停；空着按全局"
      :mode="d.validation.mode"
      :summary="summary('validation')"
      :error="errors.validation"
      :disabled="disabled"
      @mode="update({ validation: { ...d.validation, mode: $event } })"
    >
      <div class="pg-row">
        <label class="pg-num">
          最多尝试
          <input
            class="m-input m-num"
            inputmode="numeric"
            data-field="max_attempted"
            :value="d.validation.max_attempted ?? ''"
            :disabled="disabled"
            placeholder="按全局"
            @input="setValidation('max_attempted', $event)"
          />
          个
        </label>
        <label class="pg-num">
          找到
          <input
            class="m-input m-num"
            inputmode="numeric"
            data-field="max_valid_discovered"
            :value="d.validation.max_valid_discovered ?? ''"
            :disabled="disabled"
            placeholder="按全局"
            @input="setValidation('max_valid_discovered', $event)"
          />
          个有效就停
        </label>
        <label class="pg-num">
          间隔
          <input
            class="m-input m-num"
            inputmode="decimal"
            data-field="interval_seconds"
            :value="d.validation.interval_seconds ?? ''"
            :disabled="disabled"
            placeholder="按全局"
            @input="setValidation('interval_seconds', $event)"
          />
          秒
        </label>
      </div>
    </PolicyGroupCard>

    <PolicyGroupCard
      title="剩余空间"
      section="space"
      hint="网盘剩余空间不够时不转存"
      :mode="d.space.mode"
      :summary="summary('space')"
      :error="errors.space"
      :disabled="disabled"
      @mode="update({ space: { ...d.space, mode: $event } })"
    >
      <div class="pg-row">
        <label class="pg-switch">
          <input
            type="checkbox"
            role="switch"
            class="m-switch"
            data-field="space_enabled"
            :checked="d.space.enabled"
            :disabled="disabled"
            @change="
              update({
                space: { ...d.space, enabled: ($event.target as HTMLInputElement).checked },
              })
            "
          />
          检查剩余空间
        </label>
        <template v-if="d.space.enabled">
          <span class="pg-label">至少留</span>
          <ByteSize
            :model-value="d.space.min_free_bytes"
            label="最小剩余空间"
            :disabled="disabled"
            @update:model-value="update({ space: { ...d.space, min_free_bytes: $event ?? 0 } })"
          />
        </template>
      </div>
    </PolicyGroupCard>

    <PolicyGroupCard
      title="完成后"
      section="postprocess"
      hint="这一轮有新文件时"
      :mode="d.postprocess.mode"
      :summary="summary('postprocess')"
      :error="errors.postprocess"
      :disabled="disabled"
      @mode="update({ postprocess: { ...d.postprocess, mode: $event } })"
    >
      <div class="pg-row">
        <label class="pg-switch">
          <input
            type="checkbox"
            role="switch"
            class="m-switch"
            data-field="emby_refresh"
            :checked="d.postprocess.emby_refresh"
            :disabled="disabled"
            @change="
              update({
                postprocess: {
                  ...d.postprocess,
                  emby_refresh: ($event.target as HTMLInputElement).checked,
                },
              })
            "
          />
          刷新 Emby
        </label>
        <label class="pg-switch">
          <input
            type="checkbox"
            role="switch"
            class="m-switch"
            data-field="notify"
            :checked="d.postprocess.notify"
            :disabled="disabled"
            @change="
              update({
                postprocess: {
                  ...d.postprocess,
                  notify: ($event.target as HTMLInputElement).checked,
                },
              })
            "
          />
          发通知
        </label>
      </div>
    </PolicyGroupCard>
  </div>
</template>

<style scoped>
.pg {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pg-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 10px;
}
.pg-label {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.pg-dash {
  color: var(--m-text-3);
}
.pg-note {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.pg-note.is-warn {
  color: var(--state-warning);
}
.pg-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.pg-chip {
  height: 26px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  color: var(--m-text-3);
  font: inherit;
  font-size: var(--fs-xs);
  cursor: pointer;
}
.pg-chip.is-on {
  color: var(--m-text);
  border-color: color-mix(in srgb, var(--accent) 50%, var(--m-line));
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.pg-num {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.pg-num input {
  width: 84px;
}
.pg-switch {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
</style>
