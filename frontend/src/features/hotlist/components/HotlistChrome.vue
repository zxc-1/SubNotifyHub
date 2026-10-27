<script setup lang="ts">
// components/HotlistChrome.vue —— 热榜 3 子页共享 chrome
// 统一导航（MediaNav，含一级 tab + 热榜二级 seg）+ slot 内容。
// 区块：.legacy-page-hotlist > .hl-page > .hl-inner > MediaNav + <slot>

import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useHotlistStore } from '../store'
import MediaNav from '@/features/dedup/components/MediaNav.vue'
import AddSubModal from './AddSubModal.vue'
import type { AddSubscriptionInput } from '../api'
import { loadDeliveryPrefs, type DeliveryPrefs } from '../utils'

const store = useHotlistStore()
const toast = useToast()
const { addModal } = storeToRefs(store)
const addSubmitting = ref(false)

// 三个子页共用这一份「添加订阅」弹窗；失败时保留弹窗和已填内容，方便改完重试。
async function onSubmitAdd(input: AddSubscriptionInput): Promise<void> {
  if (addSubmitting.value) return
  addSubmitting.value = true
  try {
    const r = await store.addSubscription(input)
    if (r?.ok === false) {
      toast.error(`添加失败：${r.detail ?? ''}`)
      return
    }
    toast.success('添加成功')
    store.closeAddModal()
    await store.loadList()
  } finally {
    addSubmitting.value = false
  }
}

const deliveryPrefs = ref<DeliveryPrefs>(loadDeliveryPrefs())
</script>

<template>
  <div class="legacy-page legacy-page-hotlist">
    <main class="hl-page">
      <div class="hl-inner">
        <div class="page-head">
          <MediaNav />
        </div>
        <slot />
      </div>
    </main>

    <AddSubModal
      :open="addModal.open"
      :pref-chat-id="store.prefChatId"
      :default-rules="store.defaultRules"
      :prefs="deliveryPrefs"
      :submitting="addSubmitting"
      @close="store.closeAddModal()"
      @submit="onSubmitAdd"
    />
  </div>
</template>

<style scoped>
/* hotlist 页面布局容器私有样式（从 hotlist.css 迁入，去 .legacy-page-hotlist 前缀）。
   .hl-tab-panel 过渡等留全局。 */
.hl-page {
  min-height: calc(100dvh - 65px);
}
/* .page-head 与内容的间距：hotlist.css 的 .legacy-page-hotlist *{margin:0}
   通配复位把 shared-base 的 .page-head{margin-bottom:24px} 清零了（同 0,1,0
   特异度且靠后胜出）。此处 scoped 选择器带 [data-v-*]，特异度更高，
   统一为三个子页（我的订阅/发现榜单/默认规则）恢复导航与内容的间距。 */
.page-head {
  margin-bottom: 20px;
}
/* 顶部 padding 对齐 .dedup-inner（<768→18 / 768–1024→20 / ≥1024→22），
   避免共享的 MediaNav 在热榜页比其它三页高一截，点「热榜订阅」时整页上跳。
   横向 padding 保持热榜自有梯度。 */
.hl-inner {
  max-width: 1400px;
  margin: 0 auto;
  padding: 18px 12px 60px;
}
@media (min-width: 768px) {
  .hl-inner {
    padding: 20px 18px 60px;
  }
}
@media (min-width: 1024px) {
  .hl-inner {
    padding: 22px 24px 60px;
  }
}
@media (min-width: 1280px) {
  .hl-inner {
    padding: 22px 32px 60px;
  }
}
@media (min-width: 1440px) {
  .hl-inner {
    padding: 22px 40px 60px;
  }
}
</style>
