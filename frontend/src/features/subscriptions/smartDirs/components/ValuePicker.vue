<script lang="ts">
/** 字典里的一项：value 是写进条件的代码，label 是显示名 */
export interface PickerOption {
  value: string
  label: string
}
/** 没有字典时怎么认一个值：返回要存的值，或者不收的原因 */
export type FreeParse = (entry: string) => { value: string } | { error: string }

let seq = 0
</script>

<script setup lang="ts">
// features/subscriptions/smartDirs/components/ValuePicker.vue —— TMDB 智能目录一个条件的值
// 已选的是小标签（× 去掉）；回车、逗号或离开输入框时加上打的值。有字典时用 datalist 给建议，
// 建议写成「日本（JP）」，按名字或代码找回代码，字典里没有的不加并写明；没有字典时按 parse 认值。
// 输入框空着时按退格删掉最后一个。
import { ref } from 'vue'

const props = withDefaults(
  defineProps<{
    modelValue: readonly string[]
    /** null：没有字典（关键词、年份，或者字典没读到） */
    options: PickerOption[] | null
    label: string
    placeholder?: string
    disabled?: boolean
    parse?: FreeParse
  }>(),
  { placeholder: '', disabled: false, parse: undefined },
)
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

const listId = `vp-list-${++seq}`
const text = ref('')
const error = ref('')
const SEPARATORS = /[,，、]/

const optionText = (o: PickerOption) => `${o.label}（${o.value}）`
const labelOf = (value: string) => props.options?.find((o) => o.value === value)?.label ?? value

function resolve(entry: string): { value: string } | { error: string } {
  if (!props.options) return props.parse ? props.parse(entry) : { value: entry }
  const lower = entry.toLowerCase()
  const hit = props.options.find(
    (o) =>
      optionText(o) === entry || o.label.toLowerCase() === lower || o.value.toLowerCase() === lower,
  )
  return hit ? { value: hit.value } : { error: `列表里没有「${entry}」` }
}

/** 加上这些值；有不收的就留下原因，返回是不是全收了 */
function add(entries: string[]): boolean {
  const next = [...props.modelValue]
  let ok = true
  for (const raw of entries) {
    const entry = raw.trim()
    if (!entry) continue
    const result = resolve(entry)
    if ('error' in result) {
      error.value = result.error
      ok = false
    } else if (!next.includes(result.value)) {
      next.push(result.value)
    }
  }
  if (next.length !== props.modelValue.length) emit('update:modelValue', next)
  return ok
}

function setText(input: HTMLInputElement, value: string): void {
  text.value = value
  // 父组件不重渲时 :value 不会回写，这里直接对齐
  input.value = value
}

function onInput(event: Event): void {
  const input = event.target as HTMLInputElement
  const value = input.value
  error.value = ''
  if (props.options?.some((o) => optionText(o) === value)) {
    // 从建议里选了一项
    add([value])
    setText(input, '')
  } else if (SEPARATORS.test(value)) {
    const parts = value.split(SEPARATORS)
    const rest = parts.pop() ?? ''
    add(parts)
    setText(input, rest)
  } else {
    text.value = value
  }
}

function commit(input: HTMLInputElement): void {
  if (text.value.trim() && add([text.value])) setText(input, '')
}

function onKeydown(event: KeyboardEvent): void {
  const input = event.target as HTMLInputElement
  if (event.key === 'Enter') {
    event.preventDefault()
    commit(input)
  } else if (event.key === 'Backspace' && input.value === '' && props.modelValue.length > 0) {
    emit('update:modelValue', props.modelValue.slice(0, -1))
  }
}

function remove(value: string): void {
  emit(
    'update:modelValue',
    props.modelValue.filter((v) => v !== value),
  )
}
</script>

<template>
  <div class="vp-wrap">
    <div class="vp" :class="{ 'is-disabled': disabled }">
      <span v-for="v in modelValue" :key="v" class="vp-chip">
        {{ labelOf(v) }}
        <button
          type="button"
          class="vp-x"
          :aria-label="`去掉「${labelOf(v)}」`"
          :disabled="disabled"
          @click="remove(v)"
        >
          ×
        </button>
      </span>
      <input
        class="vp-input"
        :value="text"
        :list="options ? listId : undefined"
        :aria-label="label"
        :placeholder="modelValue.length > 0 ? '' : placeholder"
        :disabled="disabled"
        enterkeyhint="done"
        @input="onInput"
        @keydown="onKeydown"
        @blur="commit($event.target as HTMLInputElement)"
      />
      <datalist v-if="options" :id="listId">
        <option v-for="o in options" :key="o.value" :value="optionText(o)" />
      </datalist>
    </div>
    <p v-if="error" class="vp-error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.vp-wrap {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.vp {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  min-height: 36px;
  padding: 3px 6px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
}
.vp:focus-within {
  border-color: color-mix(in srgb, var(--accent) 60%, var(--m-line));
}
.vp.is-disabled {
  opacity: 0.6;
}
.vp-chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  height: 24px;
  padding: 0 2px 0 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  color: var(--m-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  border: 1px solid color-mix(in srgb, var(--accent) 40%, var(--m-line));
}
.vp-x {
  width: 20px;
  height: 20px;
  border: 0;
  border-radius: 50%;
  background: none;
  color: var(--m-text-3);
  font: inherit;
  cursor: pointer;
}
.vp-x:hover:not(:disabled) {
  color: var(--m-text);
}
.vp-input {
  flex: 1 1 96px;
  min-width: 96px;
  height: 28px;
  border: 0;
  outline: 0;
  background: none;
  color: var(--m-text);
  font: inherit;
  font-size: var(--fs-sm);
}
.vp-error {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--state-error);
}
</style>
