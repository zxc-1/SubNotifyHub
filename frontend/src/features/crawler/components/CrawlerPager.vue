<script setup lang="ts">
// features/crawler/components/CrawlerPager.vue —— 海报墙与任务卡片墙共用的分页条（圆形页码 + 当前页反白）

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import { paginate } from '../utils'

const props = defineProps<{ page: number; totalPages: number }>()
const emit = defineEmits<{ go: [page: number] }>()

const pageList = computed<Array<number | '…'>>(() => paginate(props.page, props.totalPages))
</script>

<template>
  <nav class="crawler-pager" aria-label="分页">
    <button class="pg" type="button" :disabled="page <= 1" aria-label="上一页" @click="emit('go', page - 1)">
      <Icon name="chevronLeft" :size="15" />
    </button>
    <template v-for="(p, i) in pageList" :key="i">
      <button
        v-if="p !== '…'"
        class="pg"
        type="button"
        :class="{ on: p === page }"
        :aria-current="p === page ? 'page' : undefined"
        @click="emit('go', p)"
      >
        {{ p }}
      </button>
      <span v-else class="pg-gap" aria-hidden="true">…</span>
    </template>
    <button class="pg" type="button" :disabled="page >= totalPages" aria-label="下一页" @click="emit('go', page + 1)">
      <Icon name="chevronRight" :size="15" />
    </button>
    <span class="pg-info">第 {{ page }} / {{ totalPages }} 页</span>
  </nav>
</template>

<style scoped>
.crawler-pager {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 4px;
}
.pg {
  min-width: 34px;
  height: 34px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.pg:hover:not(:disabled):not(.on) {
  color: var(--text);
  background: var(--surface-2);
}
.pg.on {
  color: var(--bg);
  font-weight: 600;
  background: var(--text);
}
.pg:disabled {
  opacity: 0.3;
  cursor: not-allowed;
}
.pg-gap {
  padding: 0 4px;
  color: var(--text-faint);
}
.pg-info {
  margin-left: 14px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
@media (max-width: 767px) {
  .pg-info {
    display: none;
  }
}
</style>
