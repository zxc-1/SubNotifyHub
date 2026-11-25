<script setup lang="ts">
// features/rapid/RapidTasksPage.vue —— 秒传任务
// 「全部」分三区，各区按状态单独向后端取数、各自「加载更多」（store.sections）：
//   进行中：紧凑行，同一批量聚合成一行；需要处理：失败 / 等待确认卡片；最近完成：海报网格。
// 只看一种状态时只显示对应的区。页头：齿轮直达配置页的秒传面板，主按钮「新建转存」。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import EmptyState from '@/components/EmptyState.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import MediaShell from '@/features/media/components/MediaShell.vue'
import { useRapidStore } from './store'
import type { StatusFilter } from './types'
import type { SectionKey } from './utils'
import { groupActive } from './rapidView'
import RapidAttentionCard from './components/RapidAttentionCard.vue'
import RapidBatchRow from './components/RapidBatchRow.vue'
import RapidDoneItem from './components/RapidDoneItem.vue'
import RapidNewTransferDrawer from './components/RapidNewTransferDrawer.vue'
import RapidRunRow from './components/RapidRunRow.vue'
import RapidSection from './components/RapidSection.vue'
import RapidTaskDetail from './components/RapidTaskDetail.vue'

// 详情抽屉（RapidTaskDetail）还用 legacy 的 .btn / .chip：抽屉根节点带 .legacy-page，样式来自 shared-base.css
import '@/styles/shared-base.css'
import './rapid.css'

const store = useRapidStore()
const toast = useToast()
const { confirm } = useConfirm()
const { list, sections, media, batchViews, tabCounts } = storeToRefs(store)

const FILTERS: Array<{ key: StatusFilter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'running', label: '进行中' },
  { key: 'waiting', label: '待确认' },
  { key: 'failed', label: '失败' },
  { key: 'success', label: '已入库' },
]
// 只有需要用户动手的两类在有货时上色
function filterTone(key: StatusFilter): string | undefined {
  if (key === 'waiting' && tabCounts.value.waiting > 0) return 'tone-warn'
  if (key === 'failed' && tabCounts.value.failed > 0) return 'tone-err'
  return undefined
}

// 「全部」时三区各有名字；只看一种状态时区名就是那个筛选
const SECTION_TITLE: Record<SectionKey, string> = { active: '进行中', attention: '需要处理', done: '最近完成' }
const SECTION_EMPTY: Record<SectionKey, string> = { active: '没有进行中的任务', attention: '没有需要处理的任务', done: '还没有完成的任务' }
const FILTER_TITLE: Record<Exclude<StatusFilter, 'all'>, string> = { running: '进行中', waiting: '待确认', failed: '失败', success: '已入库' }
const FILTER_EMPTY: Record<Exclude<StatusFilter, 'all'>, string> = {
  running: '没有进行中的任务',
  waiting: '没有等待确认的任务',
  failed: '没有失败的任务',
  success: '还没有已入库的任务',
}

// 「全部」里空的区不显示（有下一页的除外）；只看一种状态时总是显示那一区，空了写明是哪一类没有
function emptyText(key: SectionKey): string {
  const f = list.value.filter
  const q = list.value.query
  if (!q) return f === 'all' ? SECTION_EMPTY[key] : FILTER_EMPTY[f]
  return `没有名字含「${q}」的${f === 'all' ? SECTION_TITLE[key] : FILTER_TITLE[f]}任务`
}
const viewSections = computed(() => {
  const f = list.value.filter
  return sections.value
    .filter((s) => f !== 'all' || s.items.length > 0 || s.hasMore)
    .map((s) => ({
      ...s,
      title: f === 'all' ? SECTION_TITLE[s.key] : FILTER_TITLE[f],
      emptyText: emptyText(s.key),
    }))
})

// 按名字搜索：输入停顿 350ms 再搜，回车立刻搜；清空按钮和空状态里的「清空搜索」同一个入口
const SEARCH_DEBOUNCE_MS = 350
const searchText = ref(list.value.query)
let searchTimer: ReturnType<typeof setTimeout> | null = null
function cancelSearchTimer(): void {
  if (searchTimer != null) {
    clearTimeout(searchTimer)
    searchTimer = null
  }
}
function flushSearch(): void {
  cancelSearchTimer()
  void store.setQuery(searchText.value)
}
function clearSearch(): void {
  cancelSearchTimer()
  searchText.value = ''
  void store.setQuery('')
}
watch(searchText, (text) => {
  if (text.trim() === list.value.query) return cancelSearchTimer()
  cancelSearchTimer()
  searchTimer = setTimeout(flushSearch, SEARCH_DEBOUNCE_MS)
})
const nothing = computed(() => list.value.filter === 'all' && viewSections.value.length === 0)
const activeEntries = computed(() => groupActive(sections.value.find((s) => s.key === 'active')?.items ?? []))

// 页头 tab 的呼吸点：有在跑的任务（等待确认是要用户处理，计数里本来就分开）
const rapidLive = computed(() => tabCounts.value.running > 0)

const newOpen = ref(false)

// 正在操作的任务：按钮置灰，避免连点
const busyIds = ref(new Set<string>())
async function run(taskId: string, action: () => Promise<unknown>, ok: string, fail: string): Promise<void> {
  busyIds.value.add(taskId)
  try {
    await action()
    toast.success(ok)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : fail)
  } finally {
    busyIds.value.delete(taskId)
  }
}

function onRetry(taskId: string): Promise<void> {
  return run(taskId, () => store.retryTask(taskId), '已重新发起任务', '重试失败')
}
function onCancel(taskId: string): Promise<void> {
  return run(taskId, () => store.cancelTask(taskId), '已请求取消', '取消失败')
}
// 继续入库、删除记录与详情抽屉里同一套确认文案
async function onConfirm(taskId: string): Promise<void> {
  const ok = await confirm({
    title: '继续入库？',
    message: '继续后将先尝试 115 秒传；未命中则通过 PowerList 传输。',
    okText: '继续入库',
  })
  if (ok) await run(taskId, () => store.confirmTask(taskId), '已确认，任务将继续入库', '确认失败')
}
async function onDelete(taskId: string): Promise<void> {
  const ok = await confirm({
    title: '删除失败记录？',
    message: '只删除本地失败记录，不会删除网盘文件',
    okText: '删除记录',
    danger: true,
  })
  if (ok) await run(taskId, () => store.deleteTask(taskId), '已删除失败记录', '删除失败')
}

onMounted(() => {
  void store.loadTasks()
})
onBeforeUnmount(() => {
  cancelSearchTimer()
  store.dispose()
})
</script>

<template>
  <main class="m-page rapid-page">
    <div class="m-page-inner">
      <MediaShell :live="{ rapid: rapidLive }">
        <template #actions>
          <RouterLink to="/admin/config?service=rapid" class="m-btn m-btn-ghost rapid-icon-btn" aria-label="秒传来源配置" title="秒传来源配置"><Icon name="sliders" :size="16" /></RouterLink>
          <button type="button" class="m-btn m-btn-primary" data-test="new-transfer" @click="newOpen = true"><Icon name="plus" :size="15" />新建转存</button>
        </template>
      </MediaShell>

      <div class="m-toolbar rapid-toolbar">
        <div class="rapid-qf-group" role="group" aria-label="按状态筛选">
          <button
            v-for="f in FILTERS"
            :key="f.key"
            type="button"
            class="m-qf"
            :class="[{ 'is-active': list.filter === f.key }, filterTone(f.key)]"
            :aria-pressed="list.filter === f.key"
            @click="store.setFilter(f.key)"
          >
            {{ f.label }}<span class="m-qf-n m-num">{{ tabCounts[f.key] }}</span>
          </button>
        </div>
        <span class="m-spacer" />
        <label class="m-search rapid-search">
          <Icon name="search" :size="15" />
          <input v-model="searchText" type="search" data-test="rapid-search" placeholder="搜索文件名或路径" aria-label="按名字搜索转存任务" autocomplete="off" spellcheck="false" @keydown.enter.prevent="flushSearch" />
          <button v-if="searchText || list.query" type="button" class="rapid-search-clear" data-test="rapid-search-clear" aria-label="清空搜索" @click="clearSearch"><Icon name="x" :size="13" /></button>
        </label>
      </div>

      <ErrorCard v-if="list.error" :message="list.error" :retry="() => store.loadTasks()" />
      <LoadingCard v-if="list.loading && !list.loaded" message="加载任务列表…" />
      <template v-else-if="list.loaded">
        <EmptyState v-if="nothing && list.query" class="rapid-empty" icon="search" :title="`没有名字含「${list.query}」的任务`" description="搜索只看文件名和路径；可以换个关键词，或清空搜索看全部任务。">
          <button type="button" class="m-btn m-btn-ghost m-btn-sm" @click="clearSearch">清空搜索</button>
        </EmptyState>
        <EmptyState v-else-if="nothing" class="rapid-empty" icon="link" title="还没有转存任务" description="粘贴网盘分享链接新建转存，或者在 Telegram 机器人里发送分享链接；提交后任务会出现在这里。">
          <button type="button" class="m-btn m-btn-primary m-btn-sm" @click="newOpen = true"><Icon name="plus" :size="14" />新建转存</button>
        </EmptyState>

        <RapidSection
          v-for="s in viewSections"
          :key="s.key"
          :section-key="s.key"
          :title="s.title"
          :total="s.total"
          :shown="s.items.length"
          :has-more="s.hasMore"
          :loading-more="s.loadingMore"
          :empty-text="s.emptyText"
          @more="store.loadMore(s.key)"
        >
          <ul v-if="s.key === 'active'" class="rapid-run-list m-card">
            <template v-for="e in activeEntries" :key="e.kind === 'batch' ? `batch:${e.batchId}` : e.task.task_id">
              <RapidBatchRow
                v-if="e.kind === 'batch'"
                :batch-id="e.batchId"
                :tasks="e.tasks"
                :view="batchViews[e.batchId] ?? null"
                :media="media"
                :busy-ids="busyIds"
                @open="store.openTask"
                @cancel="onCancel"
              />
              <RapidRunRow v-else :task="e.task" :media="media[e.task.task_id] ?? null" :busy="busyIds.has(e.task.task_id)" @open="store.openTask" @cancel="onCancel" />
            </template>
          </ul>
          <div v-else-if="s.key === 'attention'" class="rapid-attn-grid">
            <RapidAttentionCard
              v-for="t in s.items"
              :key="t.task_id"
              :task="t"
              :media="media[t.task_id] ?? null"
              :busy="busyIds.has(t.task_id)"
              @open="store.openTask"
              @retry="onRetry"
              @confirm="onConfirm"
              @cancel="onCancel"
              @delete="onDelete"
            />
          </div>
          <ul v-else class="rapid-done-grid">
            <RapidDoneItem v-for="t in s.items" :key="t.task_id" :task="t" :media="media[t.task_id] ?? null" @open="store.openTask" />
          </ul>
        </RapidSection>
      </template>
    </div>

    <RapidTaskDetail />
    <RapidNewTransferDrawer :open="newOpen" @close="newOpen = false" @submitted="store.loadTasks()" />
  </main>
</template>

<style scoped>
.m-btn.m-btn.rapid-icon-btn {
  width: 36px;
  padding: 0;
  justify-content: center;
}
.rapid-toolbar {
  margin-top: 6px;
}
.rapid-qf-group {
  display: flex;
  align-items: center;
  gap: 2px;
}
.m-qf {
  flex-shrink: 0;
  white-space: nowrap;
}
.m-search.rapid-search {
  flex: 0 1 280px;
}
/* 用自己的清空按钮，隐藏浏览器自带的那个，各浏览器表现一致 */
.rapid-search input::-webkit-search-cancel-button {
  display: none;
}
.rapid-search-clear {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  padding: 0;
  color: var(--m-text-3);
  background: none;
  border: 0;
  border-radius: 6px;
  cursor: pointer;
}
.rapid-search-clear:hover {
  color: var(--m-text);
  background: var(--m-fill-1);
}
.rapid-search-clear:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.rapid-attn-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.rapid-done-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(8, minmax(0, 1fr));
  gap: 18px 14px;
}
@media (max-width: 1280px) {
  .rapid-done-grid {
    grid-template-columns: repeat(6, minmax(0, 1fr));
  }
}
@media (max-width: 1024px) {
  .rapid-attn-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .rapid-done-grid {
    grid-template-columns: repeat(5, minmax(0, 1fr));
  }
}
@media (max-width: 768px) {
  /* 状态按钮一行横向滑动，不换行挤成两行 */
  .rapid-qf-group {
    flex: 1 1 100%;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .rapid-qf-group::-webkit-scrollbar {
    display: none;
  }
  .rapid-toolbar .m-spacer {
    display: none;
  }
  .m-search.rapid-search {
    flex: 1 1 100%;
  }
  .rapid-done-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 14px 10px;
  }
}
</style>
