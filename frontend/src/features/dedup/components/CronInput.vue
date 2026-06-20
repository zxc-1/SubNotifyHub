<script setup lang="ts">
// features/dedup/components/CronInput.vue —— 单行 cron 输入 + 校验 + 下次触发描述

import { computed } from 'vue'
import { describeNext, parseCron } from '../utils'

interface Props {
  modelValue: string
  label?: string
  placeholder?: string
}

const props = withDefaults(defineProps<Props>(), {
  label: 'Cron',
  placeholder: '0 3 * * *',
})

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const parsed = computed(() => parseCron(props.modelValue))
const isValid = computed(() => parsed.value.valid)
const error = computed(() => parsed.value.error)
const next = computed(() => (isValid.value ? describeNext(props.modelValue) : null))

defineExpose({ isValid })

function onInput(e: Event): void {
  emit('update:modelValue', (e.target as HTMLInputElement).value)
}
</script>

<template>
  <div class="cron-input">
    <label class="label">{{ label }}</label>
    <input
      type="text"
      class="input"
      :class="{ invalid: !isValid && props.modelValue }"
      :value="props.modelValue"
      :placeholder="placeholder"
      spellcheck="false"
      autocapitalize="off"
      @input="onInput"
    />
    <div class="status">
      <span v-if="!props.modelValue" class="hint">空白将沿用默认 cron</span>
      <span v-else-if="!isValid" class="err">{{ error }}</span>
      <span v-else-if="next?.ok" class="ok">
        下次：{{ next.relative }} · <span class="abs">{{ next.absolute }}</span>
      </span>
    </div>
  </div>
</template>

<style scoped>
.cron-input {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.label {
  font-size: var(--fs-sm);
  color: var(--text-muted);
}
.input {
  font-family: var(--font-mono, ui-monospace, monospace);
  padding: 8px 10px;
  background: var(--surface-2, var(--surface-1));
  border: 1px solid var(--border);
  border-radius: var(--radius-sm, 8px);
  color: var(--text);
  font-size: var(--fs-base);
}
.input.invalid {
  border-color: var(--state-error, #d24);
}
.status {
  font-size: var(--fs-xs);
  min-height: 14px;
}
.hint {
  color: var(--text-muted);
}
.err {
  color: var(--state-error, #d24);
}
.ok {
  color: var(--text-muted);
}
.ok .abs {
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
</style>
