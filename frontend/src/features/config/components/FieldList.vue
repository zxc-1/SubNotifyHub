<script setup lang="ts">
// features/config/components/FieldList.vue —— 列表字段（逗号分隔字符串 ↔ 数组）
// 旧版蓝本：static/admin_config/src/components/fieldList.js fieldList + styles/forms.css

import { computed } from 'vue'
import { useConfigStore } from '../store'
import { joinList, parseList } from '../utils'

interface Props {
  id: string
  label: string
  hint?: string
  placeholder?: string
}
const props = withDefaults(defineProps<Props>(), { placeholder: '逗号分隔' })

const store = useConfigStore()

const value = computed({
  get: () => {
    const v = store.current[props.id]
    if (Array.isArray(v)) return joinList(v as string[])
    return v == null ? '' : String(v)
  },
  set: (v: string) => store.setField(props.id, parseList(v)),
})
</script>

<template>
  <div class="form-group">
    <label class="form-label" :for="id">{{ label }}</label>
    <input
      :id="id"
      v-model="value"
      type="text"
      class="form-input"
      :placeholder="placeholder"
    />
    <span v-if="hint" class="form-hint">{{ hint }}</span>
  </div>
</template>
