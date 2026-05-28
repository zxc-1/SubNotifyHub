<script setup lang="ts">
// components/PageHeader.vue —— 页面级标题区
defineProps<{
  title: string
  subtitle?: string
}>()
</script>

<template>
  <header class="page-header">
    <div class="page-header-text">
      <h1 class="page-title">{{ title }}</h1>
      <p v-if="subtitle" class="page-subtitle">{{ subtitle }}</p>
      <div v-if="$slots.meta" class="page-meta-row">
        <slot name="meta" />
      </div>
    </div>
    <div v-if="$slots.actions" class="page-header-actions">
      <slot name="actions" />
    </div>
  </header>
</template>

<style scoped>
.page-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-5) 0;
  flex-wrap: wrap;
}
.page-title {
  font-size: 28px;
  font-weight: 700;
  letter-spacing: -0.01em;
  background: linear-gradient(135deg, var(--text-strong), var(--text-muted));
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.page-subtitle {
  margin-top: var(--space-1);
  color: var(--text-muted);
  font-size: var(--fs-md);
}
.page-meta-row {
  margin-top: var(--space-3);
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  font-size: var(--fs-sm);
  color: var(--text-muted);
}
.page-header-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
</style>
