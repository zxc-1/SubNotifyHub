<script setup lang="ts">
// features/config/components/FieldTune.vue —— 数值设置卡片
// 标题行右侧是当前值的人话读数（强调色），下面是快捷值胶囊 + 自定义输入，或一条带刻度的滑杆。
// strict=true 表示 min/max/integer 和后端 Settings 校验一致：越界时就地提示「保存会失败」。
// 只在服务面板（CfgSection 里）使用；Rapid 面板和弹窗仍用 FieldInput。

import { computed } from 'vue'
import { useConfigStore } from '../store'
import CfgTile from './CfgTile.vue'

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
  // 滑杆模式：只在后端有明确上下限、取值连续的字段上用
  range?: boolean
  scale?: Preset[]
  // 读数的写法；不传时是「值 + 单位」
  format?: (n: number) => string
  hint?: string
  disabled?: boolean
  disabledReadout?: string
  wide?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  unit: '',
  presets: () => [],
  scale: () => [],
  hint: '',
  disabledReadout: '',
})

const store = useConfigStore()

const raw = computed(() => store.current[props.id])
const num = computed<number | null>(() => {
  const v = raw.value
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

const readout = computed(() => {
  if (props.disabled && props.disabledReadout) return props.disabledReadout
  if (num.value == null) return '未设置'
  if (props.format) return props.format(num.value)
  return `${num.value}${props.unit ? ` ${props.unit}` : ''}`
})

const describedBy = computed(() => {
  const ids = [error.value ? `${props.id}__error` : '', props.hint ? `${props.id}__hint` : '']
  return ids.filter(Boolean).join(' ') || undefined
})

// 滑杆填充：0–1；首尾刻度与滑块在 min/max 时的中心对齐（见 CSS --thumb）。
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
  <CfgTile
    :label="label"
    :label-for="id"
    :readout="readout"
    :readout-tone="disabled ? 'muted' : 'accent'"
    :hint="hint"
    :hint-id="`${id}__hint`"
    :wide="wide"
    :disabled="disabled"
  >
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
        :aria-valuetext="readout"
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
    <template v-else>
      <div v-if="presets.length" class="cfg-chips" role="group" :aria-label="`${label}预设`">
        <button
          v-for="p in presets"
          :key="p.value"
          type="button"
          class="cfg-chip"
          :aria-pressed="num === p.value ? 'true' : 'false'"
          :disabled="disabled"
          @click="pick(p)"
        >
          {{ p.label }}
        </button>
      </div>
      <div class="cfg-custom">
        <span v-if="presets.length" class="cfg-custom-label" aria-hidden="true">自定义</span>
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
          <span v-if="unit" class="cfg-numbox-unit" aria-hidden="true">{{ unit }}</span>
        </span>
      </div>
    </template>
    <template v-if="error" #below>
      <span :id="`${id}__error`" class="form-error" role="alert">{{ error }}</span>
    </template>
  </CfgTile>
</template>
