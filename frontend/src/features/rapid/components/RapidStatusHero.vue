<script setup lang="ts">
// features/rapid/components/RapidStatusHero.vue —— 秒传任务状态条
// 与 dedup 的 StatusHero 同构（live 指示 + 计数 + 右侧动作），让秒传页有和兄弟页
// 一致的「页面开头先交代当前状态」结构，而不是直接甩一排 tab。

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import { relativeTime } from '../utils'

const props = defineProps<{
  counts: { all: number; running: number; waiting: number; failed: number; success: number }
  /** 最近一次任务状态变更的时间戳（ms）；0 表示暂无任务 */
  latestAt: number
}>()

const liveText = computed(() => {
  const { running, all } = props.counts
  if (running > 0) return `${running} 个任务进行中`
  if (all === 0) return '暂无任务'
  return '全部任务已结束'
})
</script>

<template>
  <div class="rapid-status-hero">
    <div class="rsh-left">
      <div class="rsh-live" :data-running="counts.running > 0 ? 'true' : 'false'">
        <span class="live-dot" />
        <span class="rsh-live-text">{{ liveText }}</span>
      </div>
      <div class="rsh-stats">
        <div class="rsh-stat">
          <div class="label">等待确认</div>
          <div class="value" :class="{ 'is-attention': counts.waiting > 0 }">
            {{ counts.waiting }}
          </div>
        </div>
        <div class="rsh-stat">
          <div class="label">失败</div>
          <div class="value" :class="{ 'is-error': counts.failed > 0 }">{{ counts.failed }}</div>
        </div>
        <div class="rsh-stat">
          <div class="label">已完成</div>
          <div class="value">{{ counts.success }}</div>
        </div>
        <div class="rsh-stat">
          <div class="label">最近更新</div>
          <div class="value is-time">{{ latestAt ? relativeTime(latestAt) : '--' }}</div>
        </div>
      </div>
    </div>
    <div class="rsh-right">
      <router-link to="/admin/config" class="btn btn-secondary btn-sm">
        <Icon name="settings" :size="14" />
        去配置
      </router-link>
    </div>
  </div>
</template>

<style scoped>
/* @keyframes livePulse 由 dedup.css 全局层提供（本页已 import dedup.css）。 */
.rapid-status-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 16px 22px;
  margin-bottom: 18px;
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
}
.rsh-left {
  display: flex;
  align-items: center;
  gap: 22px;
  flex-wrap: wrap;
  min-width: 0;
}
.rsh-live {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  background: rgba(100, 116, 139, 0.12);
  border: 1px solid rgba(100, 116, 139, 0.3);
  border-radius: var(--radius-pill);
  color: var(--state-idle, #64748b);
  font-size: var(--fs-base);
  font-weight: 600;
  letter-spacing: 0.4px;
}
.rsh-live .live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle, #64748b);
  flex-shrink: 0;
}
.rsh-live[data-running='true'] {
  color: var(--state-info);
  background: rgba(59, 130, 246, 0.12);
  border-color: rgba(59, 130, 246, 0.32);
}
.rsh-live[data-running='true'] .live-dot {
  background: var(--state-info);
  box-shadow: 0 0 8px rgba(59, 130, 246, 0.6);
  animation: livePulse 1.6s ease-in-out infinite;
}
.rsh-stats {
  display: flex;
  gap: 22px;
}
.rsh-stat .label {
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--faint);
  letter-spacing: 0.5px;
  text-transform: uppercase;
}
.rsh-stat .value {
  margin-top: 2px;
  font-size: 18px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
.rsh-stat .value.is-attention {
  color: var(--state-warning);
}
.rsh-stat .value.is-error {
  color: var(--state-error);
}
/* 时间不是量级，压到辅助字号，避免和三个计数抢视觉重量 */
.rsh-stat .value.is-time {
  font-size: var(--fs-md);
  font-weight: 500;
  color: var(--muted);
}
.rsh-right {
  flex-shrink: 0;
}

@media (max-width: 768px) {
  .rapid-status-hero {
    padding: 14px 16px;
  }
  .rsh-left {
    gap: 14px;
  }
  .rsh-stats {
    gap: 18px;
  }
}
</style>
