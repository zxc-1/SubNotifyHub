<script setup lang="ts">
// features/crawler/charts/HorizontalBars.vue —— 横向条形图（按板块/来源）

import { computed } from 'vue'

interface Item {
  name: string
  value: number
  color?: string
}

const props = defineProps<{ data: Item[] }>()

const total = computed(() => props.data.reduce((a, b) => a + (b.value || 0), 0))
const max = computed(() => Math.max(1, ...props.data.map((s) => s.value || 0)))

function pct(v: number): number {
  return total.value > 0 ? Math.round((v / total.value) * 100) : 0
}
function widthPct(v: number): number {
  return Math.round((v / max.value) * 100)
}
</script>

<template>
  <div class="hb">
    <div
      v-for="(s, i) in data"
      :key="s.name"
      class="row"
      :class="{ top1: i === 0, dim: s.value === 0 }"
      :title="`${s.name}: ${s.value.toLocaleString('en-US')} (${pct(s.value)}%)`"
    >
      <span class="name">{{ s.name }}</span>
      <span class="bar">
        <span
          class="fill"
          :style="{
            transform: `scaleX(${widthPct(s.value) / 100})`,
            background: s.color || 'var(--accent)',
          }"
        />
      </span>
      <span class="val">{{ s.value.toLocaleString('en-US') }}</span>
      <span class="pct">{{ pct(s.value) }}%</span>
    </div>
  </div>
</template>

<style scoped>
.hb {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.row {
  display: grid;
  grid-template-columns: minmax(80px, 130px) 1fr 60px 40px;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
}
.row.top1 .name {
  color: var(--accent-text);
  font-weight: 600;
}
.row.dim {
  opacity: 0.45;
}
.name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-muted);
}
.bar {
  height: 8px;
  background: var(--surface-2, var(--surface-1));
  border-radius: 4px;
  overflow: hidden;
}
.fill {
  display: block;
  width: 100%;
  height: 100%;
  transform-origin: left center;
  transform: scaleX(0);
  transition: transform 0.25s ease;
}
.val {
  font-variant-numeric: tabular-nums;
  color: var(--text);
  text-align: right;
}
.pct {
  font-size: var(--fs-xs);
  color: var(--text-muted);
  text-align: right;
}
</style>
