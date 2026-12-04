<script setup lang="ts">
// features/config/components/FieldInput.vue —— 标准 input 字段（绑 store.current[id]）
// 旧版蓝本：static/admin_config/src/components/fieldInput.js + styles/forms.css
// 可选：suffix（单位）、presets（快捷值）、integer（只收整数）。
// strict=true 表示 min/max/integer 和后端 Settings 校验一致：越界时就地提示「保存会失败」。
// 排版交给 CfgField：标签 → 输入框 → 说明；wide 表示在两列表单里占满一行。

import { computed } from 'vue'
import { useConfigStore } from '../store'
import CfgField from './CfgField.vue'

interface Preset {
  value: number | string
  label?: string
}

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
  suffix?: string
  presets?: Preset[]
  integer?: boolean
  strict?: boolean
  disabled?: boolean
  // 面板自己的校验（例如 Cron），优先于内建的数值校验。传函数、不传算好的结果：
  // 面板关掉后登记的校验还在用，那时 props 不再更新，只能拿 store 里现在的值重新算。
  validate?: (value: unknown) => string
  wide?: boolean
  mono?: boolean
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
  if (props.type === 'number') {
    return !props.integer && String(props.step ?? '').includes('.') ? 'decimal' : 'numeric'
  }
  return 'text'
})

const numberError = computed<string>(() => {
  if (props.type !== 'number' || !props.strict) return ''
  const raw = store.current[props.id]
  if (raw == null || raw === '') return ''
  const n = Number(raw)
  if (!Number.isFinite(n)) return '请输入数字'
  if (props.integer && !Number.isInteger(n)) return '只能填整数，保存会失败'
  if (props.min != null && n < props.min) return `不能小于 ${props.min}，保存会失败`
  if (props.max != null && n > props.max) return `不能大于 ${props.max}，保存会失败`
  return ''
})

// props.validate 本身不会变，变的是 store 里的值：面板关掉之后这里照样按现在的值算
const validate = props.validate
const errorText = computed(() => validate?.(store.current[props.id]) || numberError.value)
// 这里显示的错误保存时都会被后端拒绝，登记到 store：改过的值还有错时不让保存
store.registerFieldCheck({ ids: [props.id], label: props.label, error: () => errorText.value })
// 出错时只显示错误，不同时显示说明。
const hintShown = computed(() => !!props.hint && !errorText.value)
const describedBy = computed(() => {
  const ids = [
    errorText.value ? `${props.id}__error` : '',
    hintShown.value ? `${props.id}__hint` : '',
  ]
  return ids.filter(Boolean).join(' ') || undefined
})

function isPresetActive(p: Preset): boolean {
  return String(store.current[props.id] ?? '') === String(p.value)
}

function applyPreset(p: Preset): void {
  if (props.disabled) return
  store.setField(props.id, p.value)
}
</script>

<template>
  <CfgField
    :label="label"
    :label-for="id"
    :required="required"
    :desc="hintShown ? hint : ''"
    :desc-id="`${id}__hint`"
    :class="{ 'cfg-span': wide }"
    :disabled="disabled"
  >
    <div class="field-input-wrap" :class="{ 'has-icon': !!icon, 'has-suffix': !!suffix }">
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
        :class="{ 'input-error': !!errorText, mono }"
        :type="type"
        :inputmode="inputmode"
        :placeholder="placeholder"
        :min="min"
        :max="max"
        :step="step ?? (integer ? 1 : undefined)"
        :disabled="disabled"
        :aria-invalid="errorText ? 'true' : undefined"
        :aria-describedby="describedBy"
        autocomplete="off"
        spellcheck="false"
      />
      <span v-if="suffix" class="field-input-suffix" aria-hidden="true">{{ suffix }}</span>
    </div>
    <template #below>
      <slot name="below" />
      <div v-if="presets?.length" class="field-input-presets">
        <button
          v-for="p in presets"
          :key="String(p.value)"
          type="button"
          class="field-input-preset"
          :class="{ active: isPresetActive(p) }"
          :aria-pressed="isPresetActive(p)"
          :disabled="disabled"
          @click="applyPreset(p)"
        >
          {{ p.label ?? p.value }}
        </button>
      </div>
      <span v-if="errorText" :id="`${id}__error`" class="form-error" role="alert">{{
        errorText
      }}</span>
    </template>
  </CfgField>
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
.field-input-wrap.has-suffix :deep(.form-input) {
  padding-right: 44px;
  appearance: textfield;
  -moz-appearance: textfield;
}
.field-input-wrap.has-suffix :deep(.form-input)::-webkit-outer-spin-button,
.field-input-wrap.has-suffix :deep(.form-input)::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
.form-input.mono {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
}
.field-input-suffix {
  position: absolute;
  top: 50%;
  right: 12px;
  transform: translateY(-50%);
  font-size: var(--fs-sm);
  color: var(--faint);
  pointer-events: none;
}
.field-input-presets {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.field-input-preset {
  height: 24px;
  padding: 0 9px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: transparent;
  font-size: var(--fs-xs);
  color: var(--muted);
  cursor: pointer;
  transition:
    color var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing);
}
.field-input-preset:hover:not(:disabled) {
  color: var(--text);
  border-color: var(--border-strong);
}
.field-input-preset.active {
  color: var(--text-strong);
  border-color: var(--border-strong);
  background: var(--surface-3);
}
.form-input:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
