<script setup lang="ts">
// App.vue —— 根组件：layout 切换 + 全局浮层
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import TopBar from '@/components/TopBar.vue'
import SideNav from '@/components/SideNav.vue'
import ToastStack from '@/components/ToastStack.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CmdPalette from '@/components/CmdPalette.vue'
import { useGlobalKeyboard } from '@/composables/useKeyboard'
import { useCmdPalette } from '@/composables/useCmdPalette'
import { useTheme } from '@/composables/useTheme'
import { useRouter } from 'vue-router'

useGlobalKeyboard()

const route = useRoute()
const router = useRouter()
const isBlankLayout = computed(() => route.meta?.layout === 'blank')

// —— 注册全局命令（路由跳转） ——
const cmd = useCmdPalette()
const { toggleTheme, cycleAccent } = useTheme()

cmd.registerGlobal([
  {
    id: 'go-dashboard',
    title: '跳转：总览',
    group: '导航',
    icon: 'home',
    scope: 'global',
    action: () => router.push('/dashboard'),
  },
  {
    id: 'go-hotlist',
    title: '跳转：订阅',
    group: '导航',
    icon: 'search',
    scope: 'global',
    action: () => router.push('/admin/hotlist'),
  },
  {
    id: 'go-dedup',
    title: '跳转：重复检测',
    group: '导航',
    icon: 'check',
    scope: 'global',
    action: () => router.push('/admin/dedup'),
  },
  {
    id: 'go-crawler',
    title: '跳转：海报墙',
    group: '导航',
    icon: 'refresh',
    scope: 'global',
    action: () => router.push('/admin/crawler'),
  },
  {
    id: 'go-config',
    title: '跳转：集成总线',
    group: '导航',
    icon: 'settings',
    scope: 'global',
    action: () => router.push('/admin/config'),
  },
  {
    id: 'toggle-theme',
    title: '切换暗/亮主题',
    group: '外观',
    icon: 'sun',
    scope: 'global',
    action: toggleTheme,
  },
  {
    id: 'cycle-accent',
    title: '切换强调色',
    group: '外观',
    scope: 'global',
    action: cycleAccent,
  },
])
</script>

<template>
  <template v-if="isBlankLayout">
    <router-view />
  </template>
  <template v-else>
    <TopBar />
    <main class="app-shell">
      <aside class="app-side">
        <SideNav />
      </aside>
      <section class="app-content">
        <router-view v-slot="{ Component }">
          <Transition name="page" mode="out-in">
            <component :is="Component" />
          </Transition>
        </router-view>
      </section>
    </main>
  </template>

  <CmdPalette />
  <ConfirmDialog />
  <ToastStack />
</template>

<style scoped>
.app-shell {
  display: grid;
  grid-template-columns: 220px 1fr;
  gap: var(--space-5);
  max-width: 1600px;
  margin: 0 auto;
  padding: var(--space-4) var(--space-5);
}
.app-side {
  min-width: 0;
}
.app-content {
  min-width: 0;
}

@media (max-width: 1024px) {
  .app-shell {
    grid-template-columns: 1fr;
  }
}

.page-enter-active,
.page-leave-active {
  transition: opacity var(--motion) var(--easing);
}
.page-enter-from,
.page-leave-to {
  opacity: 0;
}
</style>
