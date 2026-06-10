<script setup lang="ts">
// features/config/components/ServiceRail.vue —— 左侧服务 Rail
// 旧版蓝本：static/admin_config/src/components/serviceRail.js + styles/rail.css
// 区块：aside.service-rail[role=tablist] > hr.rail-divider[data-label] + button.service-card[.active][.is-dirty] (data-service/data-status, role=tab)
//   .service-card > .svc-icon(svg) + .svc-text(.svc-name + .svc-meta) + .svc-trail(.svc-dirty-dot)

import { computed, nextTick, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useConfigStore } from '../store'
import type { ServiceId, ServiceStatus } from '../api'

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
  cd2: svg(
    '<path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/><path d="M9 13l2 2 4-4"/>',
  ),
  hive: svg(
    '<polygon points="12 2 22 8 22 16 12 22 2 16 2 8 12 2"/><line x1="12" y1="2" x2="12" y2="22"/><line x1="2" y1="8" x2="22" y2="16"/><line x1="22" y1="8" x2="2" y2="16"/>',
  ),
}

const SERVICES: ServiceMeta[] = [
  {
    id: 'emby',
    name: 'Emby',
    subtitle: '媒体库元数据 · 通知锚点',
    section: 'media',
    icon: ICONS.emby,
  },
  { id: 'tmdb', name: 'TMDB', subtitle: '影视元数据补全', section: 'media', icon: ICONS.tmdb },
  {
    id: 'webhook',
    name: 'Webhook',
    subtitle: '接入安全 · IP 白名单',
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
    subtitle: 'Cookie · 扫码 · 去重',
    section: 'storage',
    icon: ICONS.cloud,
  },
  {
    id: 'rapid',
    name: 'Rapid 转存',
    subtitle: 'OpenList 秒传 · 回退',
    section: 'storage',
    icon: ICONS.rapid,
  },
  {
    id: 'cd2',
    name: 'CloudDrive2',
    subtitle: 'cd2 投递 · 连接 · 鉴权',
    section: 'storage',
    icon: ICONS.cd2,
  },
  {
    id: 'forward',
    name: 'Forward Bridge',
    subtitle: '转发桥 · MediaHelp · 鉴权',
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
const { activeService, services, dirtyByServiceMap } = storeToRefs(store)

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
  <aside
    ref="railRef"
    class="service-rail"
    role="tablist"
    aria-label="服务列表"
    @keydown="onKeydown"
  >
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
          <span class="svc-meta">{{ row.service.subtitle }}</span>
        </span>
        <span class="svc-trail">
          <span class="svc-dirty-dot" aria-hidden="true"></span>
        </span>
      </button>
    </template>
  </aside>
</template>
