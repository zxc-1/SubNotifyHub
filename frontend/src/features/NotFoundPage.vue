<script setup lang="ts">
import PageHeader from '@/components/PageHeader.vue'
import EmptyState from '@/components/EmptyState.vue'
import Button from '@/components/Button.vue'
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<template>
  <div class="not-found">
    <PageHeader title="找不到页面" />
    <EmptyState
      icon="alert"
      title="404 · 路径不存在"
      description="可能链接已过期或被移动。"
    >
      <Button variant="primary" @click="router.push('/dashboard')">回到首页</Button>
    </EmptyState>
  </div>
</template>

<style scoped>
.not-found {
  padding: var(--space-5);
}
</style>
