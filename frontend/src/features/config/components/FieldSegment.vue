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
    <select
      v-if="variant === 'select'"
      :id="id"
      v-model="value"
      class="form-select"
    >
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
