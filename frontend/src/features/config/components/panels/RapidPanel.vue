<script setup lang="ts">
// features/config/components/panels/RapidPanel.vue —— Rapid 转存（Python 九来源 → 115 Cookie）
// 结构：链路总览（RapidSourceFlow）→ 来源卡片（RapidSourceGrid，点击开 RapidSourceDrawer 写凭据）
//      → 运行参数（RapidRuntimeTuning）。
// 来源凭据走 PUT /api/netdisk-rapid/sources/{id} 即时保存；运行参数仍是 cloud115 group 字段，经 DirtyDock 保存。
// 任务监控/重试界面在 features/rapid/RapidTasksPage.vue（路由 /admin/rapid），此处只管配置。
// 原生媒体后端可用时最下面多一张原生卡片：原生用的夸克、UC、天翼账号（凭据仍是这里的来源凭据）。
// 这个面板没有 cfg-panel 外壳，卡片外面套一层 cfg-panel 才有配置页卡片的样式。

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import PanelHeader from '../PanelHeader.vue'
import RapidRuntimeTuning from '../RapidRuntimeTuning.vue'
import RapidSourceDrawer from '../RapidSourceDrawer.vue'
import RapidSourceFlow from '../RapidSourceFlow.vue'
import RapidSourceGrid from '../RapidSourceGrid.vue'
import NativeAccountsCard from '../native/NativeAccountsCard.vue'
import { useNativeGate } from '../native/useNativeGate'
import { targetState } from '../../rapidSourceMeta'
import { useConfigStore } from '../../store'
import { useRapidSources } from '@/features/rapid/useRapidSources'

const RAPID_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`

const store = useConfigStore()
const cap = useRapidSources()
const native = useNativeGate()
onMounted(() => void cap.load(false))
onBeforeUnmount(() => cap.dispose())

// 115 目标：Rapid 只能用服务端已保存的 Cookie（看 original 而非正在编辑的 current），再叠加健康检查。
const target = computed(() =>
  targetState(store.original.cloud115_cookie, store.services.cloud115?.status),
)

// 抽屉只记来源 id，展示时从最新列表取，保存刷新后徽章随之更新；关闭时保留 id 让离场动画有内容。
const activeId = ref<string | null>(null)
const drawerOpen = ref(false)
const activeProvider = computed(
  () => cap.providers.value.find((p) => p.provider_id === activeId.value) ?? null,
)

function openSource(providerId: string): void {
  activeId.value = providerId
  drawerOpen.value = true
}
function closeSource(): void {
  drawerOpen.value = false
}
function refresh(): void {
  void cap.load(true)
}
function goTarget(): void {
  store.setActiveService('cloud115')
}
</script>

<template>
  <article class="svc-panel" data-panel="rapid">
    <PanelHeader
      :icon="RAPID_ICON"
      service="rapid"
      title="Rapid 转存"
      subtitle="直接读取分享 · 115 秒传 · 普通上传"
      :show-status-pill="false"
    >
      <template #actions>
        <button
          type="button"
          class="rapid-refresh-btn"
          data-action="refresh-sources"
          :disabled="cap.loading.value"
          @click="refresh"
        >
          <Icon name="refresh" :size="14" :class="{ 'is-spinning': cap.loading.value }" />
          {{ cap.loading.value ? '读取中…' : '刷新状态' }}
        </button>
      </template>
    </PanelHeader>

    <div class="svc-panel-body">
      <section class="svc-section rapid-flow-section">
        <RapidSourceFlow
          :providers="cap.providers.value"
          :loading="cap.loading.value"
          :target="target"
          @configure-target="goTarget"
        />
      </section>

      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">分享来源</span>
          <span class="svc-section-meta">凭据加密保存 · 只写入不回显</span>
        </div>
        <RapidSourceGrid
          :providers="cap.providers.value"
          :loading="cap.loading.value"
          :unreachable="cap.unreachable.value"
          @select="openSource"
          @retry="refresh"
        />
      </section>

      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">运行参数</span>
          <span class="svc-section-meta">修改后点右下角「应用变更」生效</span>
        </div>
        <RapidRuntimeTuning />
      </section>

      <section v-if="native" class="svc-section">
        <div class="cfg-panel">
          <NativeAccountsCard :providers="['quark', 'uc', 'cloud189']" />
        </div>
      </section>
    </div>

    <RapidSourceDrawer
      :open="drawerOpen"
      :provider="activeProvider"
      @close="closeSource"
      @saved="refresh"
    />
  </article>
</template>

<style scoped>
/* 头部刷新：与其它面板 actions 区按钮同高的低调描边胶囊。 */
.rapid-refresh-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
  background: var(--surface-2);
  border: 1px solid var(--border-strong);
  white-space: nowrap;
  transition:
    color var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing);
}
.rapid-refresh-btn:hover:not(:disabled) {
  color: var(--text-strong);
  border-color: var(--accent);
}
.rapid-refresh-btn:disabled {
  cursor: wait;
  opacity: 0.7;
}
.rapid-refresh-btn:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-refresh-btn .is-spinning {
  animation: rapid-refresh-spin 0.8s linear infinite;
}
@keyframes rapid-refresh-spin {
  to {
    transform: rotate(360deg);
  }
}
.rapid-flow-section {
  padding-top: 18px;
}
</style>
