<script setup lang="ts">
// features/subscriptions/settings/SubscriptionSettingsPage.vue —— 订阅·设置 /admin/subscriptions/settings（设计 6.2「设置」）
// 新订阅的默认值，读写 GET / PATCH /config。原生后端或订阅功能不可用时整页说明原因；
// subscription_backend=mediahelp 时订阅还归 MediaHelp 管，这里只读。
import { computed, onMounted } from 'vue'
import EmptyState from '@/components/EmptyState.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { codeTitle } from '@/api/media/errors'
import MediaShell from '@/features/media/components/MediaShell.vue'
import NativeUnavailable from '@/features/tasks/components/NativeUnavailable.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import { sourceOptions } from '../subscriptionForm'
import SettingsForm from './components/SettingsForm.vue'
import '../subscriptions.css'

const caps = useMediaCapabilities()
onMounted(() => void caps.load())

const feature = computed(() => caps.feature('subscriptions'))
const readOnly = computed(() => caps.subscriptionBackend === 'mediahelp')
const sources = computed(() => sourceOptions(caps.data?.search_sources))
const providers = computed(() => caps.data?.source_providers ?? [])
const featureReason = computed(() => {
  const reason = feature.value.reason
  return reason ? (codeTitle(reason) ?? reason) : '原生订阅暂时不可用。'
})
</script>

<template>
  <main class="m-page subs-page">
    <div class="m-page-inner">
      <MediaShell />

      <NativeUnavailable v-if="caps.status === 'unavailable'" name="订阅" />
      <LoadingCard v-else-if="!caps.available" message="正在检查原生媒体后端…" />
      <EmptyState
        v-else-if="!feature.available"
        data-test="feature-unavailable"
        icon="alert"
        title="订阅暂时不可用"
        :description="featureReason"
      >
        <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="caps.refresh()">
          重新检查
        </button>
      </EmptyState>
      <template v-else>
        <p v-if="readOnly" class="subs-note" data-test="read-only" role="status">
          <Icon name="shield" :size="15" />订阅仍由 MediaHelp 管理，这里只能查看。
        </p>
        <SettingsForm :sources="sources" :providers="providers" :read-only="readOnly" />
      </template>
    </div>
  </main>
</template>
