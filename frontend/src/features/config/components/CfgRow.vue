<script setup lang="ts">
// features/config/components/CfgRow.vue —— 一行设置
// 在 CfgGroup 里：左边标签和一句说明，右边控件（size 决定控件列宽）；窄卡片里改成上下排列。
// 不在 CfgGroup 里：退回原来的 .form-group 上下排列（Rapid 面板、账号弹窗在用）。
// 插槽：默认 = 控件；below = 控件下方（错误、快捷值、次要操作）；after = 整行宽的提醒。

import { useRowLayout } from '../layout'

interface Props {
  label: string
  labelFor?: string
  labelId?: string
  desc?: string
  descId?: string
  required?: boolean
  size?: 'sm' | 'md' | 'lg' | 'xl' | 'auto'
  stacked?: boolean
  disabled?: boolean
}
withDefaults(defineProps<Props>(), { size: 'lg' })

const row = useRowLayout()
</script>

<template>
  <div v-if="row" class="cfg-row" :class="[`size-${size}`, { stacked, disabled }]">
    <div class="cfg-row-text">
      <component
        :is="labelFor ? 'label' : 'span'"
        :id="labelId"
        class="cfg-row-label"
        :for="labelFor"
      >
        {{ label }}<span v-if="required" class="required" aria-hidden="true">*</span>
        <slot name="label-extra" />
      </component>
      <p v-if="desc || $slots.desc" :id="descId" class="cfg-row-desc">
        <slot name="desc">{{ desc }}</slot>
      </p>
    </div>
    <div class="cfg-row-control">
      <slot />
      <slot name="below" />
    </div>
    <div v-if="$slots.after" class="cfg-row-after"><slot name="after" /></div>
  </div>
  <div v-else class="form-group" :class="{ 'is-disabled': disabled }">
    <component :is="labelFor ? 'label' : 'span'" :id="labelId" class="form-label" :for="labelFor">
      {{ label }}<span v-if="required" class="required">*</span>
      <slot name="label-extra" />
    </component>
    <slot />
    <slot name="below" />
    <span v-if="desc || $slots.desc" :id="descId" class="form-hint">
      <slot name="desc">{{ desc }}</slot>
    </span>
    <slot name="after" />
  </div>
</template>
