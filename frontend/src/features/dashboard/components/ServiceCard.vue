<script setup lang="ts">
// components/ServiceCard.vue —— 单个服务的连接状态卡片
// 视觉：旧版 .service-poster > .service-poster-icon + name + status
// 品牌图标用共享的 BrandLogo（官方应用图标，和配置页同一份）

import { computed } from 'vue'
import BrandLogo from '@/components/BrandLogo.vue'
import Icon from '@/components/Icon.vue'
import type { ServiceState } from '../api'

// media 是本项目自己的原生媒体后端，没有品牌图标，用通用图标
type ServiceKey = 'emby' | 'telegram' | 'cloud115' | 'mediahelp' | 'forward' | 'media'

interface Props {
  serviceKey: ServiceKey
  label: string
  state: ServiceState | null
}

const props = defineProps<Props>()

const statusClass = computed(() => {
  const s = props.state?.status
  if (s === 'online') return 'online'
  if (s === 'offline') return 'offline'
  if (s === 'warning') return 'warning'
  return 'offline'
})

// 后端 detail 常是整段异常 repr（如 P115AuthenticationError: [Errno 137]
// {'state': False, 'error': '登录超时，请重新登录。', ...}）。卡面只显示人话摘要，
// 完整串留给 tooltip。提取优先级：内嵌 'error':'…' > 冒号后主句 > 截断兜底。
const MAX_LABEL = 24

function humanizeDetail(raw: string): string {
  const text = raw.trim()
  // 1) 结构化 error 字段（单/双引号皆容错）
  const m = text.match(/['"]error['"]\s*:\s*['"]([^'"]+)['"]/)
  if (m && m[1].trim()) return truncate(m[1].trim())
  // 2) 形如「XxxError: 中文说明」取冒号后首句
  const colon = text.match(/[:：]\s*([^\n{[]+)/)
  if (colon && colon[1].trim()) return truncate(colon[1].trim())
  // 3) 兜底截断
  return truncate(text)
}

function truncate(s: string): string {
  return s.length > MAX_LABEL ? `${s.slice(0, MAX_LABEL)}…` : s
}

const statusLabel = computed(() => {
  if (!props.state) return '未知'
  if (props.state.detail) return humanizeDetail(String(props.state.detail))
  const s = props.state.status
  if (s === 'online') return '在线'
  if (s === 'offline') return '离线'
  if (s === 'warning') return '警告'
  return '未知'
})

const tooltip = computed(() => {
  const s = props.state
  if (!s) return ''
  const bits: string[] = []
  if (s.detail) bits.push(s.detail)
  if (s.mode) bits.push(String(s.mode))
  if (typeof s.latency_ms === 'number' && s.latency_ms > 0) bits.push(`${s.latency_ms}ms`)
  if (s.error) bits.push(`error=${String(s.error)}`)
  return bits.join(' · ')
})

const iconClass = computed(() => `service-poster-icon ${props.serviceKey}-icon`)
</script>

<template>
  <div class="service-poster" :class="statusClass" :title="tooltip">
    <div :class="iconClass">
      <Icon v-if="serviceKey === 'media'" name="film" :size="28" />
      <BrandLogo v-else :name="serviceKey" :size="34" />
    </div>
    <div class="service-poster-name">{{ label }}</div>
    <div class="service-poster-status">{{ statusLabel }}</div>
    <div v-if="state?.note" class="service-poster-note">{{ state.note }}</div>
  </div>
</template>

<style scoped>
/* 服务状态卡片 —— 从 dashboard.css services 块迁入（scoped）。
 * 所用 token（tile / muted / state 系列）由 .legacy-page-dashboard 外壳继承，scoped 不影响 CSS 变量解析。 */
.service-poster {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 16px 12px;
  border-radius: 12px;
  border: 1px solid var(--tile-border);
  background: var(--tile-bg);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.02);
}
.service-poster:hover {
  background: var(--tile-hover);
}
.service-poster-icon {
  width: 36px;
  height: 36px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 4px;
}
.media-icon {
  color: var(--accent);
}
.service-poster-name {
  font-size: 15px;
  font-weight: 600;
}
.service-poster-note {
  font-size: var(--fs-sm, 12px);
  color: var(--muted);
  text-align: center;
}
.service-poster-status {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  font-size: var(--fs-base);
  color: var(--muted);
}
/* 状态文本兜底防溢出：即使摘要函数漏网也不撑破卡片，多余部分省略号截断 */
.service-poster-status .sp-status-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.service-poster.online .service-poster-status {
  color: var(--state-success);
}
.service-poster.warning .service-poster-status {
  color: var(--state-warning);
}
.service-poster.offline .service-poster-status {
  color: var(--state-error);
}
.service-poster.online .service-poster-status::before,
.service-poster.warning .service-poster-status::before,
.service-poster.offline .service-poster-status::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: 0 0 auto;
}
.service-poster.online .service-poster-status::before {
  background: var(--state-success);
  animation: service-pulse 2s infinite;
}
.service-poster.warning .service-poster-status::before {
  background: var(--state-warning);
}
.service-poster.offline .service-poster-status::before {
  background: var(--state-error);
}
@keyframes service-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.5;
    transform: scale(1.2);
  }
}
</style>
