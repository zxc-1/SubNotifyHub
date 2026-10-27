<script setup lang="ts">
// features/config/components/CfgField.vue —— 字段外壳：标签行 → 控件 → 说明
// 标签行右侧可以放徽标（badge）或一个次要操作（aside 插槽，例如密钥的「清除」）。
// 没有徽标和次要操作时就是原来的 .form-group 上下排列（Rapid 面板、账号弹窗在用）。

interface Props {
  label: string
  labelFor?: string
  labelId?: string
  desc?: string
  descId?: string
  required?: boolean
  disabled?: boolean
  badge?: string
  badgeTone?: 'ok' | 'warn' | 'err' | 'idle' | 'accent' | 'strong'
}
withDefaults(defineProps<Props>(), { desc: '', badge: '', badgeTone: 'idle' })
</script>

<template>
  <div class="form-group" :class="{ 'is-disabled': disabled }">
    <div v-if="badge || $slots.aside" class="cfg-field-head">
      <component :is="labelFor ? 'label' : 'span'" :id="labelId" class="form-label" :for="labelFor">
        {{ label }}<span v-if="required" class="required">*</span>
      </component>
      <span v-if="badge" class="cfg-badge" :data-tone="badgeTone">{{ badge }}</span>
      <slot name="aside" />
    </div>
    <component
      :is="labelFor ? 'label' : 'span'"
      v-else
      :id="labelId"
      class="form-label"
      :for="labelFor"
    >
      {{ label }}<span v-if="required" class="required">*</span>
    </component>
    <slot />
    <slot name="below" />
    <span v-if="desc" :id="descId" class="form-hint">{{ desc }}</span>
  </div>
</template>
