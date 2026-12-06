<script setup lang="ts">
// features/media/components/CronField.vue —— 定时：预设加原始表达式（设计 4.6）
// 只查是不是 5 段，完整校验交给后端（保存时回 422）。下次运行时间以后端返回的 next_run_at 为准，
// 前端不自己算，免得和后端的解析规则不一致。
import { computed, ref, watch } from 'vue'
import { formatDateTime } from '@/utils/format'

const PRESETS = [
  { value: '0 * * * *', label: '每小时' },
  { value: '0 */6 * * *', label: '每 6 小时' },
  { value: '0 */12 * * *', label: '每 12 小时' },
  { value: '0 3 * * *', label: '每天 3:00' },
  { value: '0 20 * * *', label: '每天 20:00' },
]
const CUSTOM = 'custom'

const props = withDefaults(
  defineProps<{
    modelValue: string
    nextRunAt?: string | null
    timezone?: string
    label?: string
    disabled?: boolean
    /** 默认值这类不会自己运行的地方不写下次运行 */
    hideNext?: boolean
  }>(),
  { nextRunAt: null, timezone: undefined, label: '定时', disabled: false, hideNext: false },
)
const emit = defineEmits<{ 'update:modelValue': [cron: string] }>()

const isPreset = (value: string) => PRESETS.some((p) => p.value === value)
const mode = ref(isPreset(props.modelValue) ? props.modelValue : CUSTOM)
const raw = ref(props.modelValue)
const error = ref('')
let emitted: string | null = null

watch(
  () => props.modelValue,
  (next) => {
    if (next === emitted) return
    emitted = null
    raw.value = next
    error.value = ''
    mode.value = isPreset(next) ? next : CUSTOM
  },
)

const nextText = computed(() =>
  props.nextRunAt
    ? `下次运行：${formatDateTime(props.nextRunAt)}`
    : `保存后按 ${props.timezone ?? '服务器'} 时区算下次运行时间`,
)

function send(cron: string): void {
  emitted = cron
  emit('update:modelValue', cron)
}

function onPreset(event: Event): void {
  const value = (event.target as HTMLSelectElement).value
  mode.value = value
  if (value === CUSTOM) return
  raw.value = value
  error.value = ''
  send(value)
}

function onRaw(event: Event): void {
  raw.value = (event.target as HTMLInputElement).value
  const parts = raw.value.trim().split(/\s+/).filter(Boolean)
  if (parts.length !== 5) {
    error.value = '格式是「分 时 日 月 周」5 段，用空格分开'
    return
  }
  error.value = ''
  send(parts.join(' '))
}
</script>

<template>
  <div class="cron">
    <div class="cron-row">
      <select
        class="m-select"
        :value="mode"
        :aria-label="label"
        :disabled="disabled"
        @change="onPreset"
      >
        <option v-for="p in PRESETS" :key="p.value" :value="p.value">{{ p.label }}</option>
        <option :value="CUSTOM">自定义</option>
      </select>
      <input
        v-if="mode === CUSTOM"
        class="m-input cron-raw m-num"
        type="text"
        spellcheck="false"
        :value="raw"
        :aria-label="`${label}的 Cron 表达式`"
        :aria-invalid="error ? 'true' : undefined"
        :disabled="disabled"
        placeholder="0 */6 * * *"
        @input="onRaw"
      />
    </div>
    <p v-if="error" class="cron-error" role="alert">{{ error }}</p>
    <p v-if="!hideNext" class="cron-next" data-test="cron-next">{{ nextText }}</p>
  </div>
</template>

<style scoped>
.cron {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.cron-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.cron-raw {
  width: 160px;
}
.cron-error,
.cron-next {
  margin: 0;
  font-size: var(--fs-xs);
}
.cron-error {
  color: var(--state-error);
}
.cron-next {
  color: var(--m-text-3);
}
</style>
