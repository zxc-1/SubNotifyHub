<script setup lang="ts">
// features/config/components/FieldCheckbox.vue —— 复选框字段
// 旧版蓝本：static/admin_config/src/components/fieldList.js fieldCheckbox + styles/forms.css .form-check

import { useConfigStore } from '../store'

interface Props {
  id: string
  label: string
  hint?: string
}
defineProps<Props>()

const store = useConfigStore()
</script>

<template>
  <label class="form-check">
    <input
      :id="id"
      type="checkbox"
      :checked="!!store.current[id]"
      @change="store.setField(id, ($event.target as HTMLInputElement).checked)"
    />
    <span>{{ label }}</span>
  </label>
  <span v-if="hint" class="form-hint" style="margin-left: 24px;">{{ hint }}</span>
</template>
