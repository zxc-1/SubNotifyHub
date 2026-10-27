<script setup lang="ts">
// features/hotlist/MySubsPage.vue —— Tab1 我的订阅
// 旧版蓝本：templates/pages/admin_hotlist.html section#page-mysubs + static/admin_hotlist/src/pages/mysubs.js
// 区块：HotlistChrome > filter-bar(search + 3 chip + clear) + sub-grid(SubCard) + ItemsDrawer + EditRulesModal

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDebouncedSync } from '@/composables/useDebouncedSync'

import HotlistChrome from './components/HotlistChrome.vue'
import Icon from '@/components/Icon.vue'
import EmptyState from '@/components/EmptyState.vue'
import Button from '@/components/Button.vue'
import SubCard from './components/SubCard.vue'
import ItemsDrawer from './components/ItemsDrawer.vue'
import EditRulesModal from './components/EditRulesModal.vue'

import { useHotlistStore } from './store'
import { getListTitle, slicePage } from './utils'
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

// 搜索框防抖写回 store（经 setFilterSearch 重置到第一页），避免每次击键触发 filtered 重算
const { model: searchModel, flush: flushSearch } = useDebouncedSync(
  () => filters.value.search || '',
  (v) => {
    store.setFilterSearch(v)
  },
  300,
)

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
  store.setSubsPage(1) // 筛选变化回到第一页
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

// 分页（卡片变高不能虚拟化，改分页；store 持页码，组件切片）
const { subsPage, subsPageSize } = storeToRefs(store)
const subsTotalPages = computed(() =>
  Math.max(1, Math.ceil(filtered.value.length / Math.max(1, subsPageSize.value))),
)
const pagedSubs = computed<Subscription[]>(() =>
  slicePage(filtered.value, subsPage.value, subsPageSize.value),
)
// 当前页超出范围（删订阅/筛选致总页数变小）时夹回
watch(subsTotalPages, (tp) => {
  if (subsPage.value > tp) store.setSubsPage(tp)
})
// 省略号分页序列：首尾 + 当前页邻域
const pageList = computed<Array<number | '…'>>(() => {
  const total = subsTotalPages.value
  const cur = subsPage.value
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const out: Array<number | '…'> = [1]
  const lo = Math.max(2, cur - 1)
  const hi = Math.min(total - 1, cur + 1)
  if (lo > 2) out.push('…')
  for (let p = lo; p <= hi; p++) out.push(p)
  if (hi < total - 1) out.push('…')
  out.push(total)
  return out
})
function gotoSubsPage(p: number | '…'): void {
  if (p === '…') return
  store.setSubsPage(p)
}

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
function goToBuiltins(): void {
  void router.push('/admin/hotlist/builtins')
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
          v-model="searchModel"
          type="search"
          class="filter-bar-search"
          placeholder="搜索订阅…"
          aria-label="搜索订阅"
          @change="flushSearch"
          @keydown.enter.prevent="flushSearch"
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
          <Icon name="caret" />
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
          <Icon name="caret" />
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
          <Icon name="caret" />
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
        <!-- 用豆瓣片单链接添加内置榜单以外的订阅；弹窗由 HotlistChrome 统一挂载 -->
        <button type="button" class="btn btn-secondary btn-sm" @click="store.openAddModal()">
          添加订阅
        </button>
      </div>

      <div v-if="store.error" class="empty-state">
        <h2>加载失败</h2>
        <p>{{ store.error }}</p>
        <button type="button" class="btn btn-secondary" @click="store.loadList()">重试</button>
      </div>
      <div v-else-if="store.loading && !store.ready" class="empty-state">
        <h2>加载中…</h2>
      </div>
      <EmptyState
        v-else-if="!subs.length"
        id="mysubsEmpty"
        icon="star"
        title="暂无订阅"
        description="从「发现榜单」中挑选感兴趣的榜单，一键订阅后即可自动追更推送"
      >
        <Button variant="primary" size="sm" @click="goToBuiltins">去发现榜单 →</Button>
      </EmptyState>
      <EmptyState
        v-else-if="!filtered.length"
        icon="search"
        title="没有匹配的订阅"
        description="调整顶部筛选条件后再试"
      >
        <Button variant="secondary" size="sm" @click="clearFilters">清空筛选</Button>
      </EmptyState>
      <div v-else class="sub-grid" id="subsGrid">
        <SubCard
          v-for="sub in pagedSubs"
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
      <div v-if="filtered.length > 0 && subsTotalPages > 1" class="hl-pager" id="subsPager">
        <button
          class="hl-pager-btn"
          type="button"
          :disabled="subsPage <= 1"
          aria-label="上一页"
          @click="gotoSubsPage(subsPage - 1)"
        >
          ‹
        </button>
        <template v-for="(p, i) in pageList" :key="i">
          <button
            v-if="p !== '…'"
            class="hl-pager-btn"
            type="button"
            :class="{ active: p === subsPage }"
            @click="gotoSubsPage(p)"
          >
            {{ p }}
          </button>
          <span v-else class="hl-pager-ellipsis">…</span>
        </template>
        <button
          class="hl-pager-btn"
          type="button"
          :disabled="subsPage >= subsTotalPages"
          aria-label="下一页"
          @click="gotoSubsPage(subsPage + 1)"
        >
          ›
        </button>
        <span class="hl-pager-info">共 {{ filtered.length }} 条 · {{ subsTotalPages }} 页</span>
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

/* Tab1 顶部筛选条（原 hotlist.css filterBar 段迁入，去 .legacy-page-hotlist 前缀）。
   .filter-bar / .filter-bar-search / .filter-chip / .filter-bar-clear 及内联 .popover / .popover-item
   均在本页 filter-bar 模板内（三个 filter-chip 各含一个 popover）。popover 与 dedup 同名但各自独立。
   z-index token（--z-filter-bar / --z-filter-chip-open / --z-popover）与玻璃态 token 由全局提供。 */
.filter-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: nowrap;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  margin-bottom: 14px;
  padding: 10px 12px 16px;
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-sm);
  position: relative;
  z-index: var(--z-filter-bar);
}
.filter-bar-search {
  flex: 1;
  min-width: 180px;
  height: 32px;
  padding: 0 12px 0 32px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  font-size: var(--fs-base);
  font-family: inherit;
  background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 24 24' fill='none' stroke='%23b3b3b3' stroke-width='2'><circle cx='11' cy='11' r='8'/><path d='M21 21l-4.35-4.35'/></svg>");
  background-repeat: no-repeat;
  background-position: 10px center;
  transition: all var(--motion-fast) var(--easing);
}
.filter-bar-search:focus {
  outline: none;
  border-color: var(--accent);
  background-color: rgba(255, 255, 255, 0.05);
}
:root[data-theme='light'] .filter-bar-search {
  background-color: #fff;
}
.filter-chip {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--muted);
  font-size: var(--fs-base);
  cursor: pointer;
  transition: all var(--motion-fast) var(--easing);
  z-index: var(--z-filter-bar);
}
.filter-chip:hover {
  background: rgba(255, 255, 255, 0.06);
  border-color: var(--border-strong);
  color: var(--text);
}
.filter-chip.has-value {
  color: var(--accent-text);
  border-color: color-mix(in srgb, var(--accent) 40%, transparent);
  background: color-mix(in srgb, var(--accent) 8%, transparent);
}
.filter-chip.open {
  z-index: var(--z-filter-chip-open);
}
.filter-chip svg {
  width: 12px;
  height: 12px;
}
.filter-bar-clear {
  background: transparent;
  border: none;
  color: var(--faint);
  font-size: var(--fs-sm);
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: all var(--motion-fast) var(--easing);
}
.filter-bar-clear:hover {
  color: var(--state-error);
  background: rgba(239, 68, 68, 0.08);
}
/* popover（与 dedup 同名，各自独立） */
.popover {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  min-width: 180px;
  padding: 6px;
  background: var(--glass-bg-strong);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-lg);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  z-index: var(--z-popover);
  display: none;
  flex-direction: column;
  gap: 2px;
}
.filter-chip.open .popover {
  display: flex;
}
.popover-item {
  height: 32px;
  padding: 0 10px;
  border-radius: 6px;
  font-size: var(--fs-base);
  color: var(--muted);
  text-align: left;
  border: none;
  background: transparent;
  cursor: pointer;
  transition: all var(--motion-fast) var(--easing);
}
.popover-item:hover {
  background: rgba(255, 255, 255, 0.06);
  color: var(--text);
}
.popover-item.active {
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  color: var(--accent-text);
}
:root[data-theme='light'] .popover-item:hover {
  background: rgba(15, 23, 42, 0.05);
}
@media (min-width: 768px) {
  .filter-bar {
    flex-wrap: wrap;
    overflow-x: visible;
    padding: 10px 12px;
  }
}

/* 订阅列表分页器（与海报墙视觉一致；hl- 前缀避免与全局 .pager 冲突） */
.hl-pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 20px;
}
.hl-pager-btn {
  position: relative;
  min-width: 36px;
  height: 36px;
  padding: 0 10px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  font-size: var(--fs-base);
  transition: all var(--motion-fast) var(--easing);
}
.hl-pager-btn:hover:not(:disabled):not(.active) {
  background: var(--surface-3);
  border-color: var(--border-strong);
}
.hl-pager-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.hl-pager-btn.active {
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  border-color: transparent;
  color: var(--text-on-accent);
  font-weight: 600;
}
.hl-pager-ellipsis {
  color: var(--muted);
  padding: 0 4px;
}
.hl-pager-info {
  margin-left: 8px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
</style>
