<script setup lang="ts">
// features/hotlist/BuiltinsPage.vue —— 热榜订阅 · 发现榜单
// 骨架：模块 tab（兼标题）+ 链接订阅 → 全局提示（含没有默认会话）→ 页首说明（复制默认规则、只追新上榜的）→ 按类型分组的榜单卡。
// 一键订阅和 Telegram 一样只追之后新上榜的；要连当前榜单一起处理，用「链接订阅」里的「同时处理当前榜单前 N 名」或「补抓」。
// 一键订阅 / 取消订阅只作用于默认会话（TG_CHAT_ID）；同一榜单订在其他会话的不算「已订阅」，也不会被这里删掉（方案 §4.4）。
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import EmptyState from '@/components/EmptyState.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import HotlistChrome from './components/HotlistChrome.vue'
import BuiltinCard from './components/BuiltinCard.vue'
import ItemsDrawer from './components/ItemsDrawer.vue'
import RuleTags from './components/RuleTags.vue'
import { useHotlistStore } from './store'
import type { AddSubscriptionInput, Builtin } from './api'
import { ADD_TIMEOUT_TEXT, LONG_TOAST_MS, addResultToast, groupBuiltins, newSubscriptionFilters, ruleTags } from './hotlistView'

const store = useHotlistStore()
const toast = useToast()
const { confirm } = useConfirm()

const groups = computed(() => groupBuiltins(store.builtins))
const titleOf = (b: Builtin) => b.title || b.key
const hasDefaults = computed(() => !!newSubscriptionFilters(store.defaultRules))
const defaultTags = computed(() => ruleTags(store.defaultRules))
// 两个全局开关都开着，检查时才会真的建订阅；关着时由页面提示说明
const checking = computed(() => store.hotlistEnabled && store.autoCreateEnabled)

// 只锁正在操作的那一张卡
const busy = reactive(new Set<string>())

async function onSubscribe(b: Builtin): Promise<void> {
  const chatId = store.prefChatId
  if (!chatId || busy.has(b.key)) return
  busy.add(b.key)
  try {
    // 只发后端 /add 读的字段；旧版的「订阅策略」「推送方式」后端不读
    const filters = newSubscriptionFilters(store.defaultRules)
    const input: AddSubscriptionInput = { chat_id: chatId, list_key: b.key }
    if (b.url) input.url = b.url
    if (filters) input.filters = filters
    const r = await store.addSubscription(input)
    if (!r.ok && !r.timeout) {
      toast.error(`订阅失败：${r.detail ?? ''}`)
      return
    }
    // 后端发现已订阅过时不覆盖，如实说明；超时时订阅多半已建好，刷新看结果
    if (r.ok) {
      const t = addResultToast(r.result, '订阅成功')
      if (t.long) toast[t.tone](t.text, { duration: LONG_TOAST_MS })
      else toast[t.tone](t.text)
    } else {
      toast.warn(ADD_TIMEOUT_TEXT, { duration: LONG_TOAST_MS })
    }
    await store.loadList()
  } finally {
    busy.delete(b.key)
  }
}

async function onUnsubscribe(b: Builtin): Promise<void> {
  const sub = store.prefSubscription(b.key)
  if (!sub || busy.has(b.key)) return
  const yes = await confirm({
    title: '取消订阅',
    message: `取消「${titleOf(b)}」在默认会话的订阅？它的忽略标记会一起清掉；已经建好的 MediaHelp 订阅不受影响。`,
    okText: '取消订阅',
    danger: true,
  })
  if (!yes) return
  busy.add(b.key)
  try {
    const r = await store.removeSubscription(Number(sub.chat_id), sub.list_key)
    if (r?.ok === false) {
      toast.error(`取消失败：${r.detail ?? ''}`)
      return
    }
    toast.success('已取消订阅')
    await store.loadList()
  } finally {
    busy.delete(b.key)
  }
}

// 条目抽屉：本页自己管开关，不复用「我的订阅」的 drawer 状态（切页时不会把抽屉带过去）
const viewKey = ref<string | null>(null)
const viewOpen = ref(false)
const viewTitle = computed(() => {
  const b = store.builtins.find((x) => x.key === viewKey.value)
  return b ? titleOf(b) : ''
})
const viewSnapshot = computed(() => (viewKey.value ? (store.snapshotFor(viewKey.value) ?? null) : null))
function onView(b: Builtin): void {
  viewKey.value = b.key
  viewOpen.value = true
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
  <HotlistChrome needs-chat>
    <template #actions>
      <button type="button" class="m-btn m-btn-glass" @click="store.openAddModal()"><Icon name="link" :size="15" />链接订阅</button>
    </template>

    <ErrorCard v-if="store.error" :message="store.error" :retry="() => store.loadList()" />
    <LoadingCard v-if="store.loading && !store.ready" message="加载榜单…" />
    <template v-else-if="store.ready">
      <EmptyState v-if="!store.builtins.length" icon="list" title="暂无内置榜单" description="后端没有返回内置榜单。可以用页头的「链接订阅」粘贴豆瓣片单链接。" />

      <template v-else>
        <div class="bp-lede">
          <p v-if="hasDefaults">
            订阅时复制一份<RouterLink to="/admin/hotlist/defaults">新订阅默认规则</RouterLink>，之后再改默认规则不会影响它<template v-if="checking">。订阅后只追订阅之后新上榜、符合规则的条目；榜单上现有的不会自动建订阅，要处理就到「我的订阅」里点「补抓」</template>。
          </p>
          <p v-else>
            还没有默认规则，订阅后不做筛选<template v-if="checking">：之后新上榜的条目都会建订阅，现有的要处理就去「补抓」</template>。要先筛一筛，去<RouterLink to="/admin/hotlist/defaults">新订阅默认规则</RouterLink>设置。
          </p>
          <RuleTags v-if="hasDefaults" class="bp-lede-rules" :tags="defaultTags" />
        </div>

        <div class="bp-groups">
          <section v-for="g in groups" :key="g.key" class="bp-group" :data-group="g.key" :aria-labelledby="`bpGroup-${g.key}`">
            <h2 :id="`bpGroup-${g.key}`" class="m-section-title">
              <span class="bp-group-label">{{ g.label }}</span>
              <span class="m-count bp-group-count m-num">{{ g.items.length }}</span>
            </h2>
            <div class="bp-grid">
              <BuiltinCard
                v-for="b in g.items"
                :key="b.key"
                :builtin="b"
                :snapshot="store.snapshotFor(b.key) ?? null"
                :subscribed="!!store.prefSubscription(b.key)"
                :busy="busy.has(b.key)"
                :can-subscribe="!!store.prefChatId"
                @subscribe="onSubscribe(b)"
                @unsubscribe="onUnsubscribe(b)"
                @view="onView(b)"
              />
            </div>
          </section>
        </div>
      </template>
    </template>

    <ItemsDrawer :open="viewOpen" :title="viewTitle" :list-key="viewKey" :snapshot="viewSnapshot" @close="viewOpen = false" />
  </HotlistChrome>
</template>

<style scoped>
.bp-lede {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
  margin: -4px 0 4px;
}
.bp-lede p {
  max-width: 820px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--m-text-3);
}
.bp-lede a {
  color: var(--m-text-2);
  text-decoration: underline;
  text-decoration-color: var(--m-line-2);
  text-underline-offset: 3px;
}
.bp-lede a:hover {
  color: var(--m-text);
}
.bp-groups > .bp-group:first-child .m-section-title {
  margin-top: 22px;
}
.bp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(340px, 100%), 1fr));
  gap: 16px;
}
@media (max-width: 768px) {
  .bp-grid {
    gap: 12px;
  }
}
</style>
