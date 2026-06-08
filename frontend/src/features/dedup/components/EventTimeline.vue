<script setup lang="ts">
// features/dedup/components/EventTimeline.vue —— 事件时间轴（按时间倒序 + 行内动作）
// 旧版蓝本：static/admin_dedup/src/pages/monitor/eventTimeline.js

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDedupStore } from '../store'
import type { MonitorLog } from '../api'
import { formatDateTime, relativeTime } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { monitor } = storeToRefs(store)

const ACTION_LABELS: Record<string, { text: string; tone: string }> = {
  merged: { text: '已合并', tone: 'success' },
  merge_versions: { text: '已合并', tone: 'success' },
  keep_new: { text: '留新', tone: 'success' },
  kept_new: { text: '留新', tone: 'success' },
  keep_old: { text: '留旧', tone: 'success' },
  kept_existing: { text: '留旧', tone: 'success' },
  ignored: { text: '已忽略', tone: '' },
  pending: { text: '待确认', tone: 'warning' },
  notified: { text: '仅通知', tone: 'info' },
  auto: { text: '自动处理', tone: 'success' },
}

const RESULT_LABELS: Record<string, { text: string; tone: string }> = {
  pending: { text: '待处理', tone: 'warning' },
  handled: { text: '已处理', tone: 'success' },
  ignored: { text: '已忽略', tone: '' },
}

function badge(log: MonitorLog): { text: string; tone: string } | null {
  const a = ACTION_LABELS[String(log.action_taken ?? '').toLowerCase()]
  if (a) return a
  const r = RESULT_LABELS[String(log.result ?? '').toLowerCase()]
  return r ?? null
}

function isPending(log: MonitorLog): boolean {
  return (
    String(log.result ?? '').toLowerCase() === 'pending' ||
    String(log.action_taken ?? '').toLowerCase() === 'pending'
  )
}

function tsOf(l: MonitorLog): number | string | undefined {
  return l.timestamp ?? l.ts
}

interface ScoreInfo {
  cls: 'score-up' | 'score-down' | 'score-flat' | ''
  text: string
}
function scoreDiff(newScore?: number, oldScore?: number): ScoreInfo {
  if (newScore == null || oldScore == null) return { cls: '', text: '' }
  if (!Number.isFinite(newScore) || !Number.isFinite(oldScore)) return { cls: '', text: '' }
  const d = newScore - oldScore
  if (d > 0) return { cls: 'score-up', text: `+${d.toFixed(1)}` }
  if (d < 0) return { cls: 'score-down', text: d.toFixed(1) }
  return { cls: 'score-flat', text: '±0' }
}

const sorted = computed<MonitorLog[]>(() => {
  return [...monitor.value.logs].sort((a, b) => {
    const ta = Number(tsOf(a)) || 0
    const tb = Number(tsOf(b)) || 0
    return tb - ta
  })
})

async function onAction(
  log: MonitorLog,
  action: 'merge' | 'keep_new' | 'keep_old' | 'ignore',
): Promise<void> {
  if (action === 'ignore') {
    const ok = await confirm({
      title: '忽略该记录？',
      message: '忽略后该记录不会再触发自动处理。',
      okText: '忽略',
    })
    if (!ok) return
  }
  const r = await store.applyMonitorAction(log.log_id, action)
  if (r.ok) {
    const label =
      action === 'merge'
        ? '已合并版本'
        : action === 'keep_new'
          ? '已保留新版'
          : action === 'keep_old'
            ? '已保留旧版'
            : '已忽略'
    toast.success(label)
  } else {
    toast.error(`操作失败：${r.detail ?? ''}`)
  }
}
</script>

<template>
  <div class="monitor-timeline" id="monitorTimeline">
    <template v-if="!sorted.length && !monitor.loading">
      <div class="empty-state">
        <h3>暂无监控事件</h3>
        <p>启用监控后，新入库被检出重复时会出现在这里</p>
      </div>
    </template>
    <template v-else>
      <article
        v-for="log in sorted"
        :key="log.log_id"
        class="evt-row"
        :class="{ 'is-pending': isPending(log) }"
        :data-log-id="log.log_id"
      >
        <div class="evt-left">
          <div class="evt-time" :title="String(formatDateTime(tsOf(log)))">
            {{ relativeTime(tsOf(log)) }}
          </div>
          <span v-if="badge(log)" class="chip" :class="badge(log)!.tone">
            {{ badge(log)!.text }}
          </span>
        </div>
        <div class="evt-mid">
          <div class="evt-title">{{ log.file_name || log.title || '(unnamed)' }}</div>
          <div class="evt-path">{{ log.file_path || log.path || '' }}</div>
          <div class="evt-meta">
            <span v-if="log.media_id">{{ log.media_id }}</span>
            <template v-if="log.duplicate_of">
              <span class="pip">·</span>
              <span
                >对比 <code>{{ String(log.duplicate_of).slice(-12) }}</code></span
              >
            </template>
            <template v-if="log.new_score != null || log.existing_score != null">
              <span class="pip">·</span>
              <span class="score-pair">
                <b>{{ log.new_score ?? '?' }}</b>
                vs <span class="muted">{{ log.existing_score ?? '?' }}</span>
                <span
                  v-if="scoreDiff(log.new_score, log.existing_score).text"
                  :class="scoreDiff(log.new_score, log.existing_score).cls"
                >
                  {{ scoreDiff(log.new_score, log.existing_score).text }}
                </span>
              </span>
            </template>
          </div>
        </div>
        <div class="evt-actions">
          <template v-if="isPending(log)">
            <button class="btn btn-secondary btn-xs" type="button" @click="onAction(log, 'merge')">
              合并
            </button>
            <button
              class="btn btn-secondary btn-xs"
              type="button"
              @click="onAction(log, 'keep_new')"
            >
              留新
            </button>
            <button
              class="btn btn-secondary btn-xs"
              type="button"
              @click="onAction(log, 'keep_old')"
            >
              留旧
            </button>
            <button class="btn btn-ghost btn-xs" type="button" @click="onAction(log, 'ignore')">
              忽略
            </button>
          </template>
        </div>
      </article>
    </template>
  </div>
</template>
