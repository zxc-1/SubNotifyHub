<script lang="ts">
/** 中英文逗号、顿号分开；去掉两头的空格和空的 */
export function splitWords(text: string): string[] {
  return text
    .split(/[,，、]/)
    .map((w) => w.trim())
    .filter(Boolean)
}
</script>

<script setup lang="ts">
// features/subscriptions/components/KeywordsInput.vue —— 用逗号分开的几个词（搜索关键词、质量排除项）
// v-model 是拆好的词，输入框里的字自己留着：按 v-model 重写输入框会吞掉刚打的逗号（「老白,」拆完还是「老白」），
// 所以只有外面的值和输入框拆出来的不一样（撤销、恢复默认、换了订阅）时才重写。
import { ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    modelValue: readonly string[]
    label: string
    placeholder?: string
    disabled?: boolean
  }>(),
  { placeholder: undefined, disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [words: string[]] }>()

const sameWords = (a: readonly string[], b: readonly string[]) =>
  a.length === b.length && a.every((w, i) => w === b[i])

const text = ref(props.modelValue.join(', '))

watch(
  () => [...props.modelValue],
  (next) => {
    if (!sameWords(splitWords(text.value), next)) text.value = next.join(', ')
  },
)

function onInput(event: Event): void {
  text.value = (event.target as HTMLInputElement).value
  emit('update:modelValue', splitWords(text.value))
}
</script>

<template>
  <input
    class="m-input"
    :value="text"
    :aria-label="label"
    :placeholder="placeholder"
    :disabled="disabled"
    @input="onInput"
  />
</template>
