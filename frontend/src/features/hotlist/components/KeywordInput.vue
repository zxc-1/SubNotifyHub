<script setup lang="ts">
// features/hotlist/components/KeywordInput.vue —— 关键词输入：已选词显示为可删 chip，回车 / 逗号添加，空输入退格删最后一个
// 中文输入法组字时不拆词、不提交；按标题子串匹配，所以不按空格拆（「星球大战」「Star Wars」都是一个词）。
import { computed, ref } from 'vue'
import Icon from '@/components/Icon.vue'

const props = withDefaults(
  defineProps<{
    id: string
    modelValue: string[]
    label: string
    placeholder?: string
  }>(),
  { placeholder: '输入后回车添加' },
)
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

const SEP = /[,，、;；]/
const text = ref('')
const inputRef = ref<HTMLInputElement | null>(null)
const words = computed(() => props.modelValue ?? [])

function add(raw: string[]): void {
  const next = [...words.value]
  for (const w of raw.map((x) => x.trim()).filter(Boolean)) if (!next.includes(w)) next.push(w)
  if (next.length !== words.value.length) emit('update:modelValue', next)
}
function remove(w: string): void {
  emit('update:modelValue', words.value.filter((x) => x !== w))
}
function commit(): void {
  if (!text.value.trim()) return
  add(text.value.split(SEP))
  text.value = ''
}
function onKeydown(e: KeyboardEvent): void {
  if (e.isComposing) return
  if (e.key === 'Enter') {
    e.preventDefault()
    commit()
  } else if (e.key === 'Backspace' && !text.value && words.value.length) {
    remove(words.value[words.value.length - 1])
  }
}
// 粘贴「花絮，预告」或直接敲出逗号：分隔符前的部分直接成词，最后一段留在输入框
function onInput(e: Event): void {
  if ((e as InputEvent).isComposing || !SEP.test(text.value)) return
  const parts = text.value.split(SEP)
  text.value = parts.pop() ?? ''
  add(parts)
}
</script>

<template>
  <div class="hl-kw-box" @click.self="inputRef?.focus()">
    <span v-for="w in words" :key="w" class="hl-kw-chip">
      <span>{{ w }}</span>
      <button type="button" class="hl-kw-x" :aria-label="`移除「${w}」`" @click="remove(w)"><Icon name="x" :size="11" /></button>
    </span>
    <input
      :id="id"
      ref="inputRef"
      v-model="text"
      type="text"
      autocomplete="off"
      spellcheck="false"
      :aria-label="label"
      :placeholder="words.length ? '' : placeholder"
      @keydown="onKeydown"
      @input="onInput"
      @blur="commit"
    />
  </div>
</template>

<style scoped>
.hl-kw-box {
  min-width: 0;
  min-height: 36px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  border-radius: var(--radius-md);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
  cursor: text;
  transition:
    border-color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.hl-kw-box:hover {
  border-color: var(--m-line-2);
}
/* 与 .m-input 聚焦一致 */
.hl-kw-box:focus-within {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--m-line-2));
  background: var(--m-fill-2);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
}
.hl-kw-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  padding: 0 4px 0 9px;
  border-radius: 7px;
  font-size: var(--fs-sm);
  color: var(--m-text);
  background: var(--m-fill-3);
}
.hl-kw-x.hl-kw-x {
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: none;
  color: var(--m-text-3);
  cursor: pointer;
}
.hl-kw-x.hl-kw-x:hover {
  color: var(--m-text);
  background: var(--m-fill-2);
}
.hl-kw-x.hl-kw-x:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.hl-kw-box input {
  flex: 1;
  min-width: 110px;
  height: 24px;
  padding: 0 2px;
  border: 0;
  outline: 0;
  background: none;
  font: inherit;
  font-size: var(--fs-base);
  color: var(--m-text);
}
.hl-kw-box input::placeholder {
  color: var(--m-text-3);
}
</style>
