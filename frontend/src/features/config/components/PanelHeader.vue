<script setup lang="ts">
// features/config/components/PanelHeader.vue —— 服务面板顶部
// 旧版蓝本：static/admin_config/src/pages/*.js 的 header DOM + styles/workspace.css .svc-panel-head
// 区块：header.svc-panel-head > .svc-panel-titlewrap(.svc-panel-icon + .svc-panel-title h2/p) + .svc-panel-actions(status-pill + 测试连接)

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useConfigStore } from '../store'
import type { ServiceId } from '../api'

interface Props {
  service: ServiceId
  title: string
  subtitle?: string
  icon?: string
  canTest?: boolean
  testText?: string
}
const props = withDefaults(defineProps<Props>(), {
  canTest: false,
  icon: '',
  subtitle: '',
  testText: '测试连接',
})
const emit = defineEmits<{ test: [] }>()

const store = useConfigStore()
const { services } = storeToRefs(store)

const state = computed(() => services.value[props.service] ?? { status: 'idle' })

const STATUS_TEXT: Record<string, string> = {
  idle: '未测试',
  loading: '检测中…',
  ok: '已连接',
  warn: '可疑',
  err: '失败',
}

const pillText = computed(() => {
  const s = state.value.status ?? 'idle'
  const base = STATUS_TEXT[s] ?? '未测试'
  if (s === 'ok' && Number.isFinite(state.value.latency_ms)) {
    return `${base} · ${Math.max(1, Math.round(state.value.latency_ms as number))}ms`
  }
  if ((s === 'err' || s === 'warn') && state.value.message) {
    return `${base} · ${state.value.message}`
  }
  return base
})
</script>

<template>
  <header class="svc-panel-head">
    <div class="svc-panel-titlewrap">
      <span v-if="icon" class="svc-panel-icon" v-html="icon" />
      <div class="svc-panel-title">
        <h2>{{ title }}</h2>
        <p v-if="subtitle">{{ subtitle }}</p>
      </div>
    </div>
    <div class="svc-panel-actions">
      <span :data-status-pill="service" class="status-pill" :class="state.status">{{
        pillText
      }}</span>
      <slot name="actions" />
      <button
        v-if="canTest"
        type="button"
        class="btn btn-secondary"
        :disabled="state.status === 'loading'"
        @click="emit('test')"
      >
        <svg
          width="1em"
          height="1em"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
          <polyline points="22 4 12 14.01 9 11.01" />
        </svg>
        {{ testText }}
      </button>
    </div>
  </header>
</template>
