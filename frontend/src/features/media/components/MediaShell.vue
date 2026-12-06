<script setup lang="ts">
// features/media/components/MediaShell.vue —— 媒体管理共享页头
// 大号模块 tab 兼作页面标题（不再另起标题行，避免与 tab 重复）；热榜追加二级分段。
// 主操作（actions）与统计行（stats）由各页通过插槽注入；统计与筛选计数二选一，每个数字只出现一次。
// 原生媒体后端可用时按路由分「媒体」「任务」两组标签（mediaNav.ts），不可用时和原来一样。
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import { useMediaActivity } from '../useMediaActivity'
import { useMediaJobActivity } from '../useMediaJobActivity'
import {
  hotlistPages,
  shellGroup,
  shellModules,
  strmPages,
  subscriptionPages,
  taskCenterPages,
  type NavItem,
} from '../mediaNav'
import '../media.css'

interface Props {
  /** 页面自己掌握的实时状态（如秒传页的实时任务列表），优先于页头自取的计数快照 */
  live?: { rapid?: boolean; tasks?: boolean }
}
const props = withDefaults(defineProps<Props>(), { live: () => ({}) })

const activity = useMediaActivity()
const jobActivity = useMediaJobActivity()
const mediaCaps = useMediaCapabilities()
const tabsRef = ref<HTMLElement | null>(null)

// 窄屏下 tab 栏横向滚动，最右边的模块（秒传任务）默认在可见区外；只动 tab 栏自己的 scrollLeft，不碰页面滚动。
// 多留 12px 给 tab 右上角的进行中小圆点
function revealCurrentTab(): void {
  const nav = tabsRef.value
  const cur = nav?.querySelector<HTMLElement>('[aria-current="page"]')
  if (!nav || !cur || nav.scrollWidth <= nav.clientWidth) return
  const n = nav.getBoundingClientRect()
  const c = cur.getBoundingClientRect()
  if (c.right > n.right) nav.scrollLeft += c.right - n.right + 12
  else if (c.left < n.left) nav.scrollLeft -= n.left - c.left
}

onMounted(() => {
  void activity.refresh()
  void mediaCaps.load()
  revealCurrentTab()
})
const rapidLive = computed(() => props.live.rapid ?? activity.rapid.value)

const route = useRoute()
const native = computed(() => mediaCaps.available)
const subscriptions = computed(() => mediaCaps.feature('subscriptions').available)
const strm = computed(() => mediaCaps.feature('strm').available)
const group = computed(() => shellGroup(route.path))
// 「任务中心」的进行中小圆点：任务中心页自己传 live.tasks；别的页（如秒传页）按 /health 的任务计数
watch(
  native,
  (on) => {
    if (on) void jobActivity.refresh()
  },
  { immediate: true },
)

function isLive(item: NavItem): boolean {
  if (item.to === '/admin/rapid') return rapidLive.value
  if (item.to === '/admin/tasks') return props.live.tasks ?? jobActivity.active.value
  return false
}

const modules = computed(() =>
  shellModules(native.value, group.value, subscriptions.value, strm.value).map((item) => ({
    ...item,
    live: isLive(item),
  })),
)
const tabsLabel = computed(() => {
  if (!native.value) return '媒体管理'
  return group.value === 'tasks' ? '任务' : '媒体'
})

// 二级分段：热榜三个子页；任务中心（只在原生可用时存在）的调度台 / 投递记录 / 设置；
// 原生订阅的列表和设置（详情页不显示）；STRM 的四个子页
const subnav = computed(() => {
  if (route.path.startsWith('/admin/hotlist'))
    return {
      pages: hotlistPages(native.value),
      label: native.value ? '榜单子页面' : '热榜订阅子页面',
    }
  if (native.value && route.path.startsWith('/admin/tasks'))
    return { pages: taskCenterPages(), label: '任务中心子页面' }
  const subs = subscriptionPages()
  if (subscriptions.value && subs.some((p) => p.match(route.path)))
    return { pages: subs, label: '订阅子页面' }
  if (strm.value && route.path.startsWith('/admin/strm'))
    return { pages: strmPages(), label: 'STRM 子页面' }
  return null
})
const isCurrent = (item: NavItem) => item.match(route.path)
</script>

<template>
  <header class="media-head">
    <div class="media-head-row">
      <nav ref="tabsRef" class="media-tabs-primary" :aria-label="tabsLabel">
        <router-link
          v-for="m in modules"
          :key="m.to"
          :to="m.to"
          class="media-tab"
          :class="{ 'is-current': isCurrent(m) }"
          :aria-current="isCurrent(m) ? 'page' : undefined"
        >
          {{ m.label }}
          <template v-if="m.live">
            <i class="media-tab-live" aria-hidden="true" />
            <span class="sr-only">有进行中的任务</span>
          </template>
        </router-link>
      </nav>
      <div v-if="$slots.actions" class="media-head-actions">
        <slot name="actions" />
      </div>
    </div>

    <nav v-if="subnav" class="media-subnav m-seg" :aria-label="subnav.label">
      <router-link
        v-for="p in subnav.pages"
        :key="p.to"
        :to="p.to"
        :class="{ 'is-active': isCurrent(p) }"
        :aria-current="isCurrent(p) ? 'page' : undefined"
      >
        {{ p.label }}
      </router-link>
    </nav>

    <slot name="stats" />
  </header>
</template>

<style scoped>
.media-head {
  margin-bottom: 4px;
}
.media-head-row {
  display: flex;
  align-items: flex-end;
  gap: 20px;
}
.media-tabs-primary {
  display: flex;
  align-items: baseline;
  gap: 28px;
  min-width: 0;
}
.media-tab {
  position: relative;
  padding: 2px 0 10px;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.02em;
  white-space: nowrap;
  text-decoration: none;
  color: color-mix(in srgb, var(--m-text) 32%, transparent);
  transition: color var(--motion) var(--easing);
}
.media-tab:hover {
  color: color-mix(in srgb, var(--m-text) 62%, transparent);
}
.media-tab.is-current {
  color: var(--m-text);
}
.media-tab.is-current::after {
  content: '';
  position: absolute;
  left: 0;
  bottom: 0;
  width: 18px;
  height: 3px;
  border-radius: 3px;
  background: linear-gradient(90deg, var(--accent), var(--accent-2));
  box-shadow: 0 0 14px color-mix(in srgb, var(--accent) 70%, transparent);
}
.media-tab:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 4px;
  border-radius: 4px;
}
.media-tab-live {
  position: absolute;
  top: 2px;
  right: -9px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent-2);
  box-shadow: 0 0 10px var(--accent-2);
}
.media-head-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
  padding-bottom: 8px;
}
.media-subnav {
  margin: 14px 0 6px;
}

@media (max-width: 768px) {
  /* tab 独占一行，操作按钮换到下一行：挤在同一行时 390 宽下「热榜订阅」整个被挤出 tab 栏 */
  .media-head-row {
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 10px;
  }
  .media-tabs-primary {
    flex: 1 1 100%;
    gap: 18px;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .media-tabs-primary::-webkit-scrollbar {
    display: none;
  }
  .media-tab {
    font-size: 17px;
    padding-bottom: 8px;
  }
  .media-head-actions {
    flex-wrap: wrap;
    margin-left: 0;
    padding-bottom: 6px;
  }
  .media-subnav {
    max-width: 100%;
    overflow-x: auto;
    scrollbar-width: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .media-tab {
    transition: none;
  }
}
</style>
