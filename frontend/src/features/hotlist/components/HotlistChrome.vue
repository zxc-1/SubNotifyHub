<script setup lang="ts">
// components/HotlistChrome.vue —— 热榜三个子页共用的页面根：m-page + 媒体管理页头（MediaShell，含热榜二级分段）+ 全局提示 + slot 内容。
// 页头右侧的主操作由各子页通过 actions 插槽注入；「用豆瓣链接订阅」弹窗在这里挂一份，三个子页共用。
// 全局开关（HOTLIST_ENABLED / HOTLIST_AUTO_CREATE_SUBS）关闭时三页都提示；needsChat 的页面（发现榜单）另外提示没有默认会话。
import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useHotlistStore } from '../store'
import MediaShell from '@/features/media/components/MediaShell.vue'
import Icon from '@/components/Icon.vue'
import AddSubModal from './AddSubModal.vue'
import type { AddSubscriptionInput } from '../api'
import { ADD_TIMEOUT_TEXT, LONG_TOAST_MS, addResultToast } from '../hotlistView'

// 抽屉 / 弹窗根节点带 .legacy-page，token 与复位来自 shared-base.css
import '@/styles/shared-base.css'

withDefaults(defineProps<{ needsChat?: boolean }>(), { needsChat: false })

const store = useHotlistStore()
const toast = useToast()
const { addModal } = storeToRefs(store)
const addSubmitting = ref(false)

// 失败时保留弹窗和已填内容，方便改完重试；超时时订阅多半已建好，关掉弹窗刷新，免得重复提交
async function onSubmitAdd(input: AddSubscriptionInput): Promise<void> {
  if (addSubmitting.value) return
  addSubmitting.value = true
  try {
    const r = await store.addSubscription(input)
    if (!r.ok && !r.timeout) {
      toast.error(`添加失败：${r.detail ?? ''}`)
      return
    }
    if (r.ok) {
      const t = addResultToast(r.result, '添加成功')
      if (t.long) toast[t.tone](t.text, { duration: LONG_TOAST_MS })
      else toast[t.tone](t.text)
    } else {
      toast.warn(ADD_TIMEOUT_TEXT, { duration: LONG_TOAST_MS })
    }
    store.closeAddModal()
    await store.loadList()
  } finally {
    addSubmitting.value = false
  }
}
</script>

<template>
  <main class="m-page hotlist-page">
    <div class="m-page-inner">
      <MediaShell class="hl-head">
        <template v-if="$slots.actions" #actions>
          <slot name="actions" />
        </template>
      </MediaShell>

      <section v-if="!store.hotlistEnabled" class="hl-notice m-card" aria-label="榜单检查已关闭">
        <span class="hl-notice-icon" aria-hidden="true"><Icon name="alert" :size="18" /></span>
        <div class="hl-notice-text">
          <h3>榜单检查已关闭</h3>
          <p>配置项 <code>HOTLIST_ENABLED</code> 为关：后端不会检查榜单，快照不再更新，也不会自动建订阅。</p>
        </div>
      </section>
      <section v-else-if="!store.autoCreateEnabled" class="hl-notice m-card" aria-label="自动建订阅已关闭">
        <span class="hl-notice-icon" aria-hidden="true"><Icon name="alert" :size="18" /></span>
        <div class="hl-notice-text">
          <h3>自动建订阅已关闭</h3>
          <p>配置项 <code>HOTLIST_AUTO_CREATE_SUBS</code> 为关：榜单照常检查、快照照常更新，但不会建订阅，「补抓」也用不了。</p>
        </div>
      </section>
      <section v-if="needsChat && store.ready && !store.prefChatId" class="hl-notice m-card" aria-label="没有默认会话">
        <span class="hl-notice-icon" aria-hidden="true"><Icon name="alert" :size="18" /></span>
        <div class="hl-notice-text">
          <h3>没有默认会话</h3>
          <p>配置里没有设置 <code>TG_CHAT_ID</code>，这里没法一键订阅。可以用「链接订阅」手动填 Chat ID，或者先去配置里设置。</p>
        </div>
      </section>

      <slot />
    </div>

    <AddSubModal
      :open="addModal.open"
      :pref-chat-id="store.prefChatId"
      :default-rules="store.defaultRules"
      :subs="store.subs"
      :submitting="addSubmitting"
      @close="store.closeAddModal()"
      @submit="onSubmitAdd"
    />
  </main>
</template>

<style scoped>
/* 热榜三页没有统计行，页头（含二级分段）与内容之间补足间距 */
.hotlist-page .hl-head {
  margin-bottom: 18px;
}
.hl-notice {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 18px;
  padding: 14px 18px;
}
.hl-notice-icon {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 11px;
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 13%, transparent);
}
.hl-notice-text {
  min-width: 0;
}
.hl-notice-text h3 {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--m-text);
}
.hl-notice-text p {
  margin-top: 3px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.hl-notice-text code {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: var(--fs-xs);
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--m-fill-2);
}
@media (max-width: 768px) {
  .hl-notice {
    align-items: flex-start;
    padding: 12px 14px;
  }
}
</style>
