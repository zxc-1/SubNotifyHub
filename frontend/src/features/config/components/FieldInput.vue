<script setup lang="ts">
// features/config/components/FieldInput.vue —— 标准 input 字段（绑 store.current[id]）
// 旧版蓝本：static/admin_config/src/components/fieldInput.js + styles/forms.css

import { computed } from 'vue'
import { useConfigStore } from '../store'

interface Props {
  id: string
  label: string
  hint?: string
  placeholder?: string
  type?: 'text' | 'url' | 'email' | 'tel' | 'number'
  min?: number
  max?: number
  step?: string | number
  required?: boolean
  // 可选：input 左侧前缀 SVG（内层 path，外层 svg 由组件统一渲染）。不传则无图标、布局不变。
  icon?: string
}
const props = withDefaults(defineProps<Props>(), { type: 'text', icon: '' })

const store = useConfigStore()

const value = computed({
  get: () => {
    const v = store.current[props.id]
    if (v == null) return ''
    return String(v)
  },
  set: (v: string) => {
    if (props.type === 'number') {
      const n = v === '' ? null : Number(v)
      store.setField(props.id, n)
    } else {
      store.setField(props.id, v)
    }
  },
})

const inputmode = computed(() => {
  if (props.type === 'tel') return 'tel'
  if (props.type === 'email') return 'email'
  if (props.type === 'url') return 'url'
  if (props.type === 'number') return String(props.step ?? '').includes('.') ? 'decimal' : 'numeric'
  return 'text'
})
</script>

<template>
  <div class="form-group">
    <label class="form-label" :for="id">
      {{ label }}
      <span v-if="required" class="required">*</span>
    </label>
    <div class="field-input-wrap" :class="{ 'has-icon': !!icon }">
      <span v-if="icon" class="field-input-icon" aria-hidden="true">
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          v-html="icon"
        />
      </span>
      <input
        :id="id"
        v-model="value"
        class="form-input"
        :type="type"
        :inputmode="inputmode"
        :placeholder="placeholder"
        :min="min"
        :max="max"
        :step="step"
        autocomplete="off"
        spellcheck="false"
      />
    </div>
    <span v-if="hint" class="form-hint">{{ hint }}</span>
  </div>
</template>

<style scoped>
.field-input-wrap {
  position: relative;
}
.field-input-wrap.has-icon .field-input-icon {
  position: absolute;
  top: 50%;
  left: 12px;
  transform: translateY(-50%);
  display: inline-flex;
  color: var(--faint, #9699a6);
  pointer-events: none;
  transition: color var(--motion-fast, 0.15s) var(--easing, ease);
}
.field-input-wrap.has-icon :deep(.form-input) {
  padding-left: 36px;
}
.field-input-wrap.has-icon:focus-within .field-input-icon {
  color: var(--accent, #7c5cff);
}
</style>
