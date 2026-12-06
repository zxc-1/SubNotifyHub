<script lang="ts">
/** 空着是 null（按全局、不限），不是数字是 NaN（原样交给校验报错） */
export function parseOptionalNumber(text: string): number | null {
  const trimmed = text.trim()
  if (!trimmed) return null
  const n = Number(trimmed)
  return Number.isFinite(n) ? n : Number.NaN
}
</script>

<script setup lang="ts">
// features/media/components/OptionalNumber.vue —— 可以空着的数字（验链次数和间隔、天数这类「空着按全局」的项）
// v-model 是数字或 null，输入框里的字自己留着：按 v-model 重写输入框会吞掉刚打的小数点（「0.」读出来是 0），
// 填错时还会显示成 NaN。所以只有外面的值和输入框读出来的不一样（撤销、恢复默认）时才重写。
import { ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    modelValue: number | null
    /** 放在 <label> 里时不用给，读屏软件读 label 的字 */
    label?: string
    placeholder?: string
    disabled?: boolean
    /** 只收整数的写 numeric，可以有小数的写 decimal（手机键盘不同） */
    inputmode?: 'numeric' | 'decimal'
  }>(),
  { label: undefined, placeholder: undefined, disabled: false, inputmode: 'numeric' },
)
const emit = defineEmits<{ 'update:modelValue': [value: number | null] }>()

const same = (a: number | null, b: number | null) =>
  a === b || (a !== null && b !== null && Number.isNaN(a) && Number.isNaN(b))
const show = (value: number | null) => (value === null ? '' : String(value))

const text = ref(show(props.modelValue))

watch(
  () => props.modelValue,
  (next) => {
    if (!same(parseOptionalNumber(text.value), next)) text.value = show(next)
  },
)

function onInput(event: Event): void {
  text.value = (event.target as HTMLInputElement).value
  emit('update:modelValue', parseOptionalNumber(text.value))
}
</script>

<template>
  <input
    class="m-input m-num"
    :value="text"
    :inputmode="inputmode"
    :aria-label="label"
    :placeholder="placeholder"
    :disabled="disabled"
    @input="onInput"
  />
</template>
