<script setup lang="ts">
// features/hotlist/BuiltinsPage.vue —— Tab2 发现榜单
// 旧版蓝本：templates/pages/admin_hotlist.html section#page-builtins + static/admin_hotlist/src/pages/builtins.js
// 区块：HotlistChrome > builtins-grid(builtin-card * N) + AddSubModal

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useVirtualList } from '@/composables/useVirtualList'

import HotlistChrome from './components/HotlistChrome.vue'
import AddSubModal from './components/AddSubModal.vue'

import { useHotlistStore } from './store'
import { inferMeta, loadDeliveryPrefs, type DeliveryPrefs } from './utils'
import type { AddSubscriptionInput, Builtin } from './api'

import '@/styles/shared-base.css'
import './hotlist.css'

const store = useHotlistStore()
const toast = useToast()
const { confirm } = useConfirm()
const { builtins, addModal } = storeToRefs(store)

const prefs = ref<DeliveryPrefs>(loadDeliveryPrefs())
const addSubmitting = ref(false)

interface Decorated extends Builtin {
  subscribed: boolean
  type: string
  icon: string
}

const decorated = computed<Decorated[]>(() => {
  const sk = store.subscribedKeys()
  return builtins.value.map((b) => {
    const meta = inferMeta(b.key)
    return { ...b, subscribed: sk.has(b.key), type: meta.type, icon: meta.icon }
  })
})
const builtinColumns = ref(1)
const {
  containerRef: virtualBuiltinsContainerRef,
  containerStyle: virtualBuiltinsContainerStyle,
  wrapperStyle: virtualBuiltinsWrapperStyle,
  visibleItems: virtualBuiltins,
} = useVirtualList<Decorated>({
  items: decorated,
  itemHeight: 140,
  itemGap: 14,
  itemsPerRow: builtinColumns,
  overscan: 6,
})
let builtinsResizeObserver: ResizeObserver | null = null

function updateBuiltinColumns(el = virtualBuiltinsContainerRef.value): void {
  if (!el) {
    builtinColumns.value = 1
    return
  }
  const minWidth = 280
  const gap = 14
  const width = el.clientWidth || 0
  builtinColumns.value = Math.max(1, Math.floor((width + gap) / (minWidth + gap)))
}

function bindBuiltinsResizeObserver(el: HTMLElement | null): void {
  builtinsResizeObserver?.disconnect()
  builtinsResizeObserver = null
  if (!el || typeof ResizeObserver === 'undefined') {
    updateBuiltinColumns(el)
    return
  }
  updateBuiltinColumns(el)
  builtinsResizeObserver = new ResizeObserver(() => updateBuiltinColumns(el))
  builtinsResizeObserver.observe(el)
}

async function onQuickSubscribe(item: Decorated): Promise<void> {
  const chatId = store.prefChatId
  if (!chatId) {
    toast.error('缺少 Chat ID，请先配置 TG_CHAT_ID')
    return
  }
  const filters = Object.keys(store.defaultRules || {}).length
    ? { auto_rules: store.defaultRules, notify_new_items: true }
    : undefined
  const input: AddSubscriptionInput = {
    chat_id: chatId,
    list_key: item.key,
    url: item.url,
    mode: prefs.value.mode,
    sub_policy: prefs.value.sub_policy,
    backfill_first: prefs.value.sub_policy === 'paged',
    filters,
  }
  const r = await store.addSubscription(input)
  if (r?.ok === false) {
    toast.error(`订阅失败：${r.detail ?? ''}`)
    return
  }
  toast.success('订阅成功')
  await store.loadList()
}

async function onUnsubscribe(item: Decorated): Promise<void> {
  const sub = store.subs.find((s) => s.list_key === item.key)
  if (!sub) return
  const yes = await confirm({
    title: '取消订阅',
    message: `确定取消「${item.title || item.key}」的订阅？`,
    okText: '取消订阅',
    danger: true,
  })
  if (!yes) return
  const r = await store.removeSubscription(sub.chat_id, sub.list_key)
  if (r?.ok === false) {
    toast.error(`取消失败：${r.detail ?? ''}`)
    return
  }
  toast.success('已取消订阅')
  await store.loadList()
}

async function onSubmitAdd(input: AddSubscriptionInput): Promise<void> {
  if (addSubmitting.value) return
  addSubmitting.value = true
  try {
    const r = await store.addSubscription(input)
    if (r?.ok === false) {
      toast.error(`添加失败：${r.detail ?? ''}`)
      return
    }
    toast.success('添加成功')
    store.closeAddModal()
    await store.loadList()
  } finally {
    addSubmitting.value = false
  }
}

function doubanUrl(item: Decorated): string {
  return item.url ?? `https://m.douban.com/subject_collection/${encodeURIComponent(item.key)}/`
}

onMounted(() => {
  void store.loadList()
})
onBeforeUnmount(() => {
  builtinsResizeObserver?.disconnect()
  builtinsResizeObserver = null
  store.dispose()
})
watch(virtualBuiltinsContainerRef, bindBuiltinsResizeObserver, { flush: 'post' })
</script>

<template>
  <HotlistChrome>
    <section class="hl-tab-panel" role="tabpanel" aria-labelledby="tab-builtins">
      <div v-if="store.error" class="empty-state">
        <h2>加载失败</h2>
        <p>{{ store.error }}</p>
        <button type="button" class="btn btn-secondary" @click="store.loadList()">重试</button>
      </div>
      <div v-else-if="store.loading && !store.ready" class="empty-state">
        <h2>加载中…</h2>
      </div>
      <div v-else-if="!decorated.length" class="empty-state">
        <h2>暂无内置榜单</h2>
        <p>后端 builtins 暂未返回数据</p>
      </div>
      <div
        v-else
        id="builtinsGrid"
        ref="virtualBuiltinsContainerRef"
        class="builtins-grid builtins-grid-virtual"
        :style="virtualBuiltinsContainerStyle"
      >
        <div :style="virtualBuiltinsWrapperStyle">
          <article
            v-for="{ data: item } in virtualBuiltins"
            :key="item.key"
            class="builtin-card"
            :class="{ subscribed: item.subscribed }"
          >
            <div class="builtin-card-header">
              <div class="builtin-icon" aria-hidden="true">
                <svg
                  v-if="item.icon === 'film'"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <rect x="2" y="2" width="20" height="20" rx="2" ry="2" />
                  <line x1="7" y1="2" x2="7" y2="22" />
                  <line x1="17" y1="2" x2="17" y2="22" />
                  <line x1="2" y1="12" x2="22" y2="12" />
                  <line x1="2" y1="7" x2="7" y2="7" />
                  <line x1="2" y1="17" x2="7" y2="17" />
                  <line x1="17" y1="17" x2="22" y2="17" />
                  <line x1="17" y1="7" x2="22" y2="7" />
                </svg>
                <svg
                  v-else-if="item.icon === 'tv'"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <rect x="2" y="7" width="20" height="15" rx="2" ry="2" />
                  <polyline points="17 2 12 7 7 2" />
                </svg>
                <svg
                  v-else-if="item.icon === 'book'"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
                  <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
                </svg>
                <svg
                  v-else
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <path
                    d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"
                  />
                </svg>
              </div>
              <div class="builtin-info">
                <div class="builtin-title" :title="item.title">{{ item.title || item.key }}</div>
                <div class="builtin-key">{{ item.key }}</div>
              </div>
              <span v-if="item.subscribed" class="builtin-badge subscribed">已订阅</span>
              <span v-else class="builtin-badge available">{{ item.type }}</span>
            </div>
            <div class="builtin-actions">
              <button
                v-if="item.subscribed"
                type="button"
                class="btn btn-secondary btn-sm"
                @click="onUnsubscribe(item)"
              >
                取消订阅
              </button>
              <button
                v-else
                type="button"
                class="btn btn-primary btn-sm"
                @click="onQuickSubscribe(item)"
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <line x1="12" y1="5" x2="12" y2="19" />
                  <line x1="5" y1="12" x2="19" y2="12" />
                </svg>
                订阅
              </button>
              <a
                class="btn btn-ghost btn-sm"
                :href="doubanUrl(item)"
                target="_blank"
                rel="noopener noreferrer"
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                  <polyline points="15 3 21 3 21 9" />
                  <line x1="10" y1="14" x2="21" y2="3" />
                </svg>
                查看豆瓣
              </a>
            </div>
          </article>
        </div>
      </div>
    </section>

    <AddSubModal
      :open="addModal.open"
      :pref-chat-id="store.prefChatId"
      :default-rules="store.defaultRules"
      :prefs="prefs"
      :submitting="addSubmitting"
      @close="store.closeAddModal()"
      @submit="onSubmitAdd"
    />
  </HotlistChrome>
</template>

<style scoped>
/* 发现榜单卡私有样式（原 hotlist.css builtins 段 .builtins-grid* / .builtin-* 迁入，去 .legacy-page-hotlist 前缀）。
   .btn* / .empty-state / .chip 为共享原子留全局；--hl-builtin-min 为全局 token。
   .builtins-grid-virtual > div 命中本模板直接渲染的 wrapper div，scoped data-v 可命中，无需 :deep()。 */
.builtins-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 14px;
}
/* 虚拟滚动容器 */
.builtins-grid-virtual {
  display: block;
  width: 100%;
}
.builtins-grid-virtual > div {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(var(--hl-builtin-min), 1fr));
  gap: 14px;
}
.builtin-card {
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  padding: 16px;
  min-height: 140px; /* 固定最小高度，与 CARD_HEIGHT 一致 */
  display: flex;
  flex-direction: column;
  gap: 14px;
  transition: all var(--motion-fast) var(--easing);
}
.builtin-card:hover {
  transform: translateY(-2px);
  border-color: var(--border-strong);
  box-shadow: var(--shadow-md);
}
.builtin-card.subscribed {
  border-color: color-mix(in srgb, var(--accent) 35%, transparent);
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--accent) 4%, transparent), color-mix(in srgb, var(--accent-2) 2%, transparent)), var(--surface-1);
}
.builtin-card-header {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.builtin-icon {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-sm);
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 14%, transparent), color-mix(in srgb, var(--accent-2) 8%, transparent));
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--accent-text);
  flex-shrink: 0;
}
.builtin-icon svg {
  width: 18px;
  height: 18px;
}
.builtin-info {
  min-width: 0;
  flex: 1;
}
.builtin-title {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.builtin-key {
  font-size: var(--fs-xs);
  color: var(--faint);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  margin-top: 2px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.builtin-badge {
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 1.4;
  flex-shrink: 0;
}
.builtin-badge.available {
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--border);
  color: var(--muted);
}
.builtin-badge.subscribed {
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--accent) 32%, transparent);
  color: var(--accent-text);
}
.builtin-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}
@media (min-width: 768px) {
  .builtins-grid {
    grid-template-columns: repeat(auto-fill, minmax(var(--hl-builtin-min), 1fr));
  }
}
</style>
