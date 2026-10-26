<script setup lang="ts">
// features/config/components/CfgHero.vue —— 服务面板顶部：名称、状态、主操作、关键事实
// 有测试入口的服务绑定 store.services[service]；没有测试入口的（TMDB、Webhook、HDHive）由面板直接给 tone/label。
// background 打开时事实里多一项「后台检查」，数据来自首页健康检查（用已保存的配置，不是表单当前值）。
// 测试证明了什么写在按钮的 title 里，不在面板上常驻一段说明。

import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useConfigStore } from '../store'
import { relativeTime } from '../utils'
import { useServiceHealth, type HealthServiceId } from '../health'
import type { ServiceId, ServiceStatus } from '../api'

export interface HeroFact {
  label: string
  value: string
  mono?: boolean
  tone?: 'ok' | 'warn' | 'err' | 'idle'
}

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
  facts?: HeroFact[]
  background?: HealthServiceId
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
  facts: () => [],
  actionText: '',
  actionTitle: '',
})
const emit = defineEmits<{ action: [] }>()

const store = useConfigStore()
const { services } = storeToRefs(store)
const health = useServiceHealth()

const state = computed(() => (props.service ? services.value[props.service] : undefined))
const status = computed<ServiceStatus>(() => props.tone ?? state.value?.status ?? 'idle')
const edited = computed(() => !props.tone && state.value?.source === 'edit')

const pillText = computed(() => {
  if (props.label) return props.label
  const s = status.value
  if (s === 'loading') return '检测中…'
  if (s === 'ok') {
    const ms = state.value?.latency_ms
    return Number.isFinite(ms)
      ? `${props.okText} · ${Math.max(1, Math.round(ms as number))}ms`
      : props.okText
  }
  if (s === 'warn') return props.warnText
  if (s === 'err') return '失败'
  return edited.value ? '已修改，待测试' : '未测试'
})

const message = computed(() => {
  if (props.tone) return ''
  const s = status.value
  return s === 'err' || s === 'warn' ? (state.value?.message ?? '') : ''
})

const when = computed(() => {
  if (props.tone || !state.value?.ts) return ''
  const s = status.value
  if (s !== 'ok' && s !== 'warn' && s !== 'err') return ''
  return `${relativeTime(state.value.ts)}测试`
})

// 后端 _to_ui：online 的 detail 是「OK 23ms」，warning 是「待检测/待授权」，offline 是错误原因。
const backgroundFact = computed<HeroFact | null>(() => {
  if (!props.background) return null
  const label = '后台检查'
  if (health.state.failed) return { label, value: '暂不可用', tone: 'idle' }
  const entry = health.state.services[props.background]
  if (!entry) {
    return { label, value: health.state.loading ? '读取中…' : '暂无数据', tone: 'idle' }
  }
  if (entry.configured === false) return { label, value: '未配置', tone: 'idle' }
  const parsed = entry.checked_at ? Date.parse(entry.checked_at) : NaN
  const checked = Number.isFinite(parsed) ? relativeTime(parsed) : ''
  if (entry.status === 'online') {
    const latency = entry.latency_ms ? `${Math.round(entry.latency_ms)}ms` : ''
    return { label, value: ['在线', latency, checked].filter(Boolean).join(' · '), tone: 'ok' }
  }
  if (entry.status === 'warning') {
    return {
      label,
      value: [entry.detail || '待检测', checked].filter(Boolean).join(' · '),
      tone: 'warn',
    }
  }
  return { label, value: ['离线', entry.detail, checked].filter(Boolean).join(' · '), tone: 'err' }
})

const allFacts = computed<HeroFact[]>(() =>
  backgroundFact.value ? [...props.facts, backgroundFact.value] : props.facts,
)

onMounted(() => {
  if (props.background) void health.ensure()
})
</script>

<template>
  <header class="svc-panel-head cfg-hero" :data-tone="status">
    <div class="cfg-hero-top">
      <span class="cfg-hero-icon" aria-hidden="true" v-html="icon" />
      <div class="cfg-hero-title">
        <h2>{{ title }}</h2>
        <p v-if="subtitle">{{ subtitle }}</p>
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
          class="btn btn-secondary"
          :title="actionTitle || undefined"
          :disabled="actionBusy || actionDisabled"
          @click="emit('action')"
        >
          {{ actionBusy ? '检测中…' : actionText }}
        </button>
      </div>
    </div>
    <div v-if="allFacts.length || when || $slots.facts" class="cfg-hero-facts">
      <slot name="facts">
        <span v-for="f in allFacts" :key="f.label" class="cfg-hero-fact">
          <span class="cfg-hero-fact-label">{{ f.label }}</span>
          <span class="cfg-hero-fact-value" :class="{ mono: f.mono }" :data-tone="f.tone">{{
            f.value
          }}</span>
        </span>
      </slot>
      <span v-if="when" class="cfg-hero-when">{{ when }}</span>
    </div>
    <p v-if="message" class="cfg-hero-msg" :data-tone="status" role="status">{{ message }}</p>
    <div v-if="$slots.default" class="cfg-hero-extra"><slot /></div>
  </header>
</template>

<style scoped>
.cfg-hero {
  --tone: var(--accent);
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 22px 24px 20px;
  border-bottom: 1px solid var(--border);
  background: radial-gradient(
    560px 160px at 0% 0%,
    color-mix(in srgb, var(--tone) 9%, transparent),
    transparent 72%
  );
}
.cfg-hero[data-tone='ok'] {
  --tone: var(--state-success);
}
.cfg-hero[data-tone='warn'] {
  --tone: var(--state-warning);
}
.cfg-hero[data-tone='err'] {
  --tone: var(--state-error);
}
.cfg-hero-top {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}
.cfg-hero-icon {
  flex: 0 0 auto;
  width: 44px;
  height: 44px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: #1a0e07;
  box-shadow: 0 6px 18px color-mix(in srgb, var(--accent) 28%, transparent);
}
.cfg-hero-icon :deep(svg) {
  width: 22px;
  height: 22px;
}
.cfg-hero-title {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.cfg-hero-title h2 {
  font-size: 20px;
  font-weight: 650;
  letter-spacing: -0.015em;
  line-height: 1.2;
  color: var(--text-strong);
}
.cfg-hero-title p {
  font-size: var(--fs-base);
  color: var(--muted);
}
.cfg-hero-actions {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
/* 事实和标题文字左对齐（图标 44px + 间距 14px） */
.cfg-hero-facts,
.cfg-hero-msg,
.cfg-hero-extra {
  margin-left: 58px;
}
.cfg-hero-facts {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 28px;
}
.cfg-hero-fact {
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
  max-width: 100%;
}
.cfg-hero-fact-label {
  flex: 0 0 auto;
  font-size: var(--fs-sm);
  color: var(--faint);
}
.cfg-hero-fact-value {
  min-width: 0;
  font-size: var(--fs-base);
  font-weight: 500;
  color: var(--text);
  overflow-wrap: anywhere;
}
.cfg-hero-fact-value.mono {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
}
.cfg-hero-fact-value[data-tone='ok'] {
  color: var(--state-success);
}
.cfg-hero-fact-value[data-tone='warn'] {
  color: var(--state-warning);
}
.cfg-hero-fact-value[data-tone='err'] {
  color: var(--state-error);
}
.cfg-hero-fact-value[data-tone='idle'] {
  color: var(--muted);
}
.cfg-hero-when {
  font-size: var(--fs-sm);
  color: var(--faint);
}
.cfg-hero-msg {
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--state-error);
  overflow-wrap: anywhere;
}
.cfg-hero-msg[data-tone='warn'] {
  color: var(--state-warning);
}
.cfg-hero-extra {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
@media (max-width: 720px) {
  .cfg-hero {
    padding: 16px 16px 14px;
    gap: 12px;
  }
  .cfg-hero-top {
    flex-wrap: wrap;
  }
  .cfg-hero-icon {
    width: 38px;
    height: 38px;
  }
  .cfg-hero-actions {
    width: 100%;
    justify-content: flex-start;
  }
  .cfg-hero-facts,
  .cfg-hero-msg,
  .cfg-hero-extra {
    margin-left: 0;
  }
}
</style>
