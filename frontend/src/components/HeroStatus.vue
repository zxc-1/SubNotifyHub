<script setup lang="ts">
// components/HeroStatus.vue —— 业务 hero 区指标 chip
defineProps<{
  label: string
  value: string | number
  trend?: 'up' | 'down' | 'flat'
  tone?: 'default' | 'success' | 'warning' | 'error'
}>()
</script>

<template>
  <span class="hero-metric" :class="tone ? `tone-${tone}` : ''">
    <b>{{ value }}</b>
    <span>{{ label }}</span>
    <span v-if="trend" class="trend" :class="`trend-${trend}`" aria-hidden="true">
      {{ trend === 'up' ? '↑' : trend === 'down' ? '↓' : '·' }}
    </span>
  </span>
</template>

<style scoped>
.hero-metric {
  display: inline-flex;
  align-items: baseline;
  gap: var(--space-2);
  font-size: var(--fs-sm);
  color: var(--text-muted);
}
.hero-metric b {
  font-size: 22px;
  font-weight: 600;
  color: var(--text-strong);
  letter-spacing: -0.01em;
}
.tone-success b {
  color: var(--state-success);
}
.tone-warning b {
  color: var(--state-warning);
}
.tone-error b {
  color: var(--state-error);
}
.trend {
  font-size: var(--fs-xs);
}
.trend-up {
  color: var(--state-success);
}
.trend-down {
  color: var(--state-error);
}
</style>
