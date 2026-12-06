<script setup lang="ts">
// features/subscriptions/settings/components/SettingsBlock.vue —— 订阅设置的一个分区
// 标题、一句说明、这一块的错；左边目录点了滚到这里（id 是 ss-<分区>）。
// 里面一行一项：<div class="ss-row"><span class="ss-label">…</span><div class="ss-control">…</div></div>。
defineProps<{ section: string; title: string; hint?: string; error?: string }>()
</script>

<template>
  <section
    :id="`ss-${section}`"
    class="ss-block m-card"
    :class="{ 'has-error': !!error }"
    :data-section="section"
    :aria-labelledby="`ss-${section}-title`"
    tabindex="-1"
  >
    <header class="ss-block-head">
      <h3 :id="`ss-${section}-title`" class="ss-block-title">{{ title }}</h3>
      <p v-if="hint" class="ss-block-hint">{{ hint }}</p>
    </header>
    <p v-if="error" class="ss-block-error" role="alert" data-test="section-error">{{ error }}</p>
    <div class="ss-block-body">
      <slot />
    </div>
  </section>
</template>

<style scoped>
.ss-block {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px 20px 20px;
  scroll-margin-top: 84px;
}
.ss-block:focus {
  outline: none;
}
.ss-block.has-error {
  border-color: color-mix(in srgb, var(--state-error) 45%, var(--m-line));
}
.ss-block-head {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.ss-block-title {
  margin: 0;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.ss-block-hint {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ss-block-error {
  margin: 0;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 8%, transparent);
}
.ss-block-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.ss-block-body :deep(.ss-row) {
  display: grid;
  grid-template-columns: 168px minmax(0, 1fr);
  align-items: start;
  gap: 8px 16px;
}
.ss-block-body :deep(.ss-label) {
  padding-top: 7px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ss-block-body :deep(.ss-control) {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
/* 分段按钮按内容宽，不跟着撑满一行 */
.ss-block-body :deep(.ss-control > .m-seg) {
  align-self: flex-start;
}
.ss-block-body :deep(.ss-note) {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ss-block-body :deep(.ss-note.is-warn) {
  color: var(--state-warning);
}
.ss-block-body :deep(.ss-inline) {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}
.ss-block-body :deep(.ss-switch) {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.ss-block-body :deep(.ss-num) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
/* 放得下「按全局（100）」这样的占位 */
.ss-block-body :deep(.ss-num input) {
  width: 9em;
}
@media (max-width: 768px) {
  .ss-block {
    padding: 16px;
  }
  .ss-block-body :deep(.ss-row) {
    grid-template-columns: minmax(0, 1fr);
    gap: 6px;
  }
  .ss-block-body :deep(.ss-label) {
    padding-top: 0;
  }
}
</style>
