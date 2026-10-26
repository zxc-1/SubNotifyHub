<script setup lang="ts">
// features/config/components/FieldSwitch.vue —— 布尔字段的开关行
// 整行是一个 role="switch" 按钮：标题作为可访问名，说明作为可访问描述。
// tone="warn" 用于放宽安全限制的开关（开启时整行用警示色）；compact 用于面板头部的总开关。

import { computed } from 'vue'
import { useConfigStore } from '../store'

interface Props {
  id: string
  label: string
  desc?: string
  tone?: 'default' | 'warn'
  compact?: boolean
  disabled?: boolean
  // 字段缺失时按什么显示：和后端 Settings 默认值一致（例如 FORWARD_BRIDGE_ENABLED 默认 True）
  fallback?: boolean
}
const props = withDefaults(defineProps<Props>(), { desc: '', tone: 'default', fallback: false })

const store = useConfigStore()

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

const on = computed<boolean>(() => {
  const v = store.current[props.id]
  if (v == null || v === '') return props.fallback
  return truthy(v)
})

function toggle(): void {
  if (props.disabled) return
  store.setField(props.id, !on.value)
}
</script>

<template>
  <button
    type="button"
    role="switch"
    class="cfg-switch"
    :class="{ on, compact, 'tone-warn': tone === 'warn' }"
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
    <span class="cfg-switch-track" aria-hidden="true"><span class="cfg-switch-knob" /></span>
  </button>
</template>

<style scoped>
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
.cfg-switch-track {
  position: relative;
  flex: 0 0 36px;
  width: 36px;
  height: 20px;
  border-radius: 999px;
  background: var(--border-strong);
  transition: background-color var(--motion-fast) var(--easing);
}
.cfg-switch-knob {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.3);
  transition: transform var(--motion-fast) var(--easing);
}
.cfg-switch.on .cfg-switch-track {
  background: var(--accent);
}
.cfg-switch.on .cfg-switch-knob {
  transform: translateX(16px);
}
.cfg-switch.tone-warn.on {
  border-color: color-mix(in srgb, var(--state-warning) 45%, var(--border));
  background: color-mix(in srgb, var(--state-warning) 7%, var(--surface-1));
}
.cfg-switch.tone-warn.on .cfg-switch-track {
  background: var(--state-warning);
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
  color: var(--muted);
  white-space: nowrap;
}
.cfg-switch.compact.on .cfg-switch-label {
  color: var(--text-strong);
}
</style>
