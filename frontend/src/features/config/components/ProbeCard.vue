<script setup lang="ts">
// features/config/components/ProbeCard.vue —— 面板顶部概览卡
// 一张卡回答三件事：现在是什么状态、上次测试得到了什么事实、这次检查证明了什么。
// 有测试入口的服务绑定 store.services[service]；没有测试入口的（TMDB、Webhook、HDHive）由面板直接给 tone/label。
// background 打开时多一行「后台检查」，数据来自首页健康检查（用已保存的配置，不是表单当前值）。

import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useConfigStore } from '../store'
import { relativeTime } from '../utils'
import { useServiceHealth, type HealthServiceId } from '../health'
import type { ServiceId, ServiceStatus } from '../api'

export interface ProbeFact {
  label: string
  value: string
  mono?: boolean
  tone?: 'ok' | 'warn' | 'err' | 'idle'
}

interface Props {
  service?: ServiceId
  // 不绑定 store 时由面板直接给出状态
  tone?: ServiceStatus
  label?: string
  okText?: string
  warnText?: string
  facts?: ProbeFact[]
  background?: HealthServiceId
  actionText?: string
  actionBusy?: boolean
  actionDisabled?: boolean
  actionTone?: 'primary' | 'secondary'
}
const props = withDefaults(defineProps<Props>(), {
  okText: '已连接',
  warnText: '需要注意',
  facts: () => [],
  actionText: '',
  actionTone: 'secondary',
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
  return edited.value ? '配置已修改，需重新测试' : '未测试'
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
const backgroundFact = computed<ProbeFact | null>(() => {
  if (!props.background) return null
  const label = '后台检查'
  if (health.state.failed) return { label, value: '后台检查暂不可用', tone: 'idle' }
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

const allFacts = computed<ProbeFact[]>(() =>
  backgroundFact.value ? [...props.facts, backgroundFact.value] : props.facts,
)

onMounted(() => {
  if (props.background) void health.ensure()
})
</script>

<template>
  <section class="cfg-probe" :data-tone="status">
    <div class="cfg-probe-head">
      <div class="cfg-probe-status">
        <span class="status-pill" :class="status" :data-status-pill="service">{{ pillText }}</span>
        <span v-if="when" class="cfg-probe-when">{{ when }}</span>
      </div>
      <div class="cfg-probe-actions">
        <slot name="actions" />
        <button
          v-if="actionText"
          type="button"
          class="btn"
          :class="actionTone === 'primary' ? 'btn-primary' : 'btn-secondary'"
          :disabled="actionBusy || actionDisabled"
          @click="emit('action')"
        >
          {{ actionBusy ? '检测中…' : actionText }}
        </button>
      </div>
    </div>
    <p v-if="message" class="cfg-probe-msg" role="status">{{ message }}</p>
    <dl v-if="allFacts.length" class="cfg-probe-facts">
      <div v-for="f in allFacts" :key="f.label" class="cfg-probe-fact">
        <dt>{{ f.label }}</dt>
        <dd :class="{ mono: f.mono }" :data-tone="f.tone">{{ f.value }}</dd>
      </div>
    </dl>
    <slot />
    <div v-if="$slots.note" class="cfg-probe-note"><slot name="note" /></div>
  </section>
</template>

<style scoped>
.cfg-probe {
  --tone: var(--state-idle);
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px 20px;
  border: 1px solid var(--border);
  border-radius: 14px;
  background:
    radial-gradient(
      520px 140px at 0% 0%,
      color-mix(in srgb, var(--tone) 7%, transparent),
      transparent 70%
    ),
    var(--surface-1);
}
.cfg-probe[data-tone='ok'] {
  --tone: var(--state-success);
}
.cfg-probe[data-tone='warn'] {
  --tone: var(--state-warning);
}
.cfg-probe[data-tone='err'] {
  --tone: var(--state-error);
}
.cfg-probe[data-tone='loading'] {
  --tone: var(--accent);
}
.cfg-probe-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.cfg-probe-status {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex-wrap: wrap;
}
.cfg-probe-when {
  font-size: var(--fs-sm);
  color: var(--faint);
}
.cfg-probe-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.cfg-probe-msg {
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--tone);
  overflow-wrap: anywhere;
}
/* 宽度跟内容走：固定列宽会把地址、日期这类值从中间折断，窄屏上也会一项占一行。 */
.cfg-probe-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 32px;
}
.cfg-probe-fact {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  max-width: 100%;
}
.cfg-probe-fact dt {
  font-size: var(--fs-xs);
  color: var(--faint);
}
.cfg-probe-fact dd {
  font-size: var(--fs-base);
  font-weight: 500;
  color: var(--text-strong);
  overflow-wrap: anywhere;
}
.cfg-probe-fact dd.mono {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
}
.cfg-probe-fact dd[data-tone='ok'] {
  color: var(--state-success);
}
.cfg-probe-fact dd[data-tone='warn'] {
  color: var(--state-warning);
}
.cfg-probe-fact dd[data-tone='err'] {
  color: var(--state-error);
}
.cfg-probe-fact dd[data-tone='idle'] {
  color: var(--muted);
}
.cfg-probe-note {
  padding-top: 12px;
  border-top: 1px dashed var(--border);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
}
.cfg-probe-note :deep(code) {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: 0.92em;
  padding: 0 4px;
  border-radius: 4px;
  background: var(--surface-3);
  color: var(--text);
}
</style>
