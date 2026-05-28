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
}
const props = withDefaults(defineProps<Props>(), { type: 'text' })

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
    <span v-if="hint" class="form-hint">{{ hint }}</span>
  </div>
</template>
