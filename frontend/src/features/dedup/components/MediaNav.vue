<script setup lang="ts">
// features/dedup/components/MediaNav.vue —— 媒体管理统一导航
// 一级 tab 平级：重复清理 / 入库监控 / 热榜 / 秒传。
// 进入「热榜」后追加二级 seg：我的订阅 / 发现榜单 / 默认规则。
// 取代旧的「去重 ▾」模块下拉（MediaHero）+ 各模块独立 tab-seg。
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()

interface TabDef {
  to: string
  label: string
  match: (p: string) => boolean
}

const PRIMARY: TabDef[] = [
  { to: '/admin/dedup', label: '重复清理', match: (p) => p === '/admin/dedup' },
  {
    to: '/admin/dedup/monitor',
    label: '入库监控',
    match: (p) => p.startsWith('/admin/dedup/monitor'),
  },
  { to: '/admin/hotlist', label: '热榜订阅', match: (p) => p.startsWith('/admin/hotlist') },
  { to: '/admin/rapid', label: '秒传任务', match: (p) => p.startsWith('/admin/rapid') },
]

const HOTLIST_SUB: TabDef[] = [
  { to: '/admin/hotlist', label: '我的订阅', match: (p) => p === '/admin/hotlist' },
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

const showHotlistSub = computed(() => route.path.startsWith('/admin/hotlist'))

function isActive(t: TabDef): boolean {
  return t.match(route.path)
}
</script>

<template>
  <div class="media-nav">
    <nav class="media-tabs media-tabs-primary" role="tablist" aria-label="媒体管理">
      <router-link
        v-for="t in PRIMARY"
        :key="t.to"
        :to="t.to"
        custom
        v-slot="{ navigate }"
      >
        <button
          type="button"
          class="media-tab"
          :class="{ on: isActive(t) }"
          role="tab"
          :aria-selected="isActive(t) ? 'true' : 'false'"
          @click="navigate"
        >
          {{ t.label }}
        </button>
      </router-link>
    </nav>

    <nav
      v-if="showHotlistSub"
      class="media-tabs media-tabs-sub"
      role="tablist"
      aria-label="热榜订阅子页面"
    >
      <router-link
        v-for="t in HOTLIST_SUB"
        :key="t.to"
        :to="t.to"
        custom
        v-slot="{ navigate }"
      >
        <button
          type="button"
          class="media-tab media-tab-sub"
          :class="{ on: isActive(t) }"
          role="tab"
          :aria-selected="isActive(t) ? 'true' : 'false'"
          @click="navigate"
        >
          {{ t.label }}
        </button>
      </router-link>
    </nav>
  </div>
</template>

<style scoped>
.media-nav {
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 100%;
}
.media-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.media-tab {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  background: transparent;
  cursor: pointer;
  color: var(--muted);
  padding: 6px 4px;
  margin: 0 8px;
  font-weight: 600;
  letter-spacing: -0.2px;
  transition: color var(--motion-fast) var(--easing);
}
.media-tab::after {
  content: '';
  position: absolute;
  left: 4px;
  right: 4px;
  bottom: -2px;
  height: 2px;
  border-radius: 2px;
  background: transparent;
  transition: background var(--motion-fast) var(--easing);
}
.media-tab:hover {
  color: var(--text);
}
.media-tab.on {
  color: var(--text);
}
.media-tab.on::after {
  background: var(--accent);
}

/* 一级 tab 收紧到 15px：视觉重量贴近顶栏 NSFW pill，与二级 seg 拉开层级 */
.media-tabs-primary .media-tab {
  font-size: 15px;
}

/* 二级 seg 换分段胶囊形态（pill 容器 + 选中高亮块），
   与一级「文字 + 下划线」彻底区分，避免两行文字糊成一片 */
.media-tabs-sub {
  gap: 2px;
  align-self: flex-start;
  padding: 3px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
}
.media-tab-sub {
  min-height: 28px;
  padding: 0 14px;
  margin: 0;
  font-size: var(--fs-base);
  font-weight: 500;
  border-radius: var(--radius-pill);
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
/* 分段胶囊不用下划线，改用填充高亮 */
.media-tab-sub::after {
  display: none;
}
.media-tab-sub:hover {
  background: var(--surface-3);
}
/* 三级选中态刻意区别于一级顶栏 pill（实心 accent 渐变 + 白字）：
   改用「accent 淡填充 + accent 文字色」，视觉更轻，保证层级越深越弱、不与顶栏抢眼。 */
.media-tab-sub.on {
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
</style>
