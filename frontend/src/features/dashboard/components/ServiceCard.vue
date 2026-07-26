<script setup lang="ts">
// components/ServiceCard.vue —— 单个服务的连接状态卡片
// 视觉：旧版 .service-poster > .service-poster-icon + name + status
// 品牌 SVG 内联，按 key 选择对应图标

import { computed } from 'vue'
import type { ServiceState } from '../api'

type ServiceKey = 'emby' | 'telegram' | 'cloud115' | 'mediahelp' | 'forward'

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
      <!-- Emby -->
      <svg v-if="serviceKey === 'emby'" viewBox="0 0 24 24" fill="#52B54B">
        <path
          d="M11.041 0a12.03 12.03 0 0 0-8.545 3.443 11.893 11.893 0 0 0-2.4 3.393.124.124 0 0 0 .022.134l5.373 5.905a.118.118 0 0 0 .093.037.123.123 0 0 0 .085-.05l2.139-2.782a.123.123 0 0 1 .2.005l2.074 2.792a.124.124 0 0 0 .085.05.12.12 0 0 0 .093-.04l5.368-5.906a.123.123 0 0 0 .021-.133 11.892 11.892 0 0 0-2.4-3.393A12.03 12.03 0 0 0 12.959 0h-1.918zm.963 9.156a.644.644 0 0 0-.505.244l-2.07 2.79a.65.65 0 0 1-.89.106L3.91 9.072a.123.123 0 0 0-.193.134 11.858 11.858 0 0 0 2.4 3.87 12.03 12.03 0 0 0 5.887 3.638.122.122 0 0 0 .122-.03l.878-.877a.123.123 0 0 1 .174 0l.877.876a.122.122 0 0 0 .122.03 12.03 12.03 0 0 0 5.888-3.638 11.858 11.858 0 0 0 2.4-3.87.123.123 0 0 0-.193-.133l-4.631 3.224a.65.65 0 0 1-.89-.107l-2.07-2.789a.644.644 0 0 0-.677-.244zM12 14.744a.94.94 0 0 0-.663.275l-.877.876a.123.123 0 0 1-.173 0l-.877-.876a.123.123 0 0 0-.172 0l-.877.876a.123.123 0 0 1-.173 0l-.877-.876a.123.123 0 0 0-.172 0l-.877.876a.94.94 0 0 0 0 1.326l4.072 4.073a.123.123 0 0 0 .172 0l.877-.876a.94.94 0 0 1 1.326 0l.877.876a.123.123 0 0 0 .172 0l4.073-4.073a.94.94 0 0 0 0-1.326l-.877-.876a.123.123 0 0 0-.172 0l-.877.876a.123.123 0 0 1-.173 0l-.877-.876a.123.123 0 0 0-.172 0l-.877.876a.123.123 0 0 1-.173 0l-.877-.876a.94.94 0 0 0-.663-.275z"
        />
      </svg>
      <!-- Telegram -->
      <svg v-else-if="serviceKey === 'telegram'" viewBox="0 0 24 24" fill="#26A5E4">
        <path
          d="M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.056 0zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z"
        />
      </svg>
      <!-- 115 -->
      <svg v-else-if="serviceKey === 'cloud115'" viewBox="0 0 24 24" fill="#2196F3">
        <path
          d="M19.35 10.04C18.67 6.59 15.64 4 12 4 9.11 4 6.6 5.64 5.35 8.04 2.34 8.36 0 10.91 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96z"
        />
        <text x="12" y="15" text-anchor="middle" font-size="7" font-weight="bold" fill="#fff">
          115
        </text>
      </svg>
      <!-- MediaHelp -->
      <svg v-else-if="serviceKey === 'mediahelp'" viewBox="0 0 24 24" fill="#E53935">
        <circle cx="12" cy="12" r="11" fill="#E53935" />
        <path d="M7 16V8h1.5l3.5 5 3.5-5H17v8h-1.5v-5.5l-3 4.5h-1l-3-4.5V16H7z" fill="#fff" />
      </svg>
      <!-- Forward -->
      <svg v-else-if="serviceKey === 'forward'" viewBox="0 0 24 24" fill="#FF6F00">
        <circle cx="12" cy="12" r="11" fill="#FF6F00" />
        <path d="M8 12l4-4v3h4v2h-4v3l-4-4z" fill="#fff" transform="rotate(180 12 12)" />
      </svg>
    </div>
    <div class="service-poster-name">{{ label }}</div>
    <div class="service-poster-status">{{ statusLabel }}</div>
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
.service-poster-icon svg {
  width: 28px;
  height: 28px;
}
.service-poster-name {
  font-size: 15px;
  font-weight: 600;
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
.service-poster.online .service-poster-icon svg,
.service-poster.online .service-poster-status {
  color: var(--state-success);
}
.service-poster.warning .service-poster-icon svg,
.service-poster.warning .service-poster-status {
  color: var(--state-warning);
}
.service-poster.offline .service-poster-icon svg,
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
