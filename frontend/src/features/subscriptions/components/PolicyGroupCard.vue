<script setup lang="ts">
// features/subscriptions/components/PolicyGroupCard.vue —— 策略分组的外框：标题、三态开关、默认值说明、编辑器
// 跟随默认时写一句默认是什么；选了自定义（或分组自己定义的「开 / 关」）才露出编辑器插槽。
import TriState, { type TriValue } from '@/features/media/components/TriState.vue'

withDefaults(
  defineProps<{
    title: string
    section: string
    mode: TriValue
    summary: string
    hint?: string
    error?: string
    disabled?: boolean
    defaultLabel?: string
    customLabel?: string
    offLabel?: string
  }>(),
  {
    hint: undefined,
    error: undefined,
    disabled: false,
    defaultLabel: '跟随默认',
    customLabel: '自定义',
    offLabel: undefined,
  },
)
const emit = defineEmits<{ mode: [mode: TriValue] }>()
</script>

<template>
  <section class="pgc" :class="{ 'is-invalid': error }" :data-section="section">
    <header class="pgc-head">
      <div class="pgc-titles">
        <h4 class="pgc-title">{{ title }}</h4>
        <p v-if="hint" class="pgc-hint">{{ hint }}</p>
      </div>
      <TriState
        :model-value="mode"
        :label="title"
        :default-label="defaultLabel"
        :custom-label="customLabel"
        :off-label="offLabel"
        :disabled="disabled"
        @update:model-value="emit('mode', $event)"
      />
    </header>
    <p v-if="mode === 'default'" class="pgc-summary" data-test="summary">默认：{{ summary }}</p>
    <div v-else-if="$slots.default" class="pgc-body">
      <slot />
    </div>
    <p v-if="error" class="pgc-error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.pgc {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border-radius: var(--radius-md);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
}
.pgc.is-invalid {
  border-color: color-mix(in srgb, var(--state-error) 55%, var(--m-line));
}
.pgc-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
}
.pgc-titles {
  min-width: 0;
}
.pgc-title {
  margin: 0;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.pgc-hint,
.pgc-summary {
  margin: 2px 0 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.pgc-summary {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.pgc-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pgc-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
</style>
