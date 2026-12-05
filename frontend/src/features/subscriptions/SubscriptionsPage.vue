<script setup lang="ts">
// features/subscriptions/SubscriptionsPage.vue —— 订阅列表（设计 6.2）
// 海报墙；筛选（名称、状态、类型、账号、完成度），改了就从头读，名称停手 300 毫秒再读；底部加载更多。
// 原生后端或订阅功能不可用时整页说明原因；subscription_backend=mediahelp 时只读，写按钮都置灰。
// 「新建订阅」打开新建抽屉（地址带 ?new=1，命令面板也走这里）。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import EmptyState from '@/components/EmptyState.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { codeTitle, describeMediaError } from '@/api/media/errors'
import { providerLabel } from '@/api/media/directories'
import LoadMore from '@/features/media/components/LoadMore.vue'
import MediaShell from '@/features/media/components/MediaShell.vue'
import NativeUnavailable from '@/features/tasks/components/NativeUnavailable.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import SubscriptionCard from './components/SubscriptionCard.vue'
import { EMPTY_FILTERS, useSubscriptionsStore, type ListFilters } from './store'
import './subscriptions.css'

const TITLE_DEBOUNCE_MS = 300
const CLOCK_TICK_MS = 30_000

const caps = useMediaCapabilities()
const store = useSubscriptionsStore()
const route = useRoute()
const router = useRouter()

const feature = computed(() => caps.feature('subscriptions'))
const ready = computed(() => caps.available && feature.value.available)
const readOnly = computed(() => caps.subscriptionBackend === 'mediahelp')
const now = ref(Date.now())
const batchMode = ref(false)

const LIFECYCLES: Array<{ value: ListFilters['lifecycle']; label: string }> = [
  { value: '', label: '全部' },
  { value: 'active', label: '启用中' },
  { value: 'paused', label: '已暂停' },
  { value: 'archived', label: '已归档' },
]
const TYPES: Array<{ value: ListFilters['media_type']; label: string }> = [
  { value: '', label: '全部' },
  { value: 'tv', label: '剧集' },
  { value: 'movie', label: '电影' },
]
const PROGRESS: Array<{ value: ListFilters['progress']; label: string }> = [
  { value: '', label: '全部进度' },
  { value: 'incomplete', label: '没追齐' },
  { value: 'complete', label: '已追齐' },
]

const bindings = computed(() =>
  (caps.data?.target_bindings ?? []).map((b) => ({
    value: b.binding_id,
    label: `${providerLabel(b.provider_id)} · ${b.account_hint || b.binding_id}`,
  })),
)
const filtered = computed(() =>
  (Object.keys(EMPTY_FILTERS) as Array<keyof ListFilters>).some(
    (key) => store.filters[key] !== EMPTY_FILTERS[key],
  ),
)
const featureReason = computed(() => {
  const reason = feature.value.reason
  return reason ? (codeTitle(reason) ?? reason) : '原生订阅暂时不可用。'
})

// 名称：输入框的草稿停手 300 毫秒再读；清除筛选时跟着清空
const titleDraft = ref(store.filters.title)
let titleTimer: ReturnType<typeof setTimeout> | null = null
watch(titleDraft, (value) => {
  if (titleTimer !== null) clearTimeout(titleTimer)
  titleTimer = setTimeout(() => {
    titleTimer = null
    if (value.trim() !== store.filters.title.trim()) void store.setFilters({ title: value })
  }, TITLE_DEBOUNCE_MS)
})
watch(
  () => store.filters.title,
  (value) => {
    if (value.trim() !== titleDraft.value.trim()) titleDraft.value = value
  },
)

function setFilter<K extends keyof ListFilters>(key: K, value: ListFilters[K]): void {
  if (store.filters[key] === value) return
  void store.setFilters({ [key]: value } as Partial<ListFilters>)
}

function clearFilters(): void {
  titleDraft.value = ''
  void store.setFilters({ ...EMPTY_FILTERS })
}

function openNew(): void {
  void router.replace({ query: { ...route.query, new: '1' } })
}

let entered = false
let clock: ReturnType<typeof setInterval> | null = null

watch(
  ready,
  (ok) => {
    if (!ok || entered) return
    entered = true
    store.enter()
    void store.startList()
  },
  { immediate: true },
)

onMounted(() => {
  void caps.load()
  clock = setInterval(() => (now.value = Date.now()), CLOCK_TICK_MS)
})

onBeforeUnmount(() => {
  if (titleTimer !== null) clearTimeout(titleTimer)
  if (clock !== null) clearInterval(clock)
  if (entered) store.leave()
})
</script>

<template>
  <main class="m-page subs-page">
    <div class="m-page-inner">
      <MediaShell>
        <template v-if="ready" #actions>
          <button type="button" class="m-btn m-btn-glass" data-test="run-all" :disabled="readOnly">
            <Icon name="play" :size="15" />运行全部启用的
          </button>
          <button
            type="button"
            class="m-btn m-btn-primary"
            data-test="new"
            :disabled="readOnly"
            @click="openNew"
          >
            <Icon name="plus" :size="15" />新建订阅
          </button>
        </template>
      </MediaShell>

      <NativeUnavailable v-if="caps.status === 'unavailable'" name="订阅" />
      <LoadingCard v-else-if="!caps.available" message="正在检查原生媒体后端…" />
      <EmptyState
        v-else-if="!feature.available"
        data-test="feature-unavailable"
        icon="alert"
        title="订阅暂时不可用"
        :description="featureReason"
      >
        <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="caps.refresh()">
          重新检查
        </button>
      </EmptyState>
      <template v-else>
        <p v-if="readOnly" class="subs-note" data-test="read-only" role="status">
          <Icon name="shield" :size="15" />订阅仍由 MediaHelp 管理，这里只能查看。
        </p>
        <p
          v-if="store.streamState.degraded"
          class="subs-note"
          data-test="stream-degraded"
          role="status"
        >
          <Icon name="alert" :size="15" />实时更新连不上，正在跑的订阅改为每 5 秒刷新一次。
        </p>

        <div class="m-toolbar subs-toolbar">
          <label class="m-search">
            <Icon name="search" :size="15" />
            <input
              v-model="titleDraft"
              data-filter="title"
              type="search"
              placeholder="搜名称"
              aria-label="按名称搜索订阅"
            />
          </label>
          <div class="m-seg is-sm" role="group" aria-label="按状态筛选">
            <button
              v-for="item in LIFECYCLES"
              :key="item.value"
              type="button"
              :data-lifecycle="item.value || 'all'"
              :class="{ 'is-active': store.filters.lifecycle === item.value }"
              :aria-pressed="store.filters.lifecycle === item.value"
              @click="setFilter('lifecycle', item.value)"
            >
              {{ item.label }}
            </button>
          </div>
          <div class="m-seg is-sm" role="group" aria-label="按类型筛选">
            <button
              v-for="item in TYPES"
              :key="item.value"
              type="button"
              :data-media-type="item.value || 'all'"
              :class="{ 'is-active': store.filters.media_type === item.value }"
              :aria-pressed="store.filters.media_type === item.value"
              @click="setFilter('media_type', item.value)"
            >
              {{ item.label }}
            </button>
          </div>
          <select
            v-if="bindings.length > 0"
            class="m-select"
            data-filter="binding"
            aria-label="按网盘账号筛选"
            :value="store.filters.binding_id"
            @change="setFilter('binding_id', ($event.target as HTMLSelectElement).value)"
          >
            <option value="">全部账号</option>
            <option v-for="b in bindings" :key="b.value" :value="b.value">{{ b.label }}</option>
          </select>
          <select
            class="m-select"
            data-filter="progress"
            aria-label="按完成度筛选"
            :value="store.filters.progress"
            @change="
              setFilter(
                'progress',
                ($event.target as HTMLSelectElement).value as ListFilters['progress'],
              )
            "
          >
            <option v-for="p in PROGRESS" :key="p.value" :value="p.value">{{ p.label }}</option>
          </select>
          <span class="m-spacer" />
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-ghost"
            data-test="batch-toggle"
            :aria-pressed="batchMode"
            :disabled="readOnly"
            @click="batchMode = !batchMode"
          >
            <Icon name="list" :size="14" />{{ batchMode ? '退出批量' : '批量管理' }}
          </button>
        </div>

        <ErrorCard
          v-if="store.listError"
          title="订阅列表没读到"
          :message="describeMediaError(store.listError).message"
          :retry="() => void store.startList()"
        />
        <LoadingCard v-if="store.listLoading && !store.listLoaded" message="正在读取订阅…" />
        <template v-else-if="store.listLoaded">
          <EmptyState
            v-if="store.list.length === 0 && !store.listLoading"
            data-test="empty"
            icon="tv"
            :title="filtered ? '没有符合筛选的订阅' : '还没有订阅'"
            :description="
              filtered ? '换个条件试试。' : '订阅一部剧或电影，有新资源时自动保存到网盘。'
            "
          >
            <button
              v-if="filtered"
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-test="clear-filters"
              @click="clearFilters"
            >
              清除筛选
            </button>
            <button
              v-else
              type="button"
              class="m-btn m-btn-sm m-btn-primary"
              data-test="empty-new"
              :disabled="readOnly"
              @click="openNew"
            >
              <Icon name="plus" :size="14" />新建订阅
            </button>
          </EmptyState>
          <div v-else class="subs-wall" :aria-busy="store.listLoading">
            <SubscriptionCard
              v-for="sub in store.list"
              :key="sub.subscription_id"
              :sub="sub"
              :now="now"
            />
          </div>
          <LoadMore
            v-if="store.list.length > 0"
            :has-more="store.hasMore"
            :loading="store.listLoading"
            :loaded="store.list.length"
            @more="store.loadMore()"
          />
        </template>
      </template>
    </div>
  </main>
</template>
