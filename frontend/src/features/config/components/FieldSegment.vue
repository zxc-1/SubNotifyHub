<script setup lang="ts">
// features/config/components/FieldSegment.vue —— 下拉/分段选择字段
// 旧版蓝本：static/admin_config/src/components/fieldSegment.js (select) + styles/forms.css .segment / .segment-item

import { computed } from 'vue'
import { useConfigStore } from '../store'

interface Option {
  value: string
  label: string
}
interface Props {
  id: string
  label: string
  options: Option[]
  hint?: string
  variant?: 'select' | 'segment'
}
const props = withDefaults(defineProps<Props>(), { variant: 'select' })

const store = useConfigStore()

const value = computed({
  get: () => {
    const v = store.current[props.id]
    return v == null ? '' : String(v)
  },
  set: (v: string) => store.setField(props.id, v),
})
</script>

<template>
  <div class="form-group">
    <label class="form-label" :for="id">{{ label }}</label>
    <select v-if="variant === 'select'" :id="id" v-model="value" class="form-select">
      <option v-for="o in options" :key="o.value" :value="o.value">{{ o.label }}</option>
    </select>
    <div v-else class="segment" role="tablist">
      <button
        v-for="o in options"
        :key="o.value"
        type="button"
        class="segment-item"
        :class="{ active: o.value === value }"
        :aria-selected="o.value === value"
        @click="value = o.value"
      >
        {{ o.label }}
      </button>
    </div>
    <span v-if="hint" class="form-hint">{{ hint }}</span>
  </div>
</template>

<style scoped>
/* 分段选择项私有样式（从 config.css 迁入，去 .legacy-page-config 前缀）。
   :focus-visible 仍在 config.css 全局共享 a11y 逗号组。 */
.segment-item {
  padding: 8px 14px;
  border-radius: 7px;
  font-size: var(--fs-sm);
  font-weight: 500;
  color: var(--muted);
  cursor: pointer;
  position: relative;
  transition: all var(--motion-fast) var(--easing);
} /* 命中区扩展到 44px 高 */
.segment-item::before {
  content: '';
  position: absolute;
  inset: -8px 0;
  border-radius: inherit;
}
.segment-item:hover {
  color: var(--text);
}
.segment-item.active {
  background: var(--surface-1);
  color: var(--text-strong);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.25);
}
</style>
