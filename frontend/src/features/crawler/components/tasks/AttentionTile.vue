<script setup lang="ts">
// features/crawler/components/tasks/AttentionTile.vue —— 需要处理
// 只数启用中的失败任务；写出第一个失败任务与时间，「只看失败」一键筛选下方卡片墙。
// 没有失败时整块转绿，显示「一切正常」。

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import BentoTile from './BentoTile.vue'
import type { Task } from '../../api'
import { formatTime, taskState } from '../../utils'

const props = defineProps<{ tasks: Task[] }>()
const emit = defineEmits<{ 'filter-failed': [] }>()

const failed = computed(() => props.tasks.filter((t) => taskState(t) === 'fail'))
const first = computed(() => failed.value[0] ?? null)
const enabledCount = computed(() => props.tasks.filter((t) => t.enabled).length)
</script>

<template>
  <BentoTile
    :variant="failed.length ? 'alert' : 'ok'"
    name="需要处理"
    en="ATTENTION"
    :icon="failed.length ? 'alert' : 'check'"
    class="at-root"
    :class="{ 'is-ok': !failed.length }"
    data-test="tile-attention"
  >
    <template v-if="failed.length">
      <div class="at-num bt-num" data-test="attention-count">{{ failed.length }}</div>
      <div class="at-what">
        <b>{{ first?.name }}</b> 上次运行失败<template v-if="first?.lastRun"> · {{ formatTime(first.lastRun) }}</template>
        <template v-if="failed.length > 1">，另有 {{ failed.length - 1 }} 个</template>
      </div>
      <button type="button" class="at-go" data-test="attention-filter" @click="emit('filter-failed')">
        只看失败 <Icon name="chevronRight" :size="13" />
      </button>
    </template>
    <template v-else>
      <div class="at-ok bt-num">一切正常</div>
      <div class="at-what">{{ enabledCount ? `${enabledCount} 个启用中的任务都没有失败` : '没有启用中的任务' }}</div>
    </template>
  </BentoTile>
</template>

<style scoped>
.at-num {
  margin-top: 18px;
  font-size: 46px;
  background: linear-gradient(180deg, #fecdd3, #fb7185);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
:root[data-theme='light'] .at-num {
  background: linear-gradient(180deg, #fb7185, #e11d48);
  -webkit-background-clip: text;
  background-clip: text;
}
.at-ok {
  margin-top: 22px;
  font-size: 30px;
  background: linear-gradient(180deg, #a7f3d0, #34d399);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
:root[data-theme='light'] .at-ok {
  background: linear-gradient(180deg, #34d399, #047857);
  -webkit-background-clip: text;
  background-clip: text;
}
.at-what {
  margin-top: 10px;
  font-size: var(--fs-base);
  line-height: 1.5;
  color: var(--muted);
}
.at-what b {
  color: var(--text);
  font-weight: 600;
}
.at-go {
  margin-top: auto;
  align-self: flex-start;
  height: 30px;
  padding: 0 12px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: #fecdd3;
  background: rgba(244, 63, 94, 0.14);
  box-shadow: inset 0 0 0 1px rgba(244, 63, 94, 0.35);
}
:root[data-theme='light'] .at-go {
  color: #be123c;
}
</style>
