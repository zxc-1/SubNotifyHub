<script setup lang="ts">
// features/hotlist/MySubsPage.vue —— Tab1 我的订阅
// 旧版蓝本：templates/pages/admin_hotlist.html section#page-mysubs + static/admin_hotlist/src/pages/mysubs.js
// 区块：HotlistChrome > filter-bar(search + 3 chip + clear) + sub-grid(SubCard) + ItemsDrawer + EditRulesModal

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'

import HotlistChrome from './components/HotlistChrome.vue'
import SubCard from './components/SubCard.vue'
import ItemsDrawer from './components/ItemsDrawer.vue'
import EditRulesModal from './components/EditRulesModal.vue'

import { useHotlistStore } from './store'
import { getListTitle } from './utils'
import type { Subscription } from './api'

import '@/styles/shared-base.css'
import './hotlist.css'

const store = useHotlistStore()
const toast = useToast()
const { confirm } = useConfirm()
const router = useRouter()

const { subs, builtins, snapshots, filters, drawer, editing } = storeToRefs(store)

interface ChipOpt {
  value: string
  label: string
}

const STATUS_OPTS: ChipOpt[] = [
  { value: 'active', label: '活跃' },
  { value: 'paused', label: '已暂停' },
  { value: 'error', label: '异常' },
]
const MEDIA_OPTS: ChipOpt[] = [
  { value: 'movie', label: '电影' },
  { value: 'tv', label: '剧集' },
]
const MODE_OPTS: ChipOpt[] = [
  { value: 'incremental', label: '增量' },
  { value: 'digest', label: '每日摘要' },
]

const openChip = ref<'' | 'status' | 'media' | 'mode'>('')

function toggleChip(key: 'status' | 'media' | 'mode'): void {
  openChip.value = openChip.value === key ? '' : key
}
function pickChip(key: 'status' | 'media' | 'mode', value: string): void {
  const cur = filters.value[key]
  if (cur === value) {
    filters.value[key] = '' as never
  } else {
    filters.value[key] = value as never
  }
  openChip.value = ''
}
function chipLabel(key: 'status' | 'media' | 'mode', opts: ChipOpt[], head: string): string {
  const v = filters.value[key]
  if (!v) return `${head}: 不限`
  const o = opts.find((x) => x.value === v)
  return `${head}: ${o ? o.label : '不限'}`
}
function chipHasValue(key: 'status' | 'media' | 'mode'): boolean {
  return Boolean(filters.value[key])
}
function clearFilters(): void {
  store.resetFilters()
  openChip.value = ''
}

function onDocClick(e: MouseEvent): void {
  if (!openChip.value) return
  const t = e.target as HTMLElement | null
  if (!t || !t.closest('.filter-chip')) {
    openChip.value = ''
  }
}
onMounted(() => {
  document.addEventListener('click', onDocClick)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocClick)
})

const filtered = computed<Subscription[]>(() => {
  const q = (filters.value.search || '').toLowerCase()
  return subs.value.filter((sub) => {
    const f = sub.filters ?? {}
    const rules = f.auto_rules ?? {}
    const snap = snapshots.value[sub.list_key]
    if (q) {
      const title = getListTitle(sub.list_key, snap, builtins.value).toLowerCase()
      if (!title.includes(q) && !sub.list_key.toLowerCase().includes(q)) return false
    }
    if (filters.value.status === 'active' && f.notify_new_items === false) return false
    if (filters.value.status === 'paused' && f.notify_new_items !== false) return false
    if (
      filters.value.status === 'error' &&
      !(snap && Number(snap.last_error_ts ?? 0) > Number(snap.last_success_ts ?? 0))
    )
      return false
    if (filters.value.media && rules.media !== filters.value.media) return false
    if (filters.value.mode && (sub.mode || 'incremental') !== filters.value.mode) return false
    return true
  })
})

async function onBackfill(sub: Subscription): Promise<void> {
  const r = await store.backfillNext(sub.chat_id, sub.list_key)
  if (r?.ok === false) {
    toast.error(`补抓失败：${r.detail ?? ''}`)
    return
  }
  toast.success('补抓已触发')
  await store.loadList()
}

async function onDelete(sub: Subscription): Promise<void> {
  const title = getListTitle(sub.list_key, snapshots.value[sub.list_key], builtins.value)
  const yes = await confirm({
    title: '删除订阅',
    message: `确定删除「${title}」的订阅？此操作不可撤销。`,
    okText: '删除',
    danger: true,
  })
  if (!yes) return
  const r = await store.removeSubscription(sub.chat_id, sub.list_key)
  if (r?.ok === false) {
    toast.error(`删除失败：${r.detail ?? ''}`)
    return
  }
  toast.success('已删除')
  await store.loadList()
}

function onEditRules(sub: Subscription): void {
  store.openEditing(sub.list_key, sub.chat_id)
}
function onViewItems(sub: Subscription): void {
  store.openDrawer(sub.list_key, sub.chat_id)
}
function onGotoDefaults(): void {
  void router.push('/admin/hotlist/defaults')
}

const editingSub = computed<Subscription | null>(() => {
  if (!editing.value.open || !editing.value.listKey) return null
  return (
    subs.value.find(
      (s) => s.list_key === editing.value.listKey && s.chat_id === editing.value.chatId,
    ) ?? null
  )
})

const editingTitle = computed(() => {
  if (!editingSub.value) return ''
  return getListTitle(
    editingSub.value.list_key,
    snapshots.value[editingSub.value.list_key],
    builtins.value,
  )
})

const drawerSnapshot = computed(() => {
  if (!drawer.value.open || !drawer.value.listKey) return null
  return snapshots.value[drawer.value.listKey] ?? null
})
const drawerTitle = computed(() => {
  if (!drawer.value.listKey) return ''
  return getListTitle(drawer.value.listKey, drawerSnapshot.value, builtins.value)
})

async function onSaveRules(patch: Parameters<typeof store.patchSubscription>[2]): Promise<void> {
  if (!editingSub.value) return
  const r = await store.patchSubscription(
    editingSub.value.chat_id,
    editingSub.value.list_key,
    patch,
  )
  if (r?.ok === false) {
    toast.error(`保存失败：${r.detail ?? ''}`)
    return
  }
  toast.success('规则已保存')
  store.closeEditing()
  await store.loadList()
}

watch(
  () => store.degradedDetail,
  (v) => {
    if (v) toast.warn(v)
  },
)

onMounted(() => {
  void store.loadList()
})
onBeforeUnmount(() => {
  store.dispose()
})
</script>

<template>
  <HotlistChrome>
    <section class="hl-tab-panel" role="tabpanel" aria-labelledby="tab-mysubs">
      <div class="filter-bar" id="mysubsFilterBar">
        <input
          v-model="filters.search"
          type="search"
          class="filter-bar-search"
          placeholder="搜索订阅…"
          aria-label="搜索订阅"
        />

        <div
          class="filter-chip"
          :class="{ open: openChip === 'status', 'has-value': chipHasValue('status') }"
          role="button"
          aria-haspopup="listbox"
          :aria-expanded="openChip === 'status' ? 'true' : 'false'"
          @click.stop="toggleChip('status')"
        >
          <span class="fc-label">{{ chipLabel('status', STATUS_OPTS, '状态') }}</span>
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            aria-hidden="true"
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
          <div class="popover" role="listbox" @click.stop>
            <button
              v-for="o in STATUS_OPTS"
              :key="o.value"
              type="button"
              class="popover-item"
              :class="{ active: filters.status === o.value }"
              role="option"
              :aria-selected="filters.status === o.value ? 'true' : 'false'"
              @click="pickChip('status', o.value)"
            >
              {{ o.label }}
            </button>
          </div>
        </div>

        <div
          class="filter-chip"
          :class="{ open: openChip === 'media', 'has-value': chipHasValue('media') }"
          role="button"
          aria-haspopup="listbox"
          :aria-expanded="openChip === 'media' ? 'true' : 'false'"
          @click.stop="toggleChip('media')"
        >
          <span class="fc-label">{{ chipLabel('media', MEDIA_OPTS, '媒体') }}</span>
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            aria-hidden="true"
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
          <div class="popover" role="listbox" @click.stop>
            <button
              v-for="o in MEDIA_OPTS"
              :key="o.value"
              type="button"
              class="popover-item"
              :class="{ active: filters.media === o.value }"
              role="option"
              :aria-selected="filters.media === o.value ? 'true' : 'false'"
              @click="pickChip('media', o.value)"
            >
              {{ o.label }}
            </button>
          </div>
        </div>

        <div
          class="filter-chip"
          :class="{ open: openChip === 'mode', 'has-value': chipHasValue('mode') }"
          role="button"
          aria-haspopup="listbox"
          :aria-expanded="openChip === 'mode' ? 'true' : 'false'"
          @click.stop="toggleChip('mode')"
        >
          <span class="fc-label">{{ chipLabel('mode', MODE_OPTS, '模式') }}</span>
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            aria-hidden="true"
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
          <div class="popover" role="listbox" @click.stop>
            <button
              v-for="o in MODE_OPTS"
              :key="o.value"
              type="button"
              class="popover-item"
              :class="{ active: filters.mode === o.value }"
              role="option"
              :aria-selected="filters.mode === o.value ? 'true' : 'false'"
              @click="pickChip('mode', o.value)"
            >
              {{ o.label }}
            </button>
          </div>
        </div>

        <button type="button" class="filter-bar-clear" @click="clearFilters">清空</button>
      </div>

      <div v-if="store.error" class="empty-state">
        <h2>加载失败</h2>
        <p>{{ store.error }}</p>
        <button type="button" class="btn btn-secondary" @click="store.loadList()">重试</button>
      </div>
      <div v-else-if="store.loading && !store.ready" class="empty-state">
        <h2>加载中…</h2>
      </div>
      <div v-else-if="!subs.length" class="empty-state" id="mysubsEmpty">
        <svg
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          viewBox="0 0 24 24"
          aria-hidden="true"
        >
          <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
        </svg>
        <h2>暂无订阅</h2>
        <p>从「发现榜单」中选择感兴趣的榜单订阅</p>
      </div>
      <div v-else-if="!filtered.length" class="empty-state">
        <h2>没有匹配的订阅</h2>
        <p>调整顶部筛选条件后再试</p>
      </div>
      <div v-else class="sub-grid" id="subsGrid">
        <SubCard
          v-for="sub in filtered"
          :key="`${sub.chat_id}:${sub.list_key}`"
          :sub="sub"
          :snapshot="store.snapshotFor(sub.list_key) ?? null"
          :ignore-count="store.ignoreCountFor(sub.chat_id, sub.list_key)"
          :builtins="builtins"
          @backfill="onBackfill"
          @edit-rules="onEditRules"
          @view-items="onViewItems"
          @delete="onDelete"
          @goto-defaults="onGotoDefaults"
        />
      </div>
    </section>

    <ItemsDrawer
      :open="drawer.open"
      :title="drawerTitle"
      :snapshot="drawerSnapshot"
      @close="store.closeDrawer()"
    />
    <EditRulesModal
      :open="editing.open"
      :sub="editingSub"
      :title="editingTitle"
      @close="store.closeEditing()"
      @save="onSaveRules"
    />
  </HotlistChrome>
</template>

<style scoped>
/* 我的订阅网格容器私有样式（原 hotlist.css subCard 段 .sub-grid + responsive ≥768px 迁入，去 .legacy-page-hotlist 前缀）。
   .sub-grid 在本页 HotlistChrome slot 内（无 Teleport）；卡片本体样式见 SubCard.vue scoped。
   --hl-card-w-min 由 hotlist.css tokens 段全局提供，继承正常。 */
.sub-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 16px;
}
@media (min-width: 768px) {
  .sub-grid {
    grid-template-columns: repeat(auto-fill, minmax(var(--hl-card-w-min), 1fr));
  }
}
</style>
