<script lang="ts">
/** 跟随默认 / 自定义 / 关闭（第三项只在给了说法时出现，例如搜索来源的「不搜索」） */
export type TriValue = 'default' | 'custom' | 'off'
</script>

<script setup lang="ts">
// features/media/components/TriState.vue —— 订阅策略各分组的三态开关（设计 4.6）
// null（跟随全局默认）和 [] / 关闭意思不同，表单靠这个控件把三种情况分开，不互相转换。
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    modelValue: TriValue
    label?: string
    offLabel?: string
    defaultLabel?: string
    customLabel?: string
    disabled?: boolean
  }>(),
  {
    label: undefined,
    offLabel: undefined,
    defaultLabel: '跟随默认',
    customLabel: '自定义',
    disabled: false,
  },
)
const emit = defineEmits<{ 'update:modelValue': [value: TriValue] }>()

const options = computed<Array<{ value: TriValue; label: string }>>(() => [
  { value: 'default', label: props.defaultLabel },
  { value: 'custom', label: props.customLabel },
  ...(props.offLabel ? [{ value: 'off' as const, label: props.offLabel }] : []),
])
</script>

<template>
  <div class="m-seg is-sm tri" role="radiogroup" :aria-label="label">
    <button
      v-for="option in options"
      :key="option.value"
      type="button"
      role="radio"
      :aria-checked="modelValue === option.value"
      :class="{ 'is-active': modelValue === option.value }"
      :disabled="disabled"
      @click="emit('update:modelValue', option.value)"
    >
      {{ option.label }}
    </button>
  </div>
</template>

<style scoped>
.tri {
  flex-shrink: 0;
}
</style>
