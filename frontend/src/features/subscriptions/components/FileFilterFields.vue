<script setup lang="ts">
// features/subscriptions/components/FileFilterFields.vue —— 收哪些格式、多大的文件（订阅策略和订阅设置共用）
// 后缀：null 是不限格式，「不限」回到 null，「清空」是空表（什么都不收），「常用」只留常见的几种。
// 后缀列表来自 /subscriptions/video-extensions；值里有、列表里没有的也列出来，免得看不到。
import { computed } from 'vue'
import ByteSize from '@/features/media/components/ByteSize.vue'
import { COMMON_EXTENSIONS } from '../subscriptionForm'

export interface FileFilterValue {
  extensions: string[] | null
  min_bytes: number | null
  max_bytes: number | null
}

const props = withDefaults(
  defineProps<{
    modelValue: FileFilterValue
    /** /subscriptions/video-extensions，带点的小写后缀 */
    extensions: string[]
    disabled?: boolean
  }>(),
  { disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [value: FileFilterValue] }>()

const allExtensions = computed(() => {
  const listed = props.modelValue.extensions ?? []
  return [...props.extensions, ...listed.filter((e) => !props.extensions.includes(e))]
})
const common = computed(() => COMMON_EXTENSIONS.filter((e) => props.extensions.includes(e)))

function set(patch: Partial<FileFilterValue>): void {
  emit('update:modelValue', { ...props.modelValue, ...patch })
}

function extensionOn(ext: string): boolean {
  const list = props.modelValue.extensions
  return list === null || list.includes(ext)
}

function toggleExtension(ext: string): void {
  const current = props.modelValue.extensions ?? [...allExtensions.value]
  const next = current.includes(ext) ? current.filter((e) => e !== ext) : [...current, ext]
  set({ extensions: next })
}
</script>

<template>
  <div class="ff">
    <div class="ff-row">
      <span class="ff-label">格式</span>
      <button
        type="button"
        class="m-btn m-btn-sm m-btn-ghost"
        data-test="ext-all"
        :disabled="disabled"
        @click="set({ extensions: null })"
      >
        不限
      </button>
      <button
        type="button"
        class="m-btn m-btn-sm m-btn-ghost"
        data-test="ext-common"
        :disabled="disabled"
        @click="set({ extensions: [...common] })"
      >
        常用
      </button>
      <button
        type="button"
        class="m-btn m-btn-sm m-btn-ghost"
        data-test="ext-none"
        :disabled="disabled"
        @click="set({ extensions: [] })"
      >
        清空
      </button>
    </div>
    <div class="ff-chips" role="group" aria-label="收哪些格式">
      <button
        v-for="ext in allExtensions"
        :key="ext"
        type="button"
        class="ff-chip"
        :class="{ 'is-on': extensionOn(ext) }"
        :aria-pressed="extensionOn(ext)"
        :data-ext="ext"
        :disabled="disabled"
        @click="toggleExtension(ext)"
      >
        {{ ext }}
      </button>
    </div>
    <p v-if="modelValue.extensions === null" class="ff-note">不限格式：所有视频格式都收。</p>
    <p v-else-if="modelValue.extensions.length === 0" class="ff-note is-warn">
      一种格式都没选，什么文件都不会收。
    </p>
    <div class="ff-row">
      <span class="ff-label">大小</span>
      <ByteSize
        :model-value="modelValue.min_bytes"
        label="最小文件"
        :disabled="disabled"
        @update:model-value="set({ min_bytes: $event })"
      />
      <span class="ff-dash">到</span>
      <ByteSize
        :model-value="modelValue.max_bytes"
        label="最大文件"
        :disabled="disabled"
        @update:model-value="set({ max_bytes: $event })"
      />
      <span class="ff-note">空着是不限</span>
    </div>
  </div>
</template>

<style scoped>
.ff {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ff-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 10px;
}
.ff-label {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ff-dash {
  color: var(--m-text-3);
}
.ff-note {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ff-note.is-warn {
  color: var(--state-warning);
}
.ff-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.ff-chip {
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
.ff-chip.is-on {
  color: var(--m-text);
  border-color: color-mix(in srgb, var(--accent) 50%, var(--m-line));
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
</style>
