<script setup lang="ts">
// components/HotlistChrome.vue —— 热榜 3 子页共享 chrome
// 统一 hero（MediaHero，含「热榜/去重」模块分段）+ 本模块 tab-seg（不动）+ slot 内容。
// 区块：.legacy-page-hotlist > MediaHero + .tab-seg-wrap(3 tab) + .hl-page > .hl-inner > <slot>

import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useHotlistStore } from '../store'
import MediaHero from '@/features/dedup/components/MediaHero.vue'
import AddSubModal from './AddSubModal.vue'
import type { AddSubscriptionInput } from '../api'
import { loadDeliveryPrefs, type DeliveryPrefs } from '../utils'

const store = useHotlistStore()
const { addModal } = storeToRefs(store)

const route = useRoute()
const router = useRouter()

async function onSubmitAdd(input: AddSubscriptionInput): Promise<void> {
  await store.addSubscription(input)
  store.closeAddModal()
  void store.loadList()
}

const deliveryPrefs = ref<DeliveryPrefs>(loadDeliveryPrefs())

interface TabDef {
  to: string
  label: string
  match: (path: string) => boolean
}
const TABS: TabDef[] = [
  {
    to: '/admin/hotlist',
    label: '我的订阅',
    match: (p) => p === '/admin/hotlist',
  },
  {
    to: '/admin/hotlist/builtins',
    label: '发现榜单',
    match: (p) => p.startsWith('/admin/hotlist/builtins'),
  },
  {
    to: '/admin/hotlist/defaults',
    label: '默认规则',
    match: (p) => p.startsWith('/admin/hotlist/defaults'),
  },
]

function isActive(tab: TabDef): boolean {
  return tab.match(route.path)
}
function gotoTab(tab: TabDef): void {
  if (isActive(tab)) return
  void router.push(tab.to)
}
</script>

<template>
  <div class="legacy-page legacy-page-hotlist">

    <div class="tab-seg-wrap">
      <div class="tab-seg" role="tablist" aria-label="热榜订阅子页面">
        <button
          v-for="tab in TABS"
          :key="tab.to"
          type="button"
          class="tab-seg-btn"
          role="tab"
          :aria-selected="isActive(tab) ? 'true' : 'false'"
          @click="gotoTab(tab)"
        >
          <template v-if="tab.to === '/admin/hotlist'">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
            </svg>
          </template>
          <template v-else-if="tab.to === '/admin/hotlist/builtins'">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="10" />
              <path d="M2 12h20" />
              <path d="M12 2a14.5 14.5 0 0 0 0 20" />
              <path d="M12 2a14.5 14.5 0 0 1 0 20" />
            </svg>
          </template>
          <template v-else>
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M3 6h18" />
              <path d="M7 12h10" />
              <path d="M11 18h6" />
            </svg>
          </template>
          {{ tab.label }}
        </button>
      </div>
    </div>

    <main class="hl-page">
      <div class="hl-inner">
        <div class="page-head">
          <MediaHero />
        </div>
        <slot />
      </div>
    </main>

    <AddSubModal
      :open="addModal.open"
      :pref-chat-id="store.prefChatId"
      :default-rules="store.defaultRules"
      :prefs="deliveryPrefs"
      @close="store.closeAddModal()"
      @submit="onSubmitAdd"
    />
  </div>
</template>

<style scoped>
/* hotlist 页面布局容器私有样式（从 hotlist.css 迁入，去 .legacy-page-hotlist 前缀）。
   .hl-tab-panel 过渡等留全局。 */
.hl-page {
  min-height: calc(100dvh - 65px);
}
.hl-inner {
  max-width: 1400px;
  margin: 0 auto;
  padding: 8px 12px 60px;
}
@media (min-width: 768px) {
  .hl-inner {
    padding: 10px 18px 60px;
  }
}
@media (min-width: 1024px) {
  .hl-inner {
    padding: 10px 24px 60px;
  }
}
@media (min-width: 1280px) {
  .hl-inner {
    padding: 10px 32px 60px;
  }
}
@media (min-width: 1440px) {
  .hl-inner {
    padding: 12px 40px 60px;
  }
}
</style>
