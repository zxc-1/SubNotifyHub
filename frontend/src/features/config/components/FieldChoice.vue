<script setup lang="ts">
// features/config/components/FieldChoice.vue —— 枚举字段的分段单选
// 默认：选项 ≤4 是等宽分段、选中块滑动；更多时换成可换行的选项块。variant="chips" 是一排胶囊。
// 正好 4 个时手机上排成两行两列（不滑动），一行塞 4 个会把「官方接口」这类选项名折成两行。
// 下方的说明跟着当前选中项变（option.desc），没有时用 hint。
// 当前值不在选项里时原样显示为一个额外选项，不改写数据。
// 给了 modelValue 时是 v-model 用法（原生卡片的草稿）：按它显示，选了只发 update:modelValue，
// 不写配置页的 .env 改动（不进底部保存条）。

import { computed, ref } from 'vue'
import { useConfigStore } from '../store'
import CfgField from './CfgField.vue'

export interface ChoiceOption {
  value: string
  label: string
  // 选项上的短提示：分段控件里显示在选项名下面，胶囊里作为悬停提示
  hint?: string
  // 选中时显示在控件下方的说明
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
  wide?: boolean
  variant?: 'segmented' | 'chips'
  modelValue?: string
}
const props = withDefaults(defineProps<Props>(), {
  fallback: '',
  unknownHint: '',
  variant: 'segmented',
  modelValue: undefined,
})
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const store = useConfigStore()
const chips = computed(() => props.variant === 'chips')
const groupRef = ref<HTMLElement | null>(null)

const value = computed<string>(() => {
  if (props.modelValue !== undefined) return props.modelValue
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
const segmented = computed(() => !chips.value && items.value.length <= 4)
const quad = computed(() => segmented.value && items.value.length === 4)
const rowDesc = computed(() => items.value[activeIndex.value]?.desc || props.hint || '')

function pick(v: string): void {
  if (props.disabled || v === value.value) return
  if (props.modelValue !== undefined) emit('update:modelValue', v)
  else store.setField(props.id, v)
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
  <CfgField
    :label="label"
    :label-id="`${id}__label`"
    :desc="rowDesc"
    :class="{ 'cfg-span': wide }"
    :disabled="disabled"
  >
    <div
      ref="groupRef"
      class="cfg-choice"
      :class="{ chips, segmented, quad, wrap: !chips && !segmented, disabled }"
      role="radiogroup"
      :aria-labelledby="`${id}__label`"
      :data-field="id"
      :style="segmented ? { '--n': items.length, '--i': Math.max(activeIndex, 0) } : undefined"
      @keydown="onKeydown"
    >
      <span v-if="segmented && activeIndex >= 0" class="cfg-choice-thumb" aria-hidden="true" />
      <button
        v-for="(o, i) in items"
        :key="o.value"
        type="button"
        role="radio"
        class="cfg-choice-item"
        :class="{ active: i === activeIndex }"
        :aria-checked="i === activeIndex"
        :tabindex="i === Math.max(activeIndex, 0) ? 0 : -1"
        :title="chips && o.hint ? o.hint : undefined"
        :disabled="disabled"
        @click="pick(o.value)"
      >
        <span class="cfg-choice-label">{{ o.label }}</span>
        <span v-if="!chips && o.hint" class="cfg-choice-hint">{{ o.hint }}</span>
      </button>
    </div>
  </CfgField>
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

/* 胶囊：一排可换行的选项，选中项用强调色描边和浅底 */
.cfg-choice.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0;
  border: 0;
  background: transparent;
}
.cfg-choice.chips .cfg-choice-item {
  min-height: 30px;
  padding: 0 13px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-1);
}
.cfg-choice.chips .cfg-choice-label {
  font-size: var(--fs-sm);
  font-weight: 600;
}
.cfg-choice.chips .cfg-choice-item:hover:not(:disabled):not(.active) {
  color: var(--text);
  border-color: var(--border-strong);
}
.cfg-choice.chips .cfg-choice-item.active {
  color: var(--accent-text);
  border-color: color-mix(in srgb, var(--accent) 55%, transparent);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.cfg-choice.chips .cfg-choice-item:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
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
  .cfg-choice.quad {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 4px;
  }
  .cfg-choice.quad .cfg-choice-thumb {
    display: none;
  }
  /* 左右只留 2px：Linux 常用的 DejaVu Sans 比系统字体宽，320 宽时「Telegram Bot」约 97px，
     格子留 8px 边距就只剩 91px，会折成两行。文字居中，边距小也看不出来。 */
  .cfg-choice.quad .cfg-choice-item {
    padding: 6px 2px;
    border: 1px solid transparent;
  }
  .cfg-choice.quad .cfg-choice-item.active {
    background: var(--surface-3);
    border-color: var(--border-strong);
  }
}
</style>
