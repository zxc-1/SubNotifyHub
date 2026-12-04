<script setup lang="ts">
// features/config/components/FieldTune.vue —— 数值字段：标签行右侧是当前值的人话写法，下面是快捷值 + 输入框
// range=true 时换成一条带刻度的滑杆：只在后端有明确上下限、取值连续的字段上用。
// strict=true 表示 min/max/integer 和后端 Settings 校验一致：越界时就地提示「保存会失败」。
// compact=true 用在面板自己的窄卡片里：不显示快捷值，只有一个带单位的小输入框。

import { computed } from 'vue'
import { useConfigStore } from '../store'

interface Preset {
  value: number
  label: string
}

interface Props {
  id: string
  label: string
  unit?: string
  min?: number
  max?: number
  step?: number
  integer?: boolean
  strict?: boolean
  presets?: Preset[]
  range?: boolean
  scale?: Preset[]
  // 当前值的写法；不传时是「值 + 单位」
  format?: (n: number) => string
  hint?: string
  disabled?: boolean
  disabledText?: string
  compact?: boolean
  wide?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  unit: '',
  presets: () => [],
  scale: () => [],
  hint: '',
  disabledText: '',
})

const store = useConfigStore()

const num = computed<number | null>(() => {
  const v = store.current[props.id]
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
})

const error = computed(() => {
  if (!props.strict || num.value == null) return ''
  const n = num.value
  if (props.integer && !Number.isInteger(n)) return '只能填整数，保存会失败'
  if (props.min != null && n < props.min) return `不能小于 ${props.min}，保存会失败`
  if (props.max != null && n > props.max) return `不能大于 ${props.max}，保存会失败`
  return ''
})
// strict 的越界保存时会被后端拒绝，登记到 store：改过的值还有错时不让保存
store.registerFieldCheck({ ids: [props.id], label: props.label, error: () => error.value })

const valueText = computed(() => {
  if (props.disabled && props.disabledText) return props.disabledText
  if (num.value == null) return '未设置'
  if (props.format) return props.format(num.value)
  return `${num.value}${props.unit ? ` ${props.unit}` : ''}`
})

const describedBy = computed(() => {
  const ids = [error.value ? `${props.id}__error` : '', props.hint ? `${props.id}__hint` : '']
  return ids.filter(Boolean).join(' ') || undefined
})

const lo = computed(() => props.min ?? 0)
const hi = computed(() => props.max ?? 100)
const fill = computed(() => {
  const n = num.value ?? lo.value
  const span = hi.value - lo.value
  return span > 0 ? Math.min(1, Math.max(0, (n - lo.value) / span)) : 0
})
function tickPos(v: number): string {
  const span = hi.value - lo.value
  return String(span > 0 ? (v - lo.value) / span : 0)
}

function setNumber(text: string): void {
  // 输入过程中清空时写 null（显示为空），不当成 0。
  store.setField(props.id, text === '' ? null : Number(text))
}

function pick(p: Preset): void {
  if (props.disabled) return
  store.setField(props.id, p.value)
}
</script>

<template>
  <div class="form-group cfg-tune" :class="{ 'is-disabled': disabled, compact, 'cfg-span': wide }">
    <div class="cfg-field-head">
      <label class="form-label" :for="id">{{ label }}</label>
      <span v-if="!compact" class="cfg-tune-value" :class="{ muted: disabled || num == null }">{{
        valueText
      }}</span>
    </div>
    <template v-if="range">
      <input
        :id="id"
        class="cfg-range"
        type="range"
        :min="min"
        :max="max"
        :step="step ?? (integer ? 1 : undefined)"
        :value="num ?? lo"
        :style="{ '--fill': String(fill) }"
        :disabled="disabled"
        :aria-valuetext="valueText"
        :aria-describedby="describedBy"
        @input="setNumber(($event.target as HTMLInputElement).value)"
      />
      <div v-if="scale.length" class="cfg-range-scale" aria-hidden="true">
        <span
          v-for="t in scale"
          :key="t.value"
          :class="{ 'is-current': num === t.value }"
          :style="{ '--at': tickPos(t.value) }"
          >{{ t.label }}</span
        >
      </div>
    </template>
    <div v-else class="cfg-tune-row">
      <button
        v-for="p in compact ? [] : presets"
        :key="p.value"
        type="button"
        class="cfg-chip"
        :aria-pressed="num === p.value ? 'true' : 'false'"
        :disabled="disabled"
        @click="pick(p)"
      >
        {{ p.label }}
      </button>
      <span class="cfg-numbox" :class="{ invalid: !!error }">
        <input
          :id="id"
          type="number"
          :inputmode="integer ? 'numeric' : 'decimal'"
          :min="min"
          :max="max"
          :step="step ?? (integer ? 1 : 'any')"
          :value="num ?? ''"
          :disabled="disabled"
          :aria-invalid="error ? 'true' : undefined"
          :aria-describedby="describedBy"
          autocomplete="off"
          @input="setNumber(($event.target as HTMLInputElement).value)"
        />
        <!-- 窄卡片里没有单位也占一格，几个数值框的宽度才对得齐 -->
        <span v-if="unit || compact" class="cfg-numbox-unit" aria-hidden="true">{{ unit }}</span>
      </span>
    </div>
    <span v-if="error" :id="`${id}__error`" class="form-error" role="alert">{{ error }}</span>
    <span v-if="hint" :id="`${id}__hint`" class="form-hint">{{ hint }}</span>
  </div>
</template>
