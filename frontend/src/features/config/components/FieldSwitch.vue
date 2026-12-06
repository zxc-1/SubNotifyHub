<script setup lang="ts">
// features/config/components/FieldSwitch.vue —— 布尔字段的开关行
// 整行是一个 role="switch" 按钮：标题作为可访问名，说明作为可访问描述。
// 默认是一张描边卡片；plain 是无边框的一行（放进面板自己的卡片里用）；compact 用于面板头部的总开关。
// tone="warn" 用于放宽安全限制的开关：开启时整行用警示色。
// 给了 modelValue 时是 v-model 用法（原生卡片的草稿）：按它显示，点了只发 update:modelValue，
// 不写配置页的 .env 改动（不进底部保存条）。

import { computed } from 'vue'
import { useConfigStore } from '../store'
import SwitchTrack from './SwitchTrack.vue'

interface Props {
  id: string
  label: string
  desc?: string
  tone?: 'default' | 'warn'
  compact?: boolean
  disabled?: boolean
  // 字段缺失时按什么显示：和后端 Settings 默认值一致（例如 FORWARD_BRIDGE_ENABLED 默认 True）
  fallback?: boolean
  wide?: boolean
  plain?: boolean
  modelValue?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  desc: '',
  tone: 'default',
  fallback: false,
  modelValue: undefined,
})
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()

const store = useConfigStore()

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

const on = computed<boolean>(() => {
  if (props.modelValue !== undefined) return props.modelValue
  const v = store.current[props.id]
  if (v == null || v === '') return props.fallback
  return truthy(v)
})

function toggle(): void {
  if (props.disabled) return
  if (props.modelValue !== undefined) emit('update:modelValue', !on.value)
  else store.setField(props.id, !on.value)
}
</script>

<template>
  <button
    type="button"
    role="switch"
    class="cfg-switch"
    :class="{
      on,
      compact,
      plain: plain && !compact,
      'cfg-span': wide,
      'tone-warn': tone === 'warn',
    }"
    :aria-checked="on"
    :aria-labelledby="`${id}__label`"
    :aria-describedby="!compact && (desc || $slots.default) ? `${id}__desc` : undefined"
    :disabled="disabled"
    :data-field="id"
    @click="toggle"
  >
    <span class="cfg-switch-text">
      <span :id="`${id}__label`" class="cfg-switch-label">{{ label }}</span>
      <span v-if="!compact && (desc || $slots.default)" :id="`${id}__desc`" class="cfg-switch-desc">
        <slot>{{ desc }}</slot>
      </span>
    </span>
    <SwitchTrack :on="on" :tone="tone" />
  </button>
</template>

<style scoped>
/* 默认是独立的描边卡片。开关状态只由轨道表达；卡片边框不跟着变色，免得一页里到处是橙边。 */
.cfg-switch {
  display: flex;
  align-items: center;
  gap: 16px;
  width: 100%;
  padding: 12px 14px;
  text-align: left;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--surface-1);
  color: var(--text);
  cursor: pointer;
  transition:
    border-color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
.cfg-switch:hover:not(:disabled) {
  border-color: var(--border-strong);
}
.cfg-switch:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.cfg-switch-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  flex: 1 1 auto;
  min-width: 0;
}
.cfg-switch-label {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text-strong);
}
.cfg-switch-desc {
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--muted);
}
.cfg-switch-desc :deep(code) {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: 0.92em;
  padding: 0 4px;
  border-radius: 4px;
  background: var(--surface-3);
  color: var(--text);
}
.cfg-switch.tone-warn.on:not(.plain) {
  border-color: color-mix(in srgb, var(--state-warning) 45%, var(--border));
  background: color-mix(in srgb, var(--state-warning) 7%, var(--surface-1));
}

/* plain：放进面板自己的卡片里，只是一行文字 + 开关 */
.cfg-switch.plain {
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
}
.cfg-switch.plain:hover:not(:disabled) {
  border-color: transparent;
}
.cfg-switch.plain:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 4px;
  border-radius: 6px;
}
.cfg-switch.plain.tone-warn.on .cfg-switch-label {
  color: var(--state-warning);
}

/* 头部总开关：只有标签和轨道，不占一整行。 */
.cfg-switch.compact {
  width: auto;
  gap: 10px;
  padding: 0 6px 0 12px;
  height: 32px;
  border-radius: 999px;
  background: var(--surface-2);
}
.cfg-switch.compact .cfg-switch-label {
  font-size: var(--fs-sm);
  font-weight: 500;
  color: var(--muted);
  white-space: nowrap;
}
.cfg-switch.compact.on .cfg-switch-label {
  color: var(--text-strong);
}
</style>
