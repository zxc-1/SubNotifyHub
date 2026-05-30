<script setup lang="ts">
// App.vue —— 根组件：旧版 templates/dashboard.html 的 .content 容器 + TopBar
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import TopBar from '@/components/TopBar.vue'
import ToastStack from '@/components/ToastStack.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CmdPalette from '@/components/CmdPalette.vue'
import { useGlobalKeyboard } from '@/composables/useKeyboard'
import { useCmdPalette } from '@/composables/useCmdPalette'
import { useTheme } from '@/composables/useTheme'
import { useBodyScrollState } from '@/composables/useBodyScrollState'

useGlobalKeyboard()
// 旧版 5 子页 main.js 各自写 body.scrolled，由 shell-v2/topbar.css + 各 bundle 的
// .topbar 规则消费；shell 化后统一在 App.vue 装一次。
useBodyScrollState({ scrolled: 8 })

const route = useRoute()
const router = useRouter()
const isBlankLayout = computed(() => route.meta?.layout === 'blank')

// 注册全局命令（路由跳转）—— TopBar 的 cmd-bar 和 ⌘K 都会触发命令面板
const cmd = useCmdPalette()
const { toggleTheme, cycleAccent } = useTheme()

cmd.registerGlobal([
  { id: 'go-dashboard', title: '跳转：首页', group: '导航', icon: 'home', scope: 'global', action: () => router.push('/dashboard') },
  { id: 'go-hotlist', title: '跳转：热榜', group: '导航', icon: 'search', scope: 'global', action: () => router.push('/admin/hotlist') },
  { id: 'go-config', title: '跳转：配置', group: '导航', icon: 'settings', scope: 'global', action: () => router.push('/admin/config') },
  { id: 'go-dedup', title: '跳转：媒体管理', group: '导航', icon: 'check', scope: 'global', action: () => router.push('/admin/dedup') },
  { id: 'go-crawler', title: '跳转：NSFW', group: '导航', icon: 'refresh', scope: 'global', action: () => router.push('/admin/crawler') },
  { id: 'toggle-theme', title: '切换暗/亮主题', group: '外观', icon: 'sun', scope: 'global', action: toggleTheme },
  { id: 'cycle-accent', title: '切换强调色', group: '外观', scope: 'global', action: cycleAccent },
])
</script>

<template>
  <template v-if="isBlankLayout">
    <router-view />
  </template>
  <template v-else>
    <div class="content">
      <TopBar />
      <main id="page-home" class="page-content">
        <router-view v-slot="{ Component }">
          <Transition name="page" mode="out-in">
            <component :is="Component" />
          </Transition>
        </router-view>
      </main>
    </div>
  </template>

  <CmdPalette />
  <ConfirmDialog />
  <ToastStack />
</template>

<style scoped>
.page-enter-active,
.page-leave-active {
  transition: opacity var(--motion) var(--easing);
}
.page-enter-from,
.page-leave-to {
  opacity: 0;
}
</style>
