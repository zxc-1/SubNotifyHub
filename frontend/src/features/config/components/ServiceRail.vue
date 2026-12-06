<script setup lang="ts">
// features/config/components/ServiceRail.vue —— 左侧服务 Rail
// 旧版蓝本：static/admin_config/src/components/serviceRail.js + styles/rail.css
// 区块：aside.service-rail[role=tablist] > hr.rail-divider[data-label] + button.service-card[.active][.is-dirty] (data-service/data-status, role=tab)
//   .service-card > .svc-icon(svg) + .svc-text(.svc-name + .svc-meta) + .svc-trail(.svc-dirty-dot)

import { computed, nextTick, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import { useConfigStore } from '../store'
import type { ServiceId, ServiceStatus } from '../api'
import { useNativeGate } from './native/useNativeGate'

interface ServiceMeta {
  id: ServiceId
  name: string
  subtitle: string
  section: 'media' | 'notify' | 'storage'
  icon: string
}

const ICON_ATTRS =
  'width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"'

function svg(path: string): string {
  return `<svg ${ICON_ATTRS}>${path}</svg>`
}

const ICONS = {
  emby: svg(
    '<path d="M15 10l4.553-2.276A1 1 0 0 1 21 8.618v6.764a1 1 0 0 1-1.447.894L15 14"/><rect x="3" y="6" width="12" height="12" rx="2"/>',
  ),
  tmdb: svg(
    '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18"/><path d="M9 9v12"/>',
  ),
  webhook: svg(
    '<path d="M13.828 10.172a4 4 0 0 0-5.656 0l-4 4a4 4 0 1 0 5.656 5.656l1.102-1.101"/><path d="M11.172 13.828a4 4 0 0 0 5.656 0l4-4a4 4 0 1 0-5.656-5.656l-1.1 1.1"/>',
  ),
  bell: svg(
    '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
  ),
  telegram: svg(
    '<path d="M22 2L11 13"/><polygon points="22 2 15 22 11 13 2 9 22 2" fill="currentColor" fill-opacity="0.18"/>',
  ),
  cloud: svg('<path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/>'),
  rapid: svg('<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>'),
  forward: svg('<polyline points="15 17 20 12 15 7"/><path d="M4 18v-2a4 4 0 0 1 4-4h12"/>'),
  cd2: svg('<path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/><path d="M9 13l2 2 4-4"/>'),
  hive: svg(
    '<polygon points="12 2 22 8 22 16 12 22 2 16 2 8 12 2"/><line x1="12" y1="2" x2="12" y2="22"/><line x1="2" y1="8" x2="22" y2="16"/><line x1="22" y1="8" x2="2" y2="16"/>',
  ),
}

const SERVICES: ServiceMeta[] = [
  {
    id: 'emby',
    name: 'Emby',
    subtitle: '媒体库 · 封面 · 首页',
    section: 'media',
    icon: ICONS.emby,
  },
  {
    id: 'tmdb',
    name: 'TMDB',
    subtitle: '元数据 · 分享识别 · 热榜',
    section: 'media',
    icon: ICONS.tmdb,
  },
  {
    id: 'webhook',
    name: 'Webhook',
    subtitle: 'Emby 回调鉴权',
    section: 'media',
    icon: ICONS.webhook,
  },
  {
    id: 'notifier',
    name: '通知器',
    subtitle: '渠道 / 重试 / 聚合 / 去重',
    section: 'notify',
    icon: ICONS.bell,
  },
  {
    id: 'telegram',
    name: 'Telegram Bot',
    subtitle: '凭证 · 模式 · 访问控制',
    section: 'notify',
    icon: ICONS.telegram,
  },
  {
    id: 'cloud115',
    name: '115 网盘',
    subtitle: 'Cookie · 扫码 · Bot 离线',
    section: 'storage',
    icon: ICONS.cloud,
  },
  {
    id: 'rapid',
    name: 'Rapid 转存',
    subtitle: '分享入库 · 115',
    section: 'storage',
    icon: ICONS.rapid,
  },
  {
    id: 'cd2',
    name: 'CloudDrive2',
    subtitle: 'NSFW 离线投递',
    section: 'storage',
    icon: ICONS.cd2,
  },
  {
    id: 'forward',
    name: 'Forward / Rex 订阅桥',
    subtitle: '共享订阅 · MediaHelp · 客户端接入',
    section: 'storage',
    icon: ICONS.forward,
  },
  {
    id: 'hdhive',
    name: 'HDHive',
    subtitle: '账号 · 自动签到',
    section: 'storage',
    icon: ICONS.hive,
  },
]

const SECTION_LABELS: Record<ServiceMeta['section'], string> = {
  media: '媒体源',
  notify: '通知',
  storage: '网盘 / 中继',
}

const STATUS_LABEL: Record<ServiceStatus, string> = {
  ok: '在线',
  err: '失败',
  warn: '注意',
  loading: '检测中',
  idle: '未测试',
}

interface RailRow {
  kind: 'divider' | 'card'
  label?: string
  service?: ServiceMeta
}

const store = useConfigStore()
const { activeService, services, dirtyByServiceMap, deadletterPending } = storeToRefs(store)

// 原生订阅后端下 Forward / Rex 不再连 MediaHelp：副标题和面板标题（ForwardPanel.vue）一样换成原生媒体后端
const caps = useMediaCapabilities()
const nativeReady = useNativeGate()
const nativeForward = computed(() => nativeReady.value && caps.subscriptionBackend === 'native')

function subtitleOf(svc: ServiceMeta): string {
  return svc.id === 'forward' && nativeForward.value
    ? '共享订阅 · 原生媒体后端 · 客户端接入'
    : svc.subtitle
}

const railRef = ref<HTMLElement | null>(null)

const rows = computed<RailRow[]>(() => {
  const out: RailRow[] = []
  let lastSection: ServiceMeta['section'] | null = null
  for (const svc of SERVICES) {
    if (svc.section !== lastSection) {
      out.push({ kind: 'divider', label: SECTION_LABELS[svc.section] })
      lastSection = svc.section
    }
    out.push({ kind: 'card', service: svc })
  }
  return out
})

function statusOf(id: ServiceId): ServiceStatus {
  return services.value[id]?.status ?? 'idle'
}

function metaText(svc: ServiceMeta): string {
  return STATUS_LABEL[statusOf(svc.id)] ?? '未测试'
}

function isDirtyOf(id: ServiceId): boolean {
  return (dirtyByServiceMap.value.get(id) ?? 0) > 0
}

function onPick(id: ServiceId): void {
  if (id === activeService.value) return
  store.setActiveService(id)
}

async function onKeydown(e: KeyboardEvent): Promise<void> {
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
  const cards = SERVICES
  const cur = cards.findIndex((s) => s.id === activeService.value)
  if (cur < 0) return
  e.preventDefault()
  const next = (cur + (e.key === 'ArrowDown' ? 1 : -1) + cards.length) % cards.length
  const nextId = cards[next].id
  store.setActiveService(nextId)
  await nextTick()
  const btn = railRef.value?.querySelector<HTMLButtonElement>(
    `.service-card[data-service="${nextId}"]`,
  )
  btn?.focus()
}
</script>

<template>
  <aside ref="railRef" class="service-rail" aria-label="服务配置">
    <div v-if="$slots.toolbar" class="rail-toolbar">
      <slot name="toolbar" />
    </div>
    <div class="rail-list" role="tablist" aria-label="服务列表" @keydown="onKeydown">
      <template v-for="(row, i) in rows" :key="i">
        <hr v-if="row.kind === 'divider'" class="rail-divider" :data-label="row.label" />
        <button
          v-else-if="row.service"
          type="button"
          class="service-card"
          :class="{
            active: row.service.id === activeService,
            'is-dirty': isDirtyOf(row.service.id),
          }"
          :data-service="row.service.id"
          :data-status="statusOf(row.service.id)"
          role="tab"
          :aria-selected="row.service.id === activeService ? 'true' : 'false'"
          :title="`${row.service.name} · ${metaText(row.service)}`"
          @click="onPick(row.service.id)"
        >
          <span class="svc-icon" v-html="row.service.icon" />
          <span class="svc-text">
            <span class="svc-name">{{ row.service.name }}</span>
            <span class="svc-meta">{{ subtitleOf(row.service) }}</span>
          </span>
          <span class="svc-trail">
            <span
              v-if="row.service.id === 'notifier' && deadletterPending > 0"
              class="svc-alert-count"
              data-role="deadletter-badge"
              :title="`${deadletterPending} 条通知没发出去，打开「通知器」处理`"
              >{{ deadletterPending > 99 ? '99+' : deadletterPending }}</span
            >
            <span class="svc-dirty-dot" aria-hidden="true"></span>
          </span>
        </button>
      </template>
    </div>
  </aside>
</template>

<style scoped>
/* 左侧服务 Rail（原 config.css rail 段迁入，去掉 .legacy-page-config 前缀）。
   .hub-shell 两栏容器留在 config.css；图标经 v-html 注入，用 :deep 穿透 scoped。 */
.service-rail {
  position: sticky;
  top: 84px;
  z-index: var(--z-rail);
  min-width: 0;
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  background: var(--glass-bg);
  backdrop-filter: blur(16px) saturate(1.4);
  -webkit-backdrop-filter: blur(16px) saturate(1.4);
  border: 1px solid var(--border-strong);
  border-radius: 16px;
  box-shadow: var(--shadow-sm);
  /* 扣掉上面的 top 和 .hub-shell 的底部留白（ConfigPage.vue padding-bottom 96px）：
     放不下时滚到底 sticky 会把列表往上顶，工具条钻到顶栏下面 */
  max-height: calc(100dvh - 84px - 96px);
  overflow-y: auto;
  overscroll-behavior-y: auto;
  /* 隐藏滚动条本体，保留滚动能力 */
  scrollbar-width: none;
  -ms-overflow-style: none;
}
.service-rail::-webkit-scrollbar {
  width: 0;
  height: 0;
}
/* 顶部全局动作工具条（重载 / 导入 / 导出）；与服务列表用细分隔线分隔。 */
.rail-toolbar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
}
.rail-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rail-divider {
  border: none;
  margin: 8px 4px 4px;
  height: 16px;
  position: relative;
  color: var(--faint);
}
.rail-divider::before {
  content: attr(data-label);
  position: absolute;
  left: 6px;
  top: 50%;
  transform: translateY(-50%);
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: 0.12em;
  background: transparent;
  padding-right: 6px;
}
.rail-divider::after {
  content: '';
  position: absolute;
  right: 4px;
  left: 60px;
  top: 50%;
  height: 1px;
  background: var(--border);
}
.service-card {
  display: grid;
  grid-template-columns: 32px 1fr auto;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 12px;
  text-align: left;
  transition: all var(--motion-fast) var(--easing);
  color: var(--muted);
  width: 100%;
}
.service-card:hover {
  background: var(--surface-2);
  border-color: var(--border);
  color: var(--text);
}
.service-card.active {
  background: linear-gradient(
    135deg,
    color-mix(in srgb, var(--accent) 12%, transparent),
    color-mix(in srgb, var(--accent-2) 6%, transparent)
  );
  border-color: color-mix(in srgb, var(--accent) 32%, transparent);
  color: var(--text-strong);
  box-shadow: 0 4px 12px color-mix(in srgb, var(--accent) 18%, transparent);
}
.service-card.active .svc-icon {
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: #1a0e07;
}
.svc-icon {
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 9px;
  background: var(--surface-2);
  color: var(--text);
  transition: all var(--motion-fast) var(--easing);
}
.svc-icon :deep(svg) {
  width: 16px;
  height: 16px;
}
.svc-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.svc-name {
  font-size: var(--fs-base);
  font-weight: 600;
  color: inherit;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.svc-meta {
  font-size: 10px;
  color: var(--faint);
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}
.svc-meta::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--state-idle);
  flex-shrink: 0;
}
.service-card[data-status='ok'] .svc-meta::before {
  background: var(--state-success);
  box-shadow: 0 0 4px rgba(34, 197, 94, 0.6);
}
.service-card[data-status='warn'] .svc-meta::before {
  background: var(--state-warning);
  box-shadow: 0 0 4px rgba(245, 158, 11, 0.6);
}
.service-card[data-status='err'] .svc-meta::before {
  background: var(--state-error);
  box-shadow: 0 0 4px rgba(239, 68, 68, 0.6);
}
.service-card[data-status='loading'] .svc-meta::before {
  background: var(--accent);
  animation: pulseDot 1.2s infinite;
}
.svc-trail {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--faint);
  font-size: 10px;
}
/* 「通知器」上没处理的死信条数 */
.svc-alert-count {
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  line-height: 18px;
  text-align: center;
  color: #fff;
  background: var(--state-warning);
  font-variant-numeric: tabular-nums;
}
.svc-dirty-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 70%, transparent);
  display: none;
}
.service-card.is-dirty .svc-dirty-dot {
  display: inline-block;
}
@media (max-width: 920px) {
  .service-rail {
    position: static;
    max-height: none;
    overflow: visible;
    gap: 8px;
    padding: 8px;
  }
  .rail-list {
    flex-direction: row;
    overflow-x: auto;
    overflow-y: hidden;
    gap: 8px;
    padding-bottom: 2px;
  }
  .rail-divider {
    display: none;
  }
  .service-card {
    grid-template-columns: 28px 1fr;
    flex-shrink: 0;
    min-width: 160px;
    padding: 8px 10px;
  }
  .svc-trail {
    display: none;
  }
}
@media (max-width: 480px) {
  .rail-list {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    overflow: visible;
  }
  .service-card {
    min-width: 0;
    min-height: 44px;
  }
  .svc-meta {
    display: none;
  }
}
</style>
