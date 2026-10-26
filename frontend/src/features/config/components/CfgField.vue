<script setup lang="ts">
// features/config/components/CfgField.vue —— 字段外壳
// 在 CfgSection 里：一张设置卡片（CfgTile），desc 是卡片底部的说明。
// 不在 CfgSection 里：原来的 .form-group 上下排列（Rapid 面板、账号弹窗在用）。
// 插槽：默认 = 控件；below = 控件下方（错误、快捷值、次要操作）。

import { useTileLayout } from '../layout'
import CfgTile from './CfgTile.vue'

interface Props {
  label: string
  labelFor?: string
  labelId?: string
  desc?: string
  descId?: string
  required?: boolean
  wide?: boolean
  disabled?: boolean
  badge?: string
  badgeTone?: 'ok' | 'warn' | 'err' | 'idle' | 'accent'
  readout?: string
  readoutTone?: 'accent' | 'muted' | 'ok' | 'warn' | 'err'
}
withDefaults(defineProps<Props>(), { desc: '', badge: '', badgeTone: 'idle', readout: '' })

const tile = useTileLayout()
</script>

<template>
  <CfgTile
    v-if="tile"
    :label="label"
    :label-for="labelFor"
    :label-id="labelId"
    :required="required"
    :hint="desc"
    :hint-id="descId"
    :wide="wide"
    :disabled="disabled"
    :badge="badge"
    :badge-tone="badgeTone"
    :readout="readout"
    :readout-tone="readoutTone"
  >
    <slot />
    <template #below><slot name="below" /></template>
  </CfgTile>
  <div v-else class="form-group" :class="{ 'is-disabled': disabled }">
    <component :is="labelFor ? 'label' : 'span'" :id="labelId" class="form-label" :for="labelFor">
      {{ label }}<span v-if="required" class="required">*</span>
    </component>
    <slot />
    <slot name="below" />
    <span v-if="desc" :id="descId" class="form-hint">{{ desc }}</span>
  </div>
</template>
