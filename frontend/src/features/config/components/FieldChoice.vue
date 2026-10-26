<script setup lang="ts">
// features/config/components/FieldChoice.vue —— 枚举字段的分段单选
// 在 CfgGroup 里是一行设置：右边是紧凑的分段控件，左边的说明跟着当前选中项变（option.desc）。
// 不在 CfgGroup 里时选项 ≤4 是等宽分段、选中块滑动；更多时换成可换行的选项块。
// 当前值不在选项里时原样显示为一个额外选项，不改写数据。

import { computed, ref } from 'vue'
import { useConfigStore } from '../store'
import { useRowLayout } from '../layout'
import CfgRow from './CfgRow.vue'

export interface ChoiceOption {
  value: string
  label: string
  // 选项上的短提示：上下排列时显示在标签下面，设置行里作为悬停提示
  hint?: string
  // 选中时显示在设置行左侧的说明
  desc?: string
}

interface Props {
  id: string
  label: string
  options: ChoiceOption[]
  hint?: string
  // 字段为空时当作哪个值（例如 TG_BOT_MODE 为空即 polling）
  fallback?: string
  unknownHint?: string
  disabled?: boolean
}
const props = withDefaults(defineProps<Props>(), { fallback: '', unknownHint: '' })

const store = useConfigStore()
const row = useRowLayout()
const groupRef = ref<HTMLElement | null>(null)

const value = computed<string>(() => {
  const raw = store.current[props.id]
  const v = raw == null ? '' : String(raw).trim()
  return v === '' ? props.fallback : v
})

const known = computed(() => props.options.some((o) => o.value === value.value))

const items = computed<ChoiceOption[]>(() => {
  if (known.value) return props.options
  const hint = props.unknownHint || '未识别的值'
  return [
    ...props.options,
    { value: value.value, label: value.value || '（空）', hint, desc: hint },
  ]
})

const activeIndex = computed(() => items.value.findIndex((o) => o.value === value.value))
const segmented = computed(() => items.value.length <= 4)
const rowDesc = computed(() => items.value[activeIndex.value]?.desc || props.hint || '')

function pick(v: string): void {
  if (props.disabled || v === value.value) return
  store.setField(props.id, v)
}

function onKeydown(e: KeyboardEvent): void {
  const keys = ['ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp']
  if (!keys.includes(e.key)) return
  e.preventDefault()
  const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : -1
  const n = items.value.length
  const next = (Math.max(activeIndex.value, 0) + step + n) % n
  pick(items.value[next].value)
  const buttons = groupRef.value?.querySelectorAll<HTMLButtonElement>('[role="radio"]')
  buttons?.[next]?.focus()
}
</script>

<template>
  <CfgRow
    :label="label"
    :label-id="`${id}__label`"
    :desc="row ? rowDesc : hint"
    size="auto"
    :disabled="disabled"
  >
    <div
      ref="groupRef"
      class="cfg-choice"
      :class="{ compact: row, segmented: !row && segmented, wrap: !row && !segmented, disabled }"
      role="radiogroup"
      :aria-labelledby="`${id}__label`"
      :data-field="id"
      :style="
        !row && segmented ? { '--n': items.length, '--i': Math.max(activeIndex, 0) } : undefined
      "
      @keydown="onKeydown"
    >
      <span
        v-if="!row && segmented && activeIndex >= 0"
        class="cfg-choice-thumb"
        aria-hidden="true"
      />
      <button
        v-for="(o, i) in items"
        :key="o.value"
        type="button"
        role="radio"
        class="cfg-choice-item"
        :class="{ active: i === activeIndex }"
        :aria-checked="i === activeIndex"
        :tabindex="i === Math.max(activeIndex, 0) ? 0 : -1"
        :title="row && o.hint ? o.hint : undefined"
        :disabled="disabled"
        @click="pick(o.value)"
      >
        <span class="cfg-choice-label">{{ o.label }}</span>
        <span v-if="!row && o.hint" class="cfg-choice-hint">{{ o.hint }}</span>
      </button>
    </div>
  </CfgRow>
</template>

<style scoped>
.cfg-choice {
  position: relative;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--surface-1);
  padding: 4px;
}
.cfg-choice.segmented {
  display: grid;
  grid-template-columns: repeat(var(--n), minmax(0, 1fr));
}
.cfg-choice.wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.cfg-choice-thumb {
  position: absolute;
  top: 4px;
  bottom: 4px;
  left: 4px;
  width: calc((100% - 8px) / var(--n));
  border-radius: 9px;
  background: var(--surface-3);
  border: 1px solid var(--border-strong);
  box-shadow: var(--shadow-sm);
  transform: translateX(calc(var(--i) * 100%));
  transition: transform var(--motion-base) var(--easing);
}
.cfg-choice-item {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 1px;
  min-height: 36px;
  padding: 6px 12px;
  border-radius: 9px;
  color: var(--muted);
  cursor: pointer;
  transition:
    color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
.cfg-choice.wrap .cfg-choice-item {
  border: 1px solid transparent;
}
.cfg-choice.wrap .cfg-choice-item.active {
  background: var(--surface-3);
  border-color: var(--border-strong);
}
.cfg-choice-item:hover:not(:disabled) {
  color: var(--text);
}
.cfg-choice-item.active {
  color: var(--text-strong);
}
.cfg-choice-label {
  font-size: var(--fs-base);
  font-weight: 600;
  white-space: nowrap;
}
.cfg-choice-hint {
  font-size: var(--fs-xs);
  color: var(--faint);
  white-space: nowrap;
}
.cfg-choice-item.active .cfg-choice-hint {
  color: var(--muted);
}

/* 设置行里的紧凑分段：宽度跟内容走，选中项是一块浮起的底色 */
.cfg-choice.compact {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 2px;
  padding: 3px;
  border-radius: 10px;
  background: var(--surface-2);
}
.cfg-choice.compact .cfg-choice-item {
  min-height: 30px;
  padding: 0 14px;
  border-radius: 7px;
}
.cfg-choice.compact .cfg-choice-label {
  font-size: var(--fs-sm);
  font-weight: 500;
}
.cfg-choice.compact .cfg-choice-item:hover:not(:disabled):not(.active) {
  background: color-mix(in srgb, var(--text-strong) 5%, transparent);
}
.cfg-choice.compact .cfg-choice-item.active {
  background: var(--surface-3);
  box-shadow:
    0 0 0 1px var(--border-strong),
    0 1px 3px rgba(0, 0, 0, 0.18);
}
.cfg-choice.compact .cfg-choice-item.active .cfg-choice-label {
  font-weight: 600;
}

.cfg-choice.disabled {
  opacity: 0.55;
}
.cfg-choice.disabled .cfg-choice-item {
  cursor: not-allowed;
}
@media (max-width: 480px) {
  .cfg-choice-label,
  .cfg-choice-hint {
    white-space: normal;
    text-align: center;
  }
}
</style>
