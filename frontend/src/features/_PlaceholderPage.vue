<script setup lang="ts">
// features/_PlaceholderPage.vue —— P1 期间各 feature 共用的占位
import PageHeader from '@/components/PageHeader.vue'
import EmptyState from '@/components/EmptyState.vue'

defineProps<{
  title: string
  subtitle?: string
}>()
</script>

<template>
  <div class="placeholder-page">
    <PageHeader :title="title" :subtitle="subtitle" />
    <EmptyState
      title="此页面将在后续 PR 中迁移到 SPA"
      description="P1 阶段仅完成核心框架与共享层；P3–P8 会逐步把现有 admin 子页内容搬过来。"
    />
  </div>
</template>

<style scoped>
.placeholder-page {
  padding: var(--space-5);
}
</style>
