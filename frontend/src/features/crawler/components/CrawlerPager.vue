<script setup lang="ts">
// features/crawler/components/CrawlerPager.vue —— 海报墙与任务卡片墙共用的分页条
// 玻璃胶囊里放页码（当前页反白）；页数多时右侧带「跳至」输入，几百页不用一格格点。

import { computed, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import { paginate } from '../utils'

const props = defineProps<{ page: number; totalPages: number }>()
const emit = defineEmits<{ go: [page: number] }>()

const pageList = computed<Array<number | '…'>>(() => paginate(props.page, props.totalPages))
const showJump = computed(() => props.totalPages > 7)
const jumpText = ref('')

function jump(): void {
  const raw = jumpText.value.trim()
  jumpText.value = ''
  if (!/^\d+$/.test(raw)) return
  const target = Math.min(props.totalPages, Math.max(1, Number(raw)))
  if (target !== props.page) emit('go', target)
}
</script>

<template>
  <nav class="crawler-pager" aria-label="分页">
    <div class="pg-capsule">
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
    </div>
    <label v-if="showJump" class="pg-jump">
      <span>跳至</span>
      <input
        v-model="jumpText"
        data-test="pager-jump"
        type="text"
        inputmode="numeric"
        :placeholder="String(page)"
        :aria-label="`跳到第几页（共 ${totalPages} 页）`"
        @keydown.enter.prevent="jump"
        @blur="jumpText = ''"
      />
      <span class="pg-total">/ {{ totalPages }}</span>
    </label>
    <span v-else class="pg-info">第 {{ page }} / {{ totalPages }} 页</span>
  </nav>
</template>

<style scoped>
.crawler-pager {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 12px;
}
.pg-capsule {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px;
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--surface-1) 80%, transparent);
  box-shadow:
    inset 0 0 0 1px var(--border),
    0 12px 32px -18px rgba(0, 0, 0, 0.6);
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
  font-weight: 650;
  background: var(--text);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 18%, transparent);
}
.pg:disabled {
  opacity: 0.3;
  cursor: not-allowed;
}
.pg-gap {
  padding: 0 4px;
  color: var(--text-faint);
}
.pg-info,
.pg-jump {
  font-size: var(--fs-sm);
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.pg-jump {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.pg-jump input {
  width: 56px;
  height: 34px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  text-align: center;
  font-size: var(--fs-base);
  color: var(--text);
  background: var(--surface-1);
  border: 1px solid var(--border);
  outline: none;
  transition: border-color var(--motion-fast) var(--easing);
}
.pg-jump input:focus {
  border-color: color-mix(in srgb, var(--accent) 60%, var(--border));
}
.pg-jump input::placeholder {
  color: var(--text-faint);
}
@media (max-width: 767px) {
  .pg-info,
  .pg-jump {
    display: none;
  }
}
</style>
