<script setup lang="ts">
// features/media/components/ByteSize.vue —— 按 GiB / MiB 填写的字节数，v-model 是字节数（空为 null）
// 换单位时保留填的数字、改算字节数；填错不发出去，就地提示。悬停看原始字节数。
import { ref, watch } from 'vue'
import { joinBytes, splitBytes, type ByteUnit } from '../byteSize'

const props = withDefaults(
  defineProps<{ modelValue: number | null; label?: string; disabled?: boolean }>(),
  { label: undefined, disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [bytes: number | null] }>()

const text = ref('')
const unit = ref<ByteUnit>('GiB')
const error = ref('')
// 自己发出去的值回到 props 时不重排输入（1024 MiB 不要跳成 1 GiB）
let emitted: { bytes: number | null } | null = null

function show(bytes: number | null): void {
  const parts = splitBytes(bytes)
  text.value = parts.value
  unit.value = parts.unit
  error.value = ''
}
show(props.modelValue)

watch(
  () => props.modelValue,
  (next) => {
    if (emitted && emitted.bytes === next) return
    emitted = null
    show(next)
  },
)

function commit(): void {
  const bytes = joinBytes(text.value, unit.value)
  if (bytes === 'invalid') {
    error.value = '要填不小于 0 的数字'
    return
  }
  error.value = ''
  emitted = { bytes }
  emit('update:modelValue', bytes)
}

function onInput(event: Event): void {
  text.value = (event.target as HTMLInputElement).value
  commit()
}

function onUnit(event: Event): void {
  unit.value = (event.target as HTMLSelectElement).value as ByteUnit
  if (text.value.trim()) commit()
}
</script>

<template>
  <span class="bs" :title="modelValue === null ? undefined : `${modelValue} 字节`">
    <input
      class="m-input bs-value m-num"
      type="text"
      inputmode="decimal"
      :value="text"
      :aria-label="label"
      :aria-invalid="error ? 'true' : undefined"
      :disabled="disabled"
      placeholder="不限"
      @input="onInput"
    />
    <select
      class="m-select bs-unit"
      :value="unit"
      :aria-label="label ? `${label}的单位` : '单位'"
      :disabled="disabled"
      @change="onUnit"
    >
      <option value="GiB">GiB</option>
      <option value="MiB">MiB</option>
    </select>
    <span v-if="error" class="bs-error" role="alert">{{ error }}</span>
  </span>
</template>

<style scoped>
.bs {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.bs-value {
  width: 96px;
}
.bs-unit {
  width: 76px;
}
.bs-error {
  width: 100%;
  font-size: var(--fs-xs);
  color: var(--state-error);
}
</style>
