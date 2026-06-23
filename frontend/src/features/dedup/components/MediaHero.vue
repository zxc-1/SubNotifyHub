<script setup lang="ts">
// features/dedup/components/MediaHero.vue —— 模块标题下拉
// 「去重 ▾」标题，点击展开切换到 热榜/秒传。不再是 banner。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useDedupStore } from '../store'
import { useHotlistStore } from '../../hotlist/store'
import { useRapidStore } from '../../rapid/store'
import { isRunningTask } from '../../rapid/utils'

const dedup = useDedupStore()
const hotlist = useHotlistStore()
const rapid = useRapidStore()
const { kpi } = storeToRefs(dedup)
const { subs } = storeToRefs(hotlist)
const { list: rapidList } = storeToRefs(rapid)
const route = useRoute()
const router = useRouter()

type Group = 'subs' | 'media' | 'rapid'
const SUBS_PREFIXES = ['/admin/hotlist', '/admin/dedup/subs', '/admin/dedup/builtins', '/admin/dedup/defaults']

const group = computed<Group>(() => {
  const g = route.meta?.group as string | undefined
  if (g === 'subs' || g === 'media' || g === 'rapid') return g
  if (route.path.startsWith('/admin/rapid')) return 'rapid'
  return SUBS_PREFIXES.some((p) => route.path.startsWith(p)) ? 'subs' : 'media'
})

const MODULES: Array<{ id: Group; label: string }> = [
  { id: 'subs', label: '热榜' },
  { id: 'media', label: '去重' },
  { id: 'rapid', label: '秒传' },
]

const MODULE_PATH: Record<Group, string> = {
  subs: '/admin/hotlist',
  media: '/admin/dedup',
  rapid: '/admin/rapid',
}

const currentLabel = computed(() => MODULES.find((m) => m.id === group.value)?.label ?? '去重')

const currentCount = computed(() => {
  if (group.value === 'subs') return subs.value.length
  if (group.value === 'rapid') return rapidList.value.items.length
  return kpi.value.groups
})

function moduleCount(id: Group): number {
  if (id === 'subs') return subs.value.length
  if (id === 'rapid') return rapidList.value.items.filter((t) => isRunningTask(String(t.status))).length
  return kpi.value.groups
}

const menuOpen = ref(false)
const rootEl = ref<HTMLElement | null>(null)

function toggleMenu(e: MouseEvent): void {
  e.stopPropagation()
  menuOpen.value = !menuOpen.value
}

function gotoModule(target: Group): void {
  menuOpen.value = false
  if (target === group.value) return
  void router.push(MODULE_PATH[target])
}

function onDocClick(e: MouseEvent): void {
  if (!menuOpen.value) return
  if (rootEl.value && rootEl.value.contains(e.target as Node)) return
  menuOpen.value = false
}

onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))
</script>

<template>
  <div ref="rootEl" class="mod-title" :class="{ open: menuOpen }">
    <button
      type="button"
      class="mod-title-btn"
      :aria-expanded="menuOpen"
      aria-haspopup="menu"
      @click="toggleMenu"
    >
      {{ currentLabel }}<span class="mod-title-count">{{ currentCount }}</span>
      <svg
        class="mod-title-caret"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <polyline points="6 9 12 15 18 9" />
      </svg>
    </button>
    <div v-show="menuOpen" class="mod-menu" role="menu" aria-label="切换模块">
      <button
        v-for="m in MODULES"
        :key="m.id"
        type="button"
        role="menuitem"
        class="mod-menu-item"
        :class="{ on: m.id === group }"
        :aria-current="m.id === group ? 'true' : undefined"
        @click="gotoModule(m.id)"
      >
        <span>{{ m.label }}</span>
        <span class="mod-menu-count">{{ moduleCount(m.id) }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.mod-title { position: relative; flex: none; }
.mod-title-btn {
  display: inline-flex; align-items: center; gap: 9px;
  border: none; background: transparent; cursor: pointer;
  color: var(--text); font-size: 22px; font-weight: 700; letter-spacing: -0.4px;
  padding: 2px 6px 2px 0; border-radius: var(--radius-sm);
}
.mod-title-count {
  font-size: var(--fs-sm); font-weight: 700; color: var(--accent-text);
  font-variant-numeric: tabular-nums;
  padding: 2px 9px; background: var(--accent-soft); border-radius: var(--radius-pill);
}
.mod-title-caret {
  width: 17px; height: 17px; color: var(--muted);
  transition: transform var(--motion-fast) var(--easing);
}
.mod-title.open .mod-title-caret { transform: rotate(180deg); }
.mod-title-btn:hover .mod-title-caret { color: var(--text); }
.mod-menu {
  position: absolute; top: calc(100% + 6px); left: 0; min-width: 200px;
  z-index: var(--z-popover, 50);
  background: var(--surface-2); border: 1px solid var(--border-strong);
  border-radius: var(--radius-md); box-shadow: var(--shadow-lg);
  padding: 6px; display: flex; flex-direction: column; gap: 2px;
}
.mod-menu-item {
  display: flex; align-items: center; gap: 10px; width: 100%; text-align: left;
  border: none; background: transparent; cursor: pointer;
  color: var(--text-secondary); font-size: var(--fs-md); font-weight: 600;
  padding: 9px 11px; border-radius: var(--radius-sm);
  transition: background var(--motion-fast) var(--easing), color var(--motion-fast) var(--easing);
}
.mod-menu-count {
  margin-left: auto; font-size: var(--fs-xs); font-weight: 700;
  color: var(--faint); font-variant-numeric: tabular-nums;
}
.mod-menu-item:hover { background: var(--surface-3); color: var(--text); }
.mod-menu-item.on { background: var(--accent-soft); color: var(--accent-text); }
.mod-menu-item.on .mod-menu-count { color: var(--accent-text); }
</style>
