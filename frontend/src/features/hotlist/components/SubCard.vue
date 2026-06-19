<script setup lang="ts">
// components/SubCard.vue —— 单订阅卡片
// 旧版 DOM 蓝本：static/admin_hotlist/src/pages/mysubs/subCard.js
// 区块：.sub-card > status-bar + badge + sub-card-header(info: title+meta) + posters + rules + stats + sub-card-actions(4 btn-icon)

import { computed } from 'vue'
import type { Builtin, Snapshot, Subscription } from '../api'
import { deriveStatus, getListTitle, relativeTime } from '../utils'
import PosterStrip from './PosterStrip.vue'
import RuleChipGroup from './RuleChipGroup.vue'

interface Props {
  sub: Subscription
  snapshot?: Snapshot | null
  ignoreCount?: number
  builtins?: Builtin[]
}

const props = withDefaults(defineProps<Props>(), {
  snapshot: null,
  ignoreCount: 0,
  builtins: () => [],
})

const emit = defineEmits<{
  backfill: [sub: Subscription]
  'edit-rules': [sub: Subscription]
  'view-items': [sub: Subscription]
  delete: [sub: Subscription]
  'goto-defaults': []
}>()

const title = computed(() => getListTitle(props.sub.list_key, props.snapshot, props.builtins))
const status = computed(() => deriveStatus(props.sub, props.snapshot))
const mode = computed(() => (props.sub.mode === 'digest' ? 'digest' : 'incremental'))
const modeLabel = computed(() => (mode.value === 'digest' ? '每日摘要' : '增量推送'))
const lastTime = computed(() =>
  props.snapshot?.last_success_ts ? relativeTime(props.snapshot.last_success_ts) : '从未',
)
const lastItems = computed(() => props.snapshot?.last_items ?? [])
const rules = computed(() => props.sub.filters?.auto_rules)

const stats = computed(() => {
  const snap = props.snapshot
  if (!snap) return null
  const last = (snap.last_items?.length ?? 0) || 0
  const errCount = Number(snap.recent_error_count ?? (snap.last_error_ts ? 1 : 0)) || 0
  if (!last && !props.ignoreCount && !errCount) return null
  return { last, ignore: props.ignoreCount, err: errCount }
})
</script>

<template>
  <article
    class="sub-card"
    :data-key="sub.list_key"
    :data-chat="String(sub.chat_id)"
    :data-status="status"
  >
    <span class="sub-card-status-bar" :class="status" aria-hidden="true" />
    <span v-if="ignoreCount" class="sub-card-badge" title="累计已忽略"
      >{{ ignoreCount }} 已忽略</span
    >

    <header class="sub-card-header">
      <div class="sub-card-info">
        <div class="sub-card-title" :title="title">{{ title }}</div>
        <div class="sub-card-meta">
          <span>Chat {{ sub.chat_id }}</span>
          <span class="dot">·</span>
          <span :class="`mode-${mode}`">{{ modeLabel }}</span>
          <span class="dot">·</span>
          <span title="最近成功时间">更新 {{ lastTime }}</span>
        </div>
      </div>
    </header>

    <PosterStrip :items="lastItems" />
    <RuleChipGroup :rules="rules" @inherited="emit('goto-defaults')" />

    <div v-if="stats" class="sub-card-stats">
      <span
        ><b>{{ stats.last }}</b> 命中</span
      >
      <span v-if="stats.ignore" class="ignore"
        ><b>{{ stats.ignore }}</b> 忽略</span
      >
      <span v-if="stats.err" class="error"
        ><b>{{ stats.err }}</b> 错误</span
      >
    </div>

    <div class="sub-card-actions">
      <button
        type="button"
        class="btn-icon"
        title="立即补抓"
        aria-label="立即补抓"
        @click="emit('backfill', sub)"
      >
        <svg
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          viewBox="0 0 24 24"
          aria-hidden="true"
        >
          <polyline points="23 4 23 10 17 10" />
          <polyline points="1 20 1 14 7 14" />
          <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" />
        </svg>
      </button>
      <button
        type="button"
        class="btn-icon"
        title="编辑规则"
        aria-label="编辑规则"
        @click="emit('edit-rules', sub)"
      >
        <svg
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          viewBox="0 0 24 24"
          aria-hidden="true"
        >
          <path d="M11 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-5" />
          <path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z" />
        </svg>
      </button>
      <button
        type="button"
        class="btn-icon"
        title="查看条目"
        aria-label="查看条目"
        @click="emit('view-items', sub)"
      >
        <svg
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          viewBox="0 0 24 24"
          aria-hidden="true"
        >
          <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
          <circle cx="12" cy="12" r="3" />
        </svg>
      </button>
      <button
        type="button"
        class="btn-icon danger"
        title="删除订阅"
        aria-label="删除订阅"
        @click="emit('delete', sub)"
      >
        <svg
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          viewBox="0 0 24 24"
          aria-hidden="true"
        >
          <polyline points="3 6 5 6 21 6" />
          <path d="M19 6l-2 14a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2L5 6" />
          <path d="M10 11v6" />
          <path d="M14 11v6" />
          <path d="M9 6V4a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2" />
        </svg>
      </button>
    </div>
  </article>
</template>

<style scoped>
/* 单订阅卡片私有样式（原 hotlist.css subCard 段主体迁入，去 .legacy-page-hotlist 前缀）。
   .sub-card / status-bar(+.active/.paused/.error) / badge / header / info / title /
   meta(+.dot/.mode-incremental/.mode-digest) / stats(+span b/.error/.ignore) / actions 均在本组件模板内。
   子组件 PosterStrip / RuleChipGroup 各自 scoped；.btn-icon 为共享原子留全局；全局 token 继承正常。 */
.sub-card {
  position: relative;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--accent) 4%, transparent), color-mix(in srgb, var(--accent-2) 2%, transparent)), var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  padding: 16px 16px 14px 22px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow: hidden;
  transition:
    transform var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing),
    box-shadow var(--motion-fast) var(--easing),
    opacity 240ms var(--easing);
  z-index: var(--z-card);
}
.sub-card:hover {
  transform: translateY(-3px);
  border-color: var(--accent);
  box-shadow: var(--shadow-md);
}
/* —— 左侧 4px 状态条 —— */
.sub-card-status-bar {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 4px;
  background: var(--state-idle);
}
.sub-card-status-bar.active {
  background: linear-gradient(180deg, var(--accent), var(--accent2));
}
.sub-card-status-bar.paused {
  background: var(--hl-paused);
}
.sub-card-status-bar.error {
  background: var(--state-error);
}
/* —— 右上角忽略数 —— */
.sub-card-badge {
  position: absolute;
  top: 12px;
  right: 12px;
  padding: 2px 8px;
  background: rgba(245, 158, 11, 0.1);
  border: 1px solid rgba(245, 158, 11, 0.3);
  border-radius: var(--radius-pill);
  color: var(--state-warning);
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 1.4;
}
.sub-card-header {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding-right: 60px;
  min-width: 0;
}
.sub-card-info {
  min-width: 0;
  flex: 1;
}
.sub-card-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sub-card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  font-size: var(--fs-sm);
  color: var(--muted);
  margin-top: 4px;
}
.sub-card-meta .dot {
  color: var(--faint);
  margin: 0 2px;
}
.sub-card-meta .mode-incremental {
  color: var(--accent-text);
}
.sub-card-meta .mode-digest {
  color: var(--hl-digest);
}
/* —— 命中条 —— */
.sub-card-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  font-size: var(--fs-sm);
  color: var(--muted);
  border-top: 1px solid var(--border);
  padding-top: 10px;
}
.sub-card-stats span b {
  color: var(--text);
  font-variant-numeric: tabular-nums;
  margin-right: 2px;
  font-weight: 600;
}
.sub-card-stats span.error b {
  color: var(--state-error);
}
.sub-card-stats span.ignore b {
  color: var(--state-warning);
}
/* —— 操作行 —— */
.sub-card-actions {
  display: flex;
  gap: 6px;
  padding-top: 4px;
}
/* btn-icon 图标按钮私有样式（从 hotlist.css 迁入，去 .legacy-page-hotlist 前缀；hotlist 内仅 SubCard 渲染）。 */
.btn-icon {
  width: 44px;
  height: 44px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  border-radius: var(--radius-sm);
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--border);
  transition: all var(--motion-fast) var(--easing);
  position: relative;
}
.btn-icon svg {
  width: 18px;
  height: 18px;
}
.btn-icon:hover {
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 10%, transparent);
  border-color: color-mix(in srgb, var(--accent) 32%, transparent);
}
.btn-icon.danger:hover {
  color: var(--state-error);
  background: rgba(239, 68, 68, 0.1);
  border-color: rgba(239, 68, 68, 0.32);
}
.btn-icon:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
@media (max-width: 767px) {
  .btn-icon {
    width: 32px;
    height: 32px;
  }
  .btn-icon svg {
    width: 14px;
    height: 14px;
  }
}
</style>
