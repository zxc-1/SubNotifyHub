<script setup lang="ts">
// features/config/components/FieldSecret.vue —— 密码字段：显隐切换 + 复制
// 旧版蓝本：static/admin_config/src/components/fieldSecret.js + styles/forms.css .field-secret
// 区块：.form-group > .form-label + .field-secret(input.form-input + .field-secret-actions(2 button)) + .form-hint

import { computed, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import { useToast } from '@/composables/useToast'
import { useConfigStore } from '../store'

interface Props {
  id: string
  label: string
  hint?: string
  placeholder?: string
  allowCopy?: boolean
  standalone?: boolean
  modelValue?: string
}
const props = withDefaults(defineProps<Props>(), { allowCopy: true, standalone: false })
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const store = useConfigStore()
const toast = useToast()

const reveal = ref(false)

const value = computed({
  get: () => {
    if (props.standalone) return props.modelValue ?? ''
    const v = store.current[props.id]
    return v == null ? '' : String(v)
  },
  set: (v: string) => {
    if (props.standalone) emit('update:modelValue', v)
    else store.setField(props.id, v)
  },
})

async function onCopy(): Promise<void> {
  try {
    await navigator.clipboard.writeText(value.value || '')
    toast.info('已复制到剪贴板')
  } catch {
    toast.error('复制失败：浏览器拒绝访问剪贴板')
  }
}
</script>

<template>
  <div class="form-group">
    <label class="form-label" :for="id">{{ label }}</label>
    <div class="field-secret">
      <input
        :id="id"
        v-model="value"
        :type="reveal ? 'text' : 'password'"
        class="form-input"
        :placeholder="placeholder"
        autocomplete="off"
        autocapitalize="off"
        spellcheck="false"
      />
      <div class="field-secret-actions">
        <button
          type="button"
          data-action="toggle-secret"
          :data-target="id"
          :title="reveal ? '隐藏' : '显示'"
          :aria-label="reveal ? '隐藏' : '显示'"
          @click="reveal = !reveal"
        >
          <Icon :name="reveal ? 'eye-off' : 'eye'" :size="14" />
        </button>
        <button
          v-if="allowCopy"
          type="button"
          data-action="copy-secret"
          :data-target="id"
          title="复制"
          aria-label="复制"
          @click="onCopy"
        >
          <Icon name="copy" :size="14" />
        </button>
      </div>
    </div>
    <span v-if="hint" class="form-hint">{{ hint }}</span>
  </div>
</template>

<style scoped>
/* 密钥字段（显隐/复制按钮）私有样式（从 config.css 迁入，去 .legacy-page-config 前缀）。
   .form-input 基样仍由 shared-base/config.css 全局提供，此处仅 .field-secret 内的定位覆盖。
   button:focus-visible 仍在 config.css 全局共享 a11y 逗号组。 */
.field-secret {
  position: relative;
}
.field-secret .form-input {
  padding-right: 76px;
}
.field-secret-actions {
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  display: flex;
  gap: 2px;
}
.field-secret-actions button {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  color: var(--muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  position: relative;
  transition: all var(--motion-fast) var(--easing);
} /* 命中区扩展到 44×44 */
.field-secret-actions button::before {
  content: '';
  position: absolute;
  inset: -8px;
  border-radius: inherit;
}
.field-secret-actions button:hover {
  background: var(--surface-1);
  color: var(--text);
}
.field-secret-actions svg {
  width: 14px;
  height: 14px;
}
</style>
