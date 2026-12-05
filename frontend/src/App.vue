<script setup lang="ts">
// App.vue —— SPA 根组件：提供主布局容器、TopBar 和路由出口
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import TopBar from '@/components/TopBar.vue'
import GlobalBackground from '@/components/GlobalBackground.vue'
import SparkField from '@/features/auth/spark/SparkField.vue'
import ToastStack from '@/components/ToastStack.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import PromptDialog from '@/components/PromptDialog.vue'
import CmdPalette from '@/components/CmdPalette.vue'
import ImportDock from '@/features/crawler/components/ImportDock.vue'
import PendingWritesBar from '@/features/media/components/PendingWritesBar.vue'
import { useGlobalKeyboard } from '@/composables/useKeyboard'
import { useCmdPalette } from '@/composables/useCmdPalette'
import { useTheme } from '@/composables/useTheme'
import { useBodyScrollState } from '@/composables/useBodyScrollState'

useGlobalKeyboard()
// SPA 统一维护 body.scrolled，供 src/styles/shell.css 和页面动效消费。
useBodyScrollState({ scrolled: 8 })

const route = useRoute()
const router = useRouter()
const isBlankLayout = computed(() => route.meta?.layout === 'blank')
// 导入浮岛只挂在需登录的页面（外壳 + 改密页）：登录页挂上会请求 import/jobs/active，未登录必然 401
const showImportDock = computed(() => !route.meta?.public)

// 背景 variant：仅 dashboard 用 hero（流动海报墙主视觉），
// 其余内容页用 dim（模糊静止氛围底噪，不抢前景内容）。
const bgVariant = computed<'hero' | 'dim'>(() =>
  route.name === 'dashboard' ? 'hero' : 'dim',
)

// 注册全局命令（路由跳转）—— TopBar 的 cmd-bar 和 ⌘K 都会触发命令面板
const cmd = useCmdPalette()
const { toggleTheme, cycleAccent, toggleSkin, skin } = useTheme()

cmd.registerGlobal([
  {
    id: 'go-dashboard',
    title: '跳转：首页',
    group: '导航',
    icon: 'home',
    scope: 'global',
    action: () => router.push('/dashboard'),
  },
  {
    id: 'go-dedup',
    title: '跳转：媒体管理',
    group: '导航',
    icon: 'check',
    scope: 'global',
    action: () => router.push('/admin/dedup'),
  },
  {
    id: 'go-hotlist',
    title: '跳转：热榜',
    group: '导航',
    icon: 'search',
    scope: 'global',
    action: () => router.push('/admin/hotlist'),
  },
  {
    id: 'go-crawler',
    title: '跳转：NSFW',
    group: '导航',
    icon: 'refresh',
    scope: 'global',
    action: () => router.push('/admin/crawler'),
  },
  {
    id: 'go-config',
    title: '跳转：配置',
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
  { id: 'cycle-accent', title: '切换强调色', group: '外观', scope: 'global', action: cycleAccent },
  {
    id: 'toggle-skin',
    title: '切换登录/背景皮肤（经典 / 火花）',
    group: '外观',
    icon: 'refresh',
    scope: 'global',
    action: toggleSkin,
  },
])
</script>

<template>
  <template v-if="isBlankLayout">
    <router-view />
  </template>
  <template v-else>
    <SparkField v-if="skin === 'spark'" mode="background" />
    <GlobalBackground v-else :variant="bgVariant" />
    <div class="content">
      <TopBar />
      <PendingWritesBar />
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
  <PromptDialog />
  <ToastStack />
  <ImportDock v-if="showImportDock" />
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
