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
  // 关闭内建 status-pill：无测试端点的服务（如 Rapid）自行在 actions 槽渲染真实状态，
  // 避免顶部挂一个永远停在「未测试」、点不动的假胶囊。默认 true，不影响其它 9 个面板。
  showStatusPill?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  canTest: false,
  icon: '',
  subtitle: '',
  testText: '测试连接',
  showStatusPill: true,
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
      <span
        v-if="showStatusPill"
        :data-status-pill="service"
        class="status-pill"
        :class="state.status"
        >{{ pillText }}</span
      >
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

<style scoped>
/* 服务面板顶部私有样式（从 config.css workspace 段迁入，去 .legacy-page-config 前缀）。
   .svc-panel-icon 的 svg 经 v-html 注入，用 :deep(svg) 命中。
   .svc-panel 容器/.svc-panel-body/.svc-section 仍由 config.css 全局提供（10 panel 各自渲染）。 */
.svc-panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 24px 16px;
  border-bottom: 1px solid var(--border);
  background: radial-gradient(360px 120px at 0% 0%, color-mix(in srgb, var(--accent) 8%, transparent), transparent 70%);
}
.svc-panel-titlewrap {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}
.svc-panel-icon {
  width: 44px;
  height: 44px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: #1a0e07;
  box-shadow: 0 4px 14px color-mix(in srgb, var(--accent) 32%, transparent);
  flex-shrink: 0;
}
.svc-panel-icon :deep(svg) {
  width: 22px;
  height: 22px;
}
.svc-panel-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.svc-panel-title h2 {
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--text-strong);
}
.svc-panel-title p {
  font-size: var(--fs-sm);
  color: var(--muted);
}
.svc-panel-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
@media (max-width: 720px) {
  .svc-panel-head {
    padding: 16px 16px 12px;
    flex-direction: column;
    align-items: stretch;
  }
  .svc-panel-titlewrap {
    gap: 12px;
  }
  .svc-panel-icon {
    width: 38px;
    height: 38px;
  }
}
</style>
