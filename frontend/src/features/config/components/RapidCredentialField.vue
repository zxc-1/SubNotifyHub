<script setup lang="ts">
// features/config/components/RapidCredentialField.vue —— 来源凭据单字段（只写入：输入框永远从空开始）
// 密钥类字段默认隐藏，可逐个显隐；不提供复制（值不回显，复制没有意义）。

import { ref } from 'vue'
import Icon from '@/components/Icon.vue'

defineProps<{
  inputId: string
  name: string
  label: string
  secret: boolean
  placeholder: string
  modelValue: string
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const revealed = ref(false)

function onInput(event: Event): void {
  emit('update:modelValue', (event.target as HTMLInputElement).value)
}
</script>

<template>
  <div class="rapid-cred-field">
    <label class="rapid-cred-label" :for="inputId">{{ label }}</label>
    <div class="rapid-cred-box" :class="{ 'has-toggle': secret }">
      <input
        :id="inputId"
        :name="name"
        class="rapid-cred-input"
        :type="secret && !revealed ? 'password' : 'text'"
        :value="modelValue"
        :placeholder="placeholder"
        autocomplete="off"
        autocapitalize="off"
        spellcheck="false"
        @input="onInput"
      />
      <button
        v-if="secret"
        type="button"
        class="rapid-cred-reveal"
        :data-action="`reveal-${name}`"
        :aria-label="`显示${label}`"
        :aria-pressed="revealed ? 'true' : 'false'"
        @click="revealed = !revealed"
      >
        <Icon :name="revealed ? 'eye-off' : 'eye'" :size="15" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.rapid-cred-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.rapid-cred-label {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text-strong);
}
.rapid-cred-box {
  position: relative;
}
.rapid-cred-input {
  width: 100%;
  height: 40px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  font-size: var(--fs-base);
  transition:
    border-color var(--motion-fast) var(--easing),
    box-shadow var(--motion-fast) var(--easing);
}
.rapid-cred-box.has-toggle .rapid-cred-input {
  padding-right: 42px;
}
.rapid-cred-input::placeholder {
  color: var(--text-faint);
}
.rapid-cred-input:hover {
  border-color: var(--border-strong);
}
.rapid-cred-input:focus {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
}
.rapid-cred-input:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.rapid-cred-reveal {
  position: absolute;
  top: 50%;
  right: 6px;
  width: 30px;
  height: 30px;
  transform: translateY(-50%);
  display: inline-grid;
  place-items: center;
  border-radius: 8px;
  color: var(--text-faint);
  transition:
    color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
/* 命中区扩到 44px，视觉尺寸不变 */
.rapid-cred-reveal::before {
  content: '';
  position: absolute;
  inset: -7px;
}
.rapid-cred-reveal:hover,
.rapid-cred-reveal[aria-pressed='true'] {
  color: var(--text);
  background: var(--surface-3);
}
.rapid-cred-reveal:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
</style>
