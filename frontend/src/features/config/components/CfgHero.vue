<script setup lang="ts">
// features/config/components/CfgHero.vue —— 服务面板顶部：图标、名称、状态胶囊、主操作
// 外观和 PanelHeader（Rapid 面板在用）一致，切换面板时头部不跳动；状态细节放在下面的概览链路里。
// 有测试入口的服务绑定 store.services[service]；没有测试入口的（TMDB、Webhook、HDHive）由面板直接给 tone/label。
// 测试证明了什么写在按钮的 title 里。

import { computed } from 'vue'
import { useProbe } from '../probe'
import type { ServiceId, ServiceStatus } from '../api'

interface Props {
  icon: string
  title: string
  subtitle?: string
  service?: ServiceId
  // 不绑定 store 时由面板直接给出状态
  tone?: ServiceStatus
  label?: string
  okText?: string
  warnText?: string
  pill?: boolean
  actionText?: string
  actionTitle?: string
  actionBusy?: boolean
  actionDisabled?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  subtitle: '',
  okText: '已连接',
  warnText: '需要注意',
  pill: true,
  actionText: '',
  actionTitle: '',
})
const emit = defineEmits<{ action: [] }>()

const probe = useProbe(props.service ?? 'emby')
const status = computed<ServiceStatus>(
  () => props.tone ?? (props.service ? probe.value.status : 'idle'),
)

const pillText = computed(() => {
  if (props.label) return props.label
  const s = status.value
  if (s === 'loading') return '检测中…'
  if (s === 'ok') {
    const ms = probe.value.latency
    return ms != null ? `${props.okText} · ${ms}ms` : props.okText
  }
  if (s === 'warn') return props.warnText
  if (s === 'err') return '失败'
  return probe.value.edited ? '已修改，待测试' : '未测试'
})
</script>

<template>
  <header class="svc-panel-head cfg-hero" :data-tone="status">
    <div class="cfg-hero-titlewrap">
      <span class="cfg-hero-icon" aria-hidden="true" v-html="icon" />
      <div class="cfg-hero-title">
        <h2>{{ title }}</h2>
        <p v-if="subtitle">{{ subtitle }}</p>
      </div>
    </div>
    <div class="svc-panel-actions cfg-hero-actions">
      <slot name="switch" />
      <span
        v-if="pill"
        class="status-pill cfg-hero-pill"
        :class="status"
        :data-status-pill="service"
        >{{ pillText }}</span
      >
      <slot name="actions" />
      <button
        v-if="actionText"
        type="button"
        class="cfg-hero-btn"
        :title="actionTitle || undefined"
        :disabled="actionBusy || actionDisabled"
        @click="emit('action')"
      >
        <svg
          width="14"
          height="14"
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
        {{ actionBusy ? '检测中…' : actionText }}
      </button>
    </div>
  </header>
</template>

<style scoped>
/* 和 PanelHeader.vue 的头部同尺寸同节奏 */
.cfg-hero {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 24px 16px;
  border-bottom: 1px solid var(--border);
  background: radial-gradient(
    360px 120px at 0% 0%,
    color-mix(in srgb, var(--accent) 8%, transparent),
    transparent 70%
  );
}
.cfg-hero-titlewrap {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}
.cfg-hero-icon {
  width: 44px;
  height: 44px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  color: #1a0e07;
  box-shadow: 0 4px 14px color-mix(in srgb, var(--accent) 32%, transparent);
  flex-shrink: 0;
}
.cfg-hero-icon :deep(svg) {
  width: 22px;
  height: 22px;
}
.cfg-hero-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.cfg-hero-title h2 {
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--text-strong);
}
.cfg-hero-title p {
  font-size: var(--fs-sm);
  color: var(--muted);
}
.cfg-hero-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
@media (max-width: 720px) {
  .cfg-hero {
    padding: 16px 16px 12px;
    flex-direction: column;
    align-items: stretch;
  }
  .cfg-hero-titlewrap {
    gap: 12px;
  }
  .cfg-hero-icon {
    width: 38px;
    height: 38px;
  }
  .cfg-hero-actions {
    justify-content: flex-start;
  }
}
</style>
