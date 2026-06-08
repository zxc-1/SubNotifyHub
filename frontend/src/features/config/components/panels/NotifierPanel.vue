<script setup lang="ts">
// features/config/components/panels/NotifierPanel.vue —— 通知器
// 旧版蓝本：static/admin_config/src/pages/notifier.js render()

import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldList from '../FieldList.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import FieldSegment from '../FieldSegment.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'

const store = useConfigStore()
const toast = useToast()

const BELL_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>`

const DEDUP_STRATEGIES = [
  { value: 'series', label: '按剧集' },
  { value: 'path', label: '按路径' },
]

async function onTest(): Promise<void> {
  store.setServiceState('notifier', { status: 'loading' })
  const t0 = performance.now()
  try {
    const data = (await store.api.tests.notifier()) as {
      configured_types?: string[]
      dry_run?: boolean
    }
    const ms = performance.now() - t0
    const types = data?.configured_types ?? []
    const summary = types.length ? types.join(' + ') : 'telegram (默认)'
    const dry = data?.dry_run ? '（DRY_RUN）' : ''
    store.setServiceState('notifier', { status: 'ok', latency_ms: ms, message: summary })
    toast.success(`通知器组装通过 · ${summary}${dry}`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '自检失败'
    store.setServiceState('notifier', { status: 'err', message: msg })
    toast.error(`通知器自检失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel" data-panel="notifier">
    <PanelHeader
      :icon="BELL_ICON"
      service="notifier"
      title="通知器"
      subtitle="渠道 · 重试 · 聚合 · 去重"
      can-test
      test-text="自检渠道注册"
      @test="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">渠道</span>
        </div>
        <FieldList
          id="notifier_notifier_types"
          label="通知类型"
          placeholder="telegram, webhook, bark"
          hint="逗号分隔的渠道顺序"
        />
        <div class="svc-grid-2">
          <FieldInput id="notifier_notifier_queue_size" label="队列大小" type="number" :min="10" />
          <FieldInput
            id="notifier_notifier_concurrency"
            label="工作线程数"
            type="number"
            :min="1"
          />
          <FieldInput
            id="notifier_notifier_timeout"
            label="渠道超时（秒）"
            type="number"
            :min="1"
            :max="120"
          />
          <FieldInput
            id="notifier_notifier_enqueue_timeout"
            label="入队超时（秒）"
            type="number"
            :min="0"
          />
        </div>
        <div class="form-check-group">
          <FieldCheckbox id="notifier_notifier_parallel" label="并行发送到多渠道" />
          <FieldCheckbox id="notifier_notifier_require_all" label="要求所有渠道成功" />
          <FieldCheckbox id="notifier_notifier_dry_run" label="测试模式（不实际发送）" />
        </div>
      </section>

      <details class="svc-section" open>
        <summary>重试策略</summary>
        <div class="svc-grid-2">
          <FieldInput
            id="notifier_notifier_max_retry"
            label="最大重试次数"
            type="number"
            :min="0"
          />
          <FieldInput
            id="notifier_notifier_backoff_base"
            label="退避基数（秒）"
            type="number"
            :min="0"
            step="0.1"
          />
          <FieldInput
            id="notifier_notifier_backoff_max"
            label="最大退避（秒）"
            type="number"
            :min="0"
          />
          <FieldInput
            id="notifier_notifier_jitter"
            label="抖动比例"
            type="number"
            :min="0"
            :max="0.5"
            step="0.01"
          />
        </div>
      </details>

      <details class="svc-section">
        <summary>消息聚合</summary>
        <div class="svc-grid-2">
          <FieldInput
            id="notifier_notifier_agg_window"
            label="聚合窗口（秒）"
            type="number"
            :min="0"
          />
          <FieldInput id="notifier_notifier_agg_max" label="最大聚合条数" type="number" :min="2" />
        </div>
      </details>

      <details class="svc-section">
        <summary>去重策略</summary>
        <div class="svc-grid-2">
          <FieldSegment
            id="notifier_episode_dedup_strategy"
            label="剧集去重策略"
            :options="DEDUP_STRATEGIES"
          />
          <FieldInput id="notifier_dedup_ttl" label="去重 TTL（秒）" type="number" :min="0" />
          <FieldInput id="notifier_dedup_max_size" label="去重缓存大小" type="number" :min="100" />
        </div>
        <div class="form-check-group">
          <FieldCheckbox id="notifier_dedup_persistent" label="持久化去重（重启不丢失）" />
        </div>
      </details>
    </div>
  </article>
</template>
