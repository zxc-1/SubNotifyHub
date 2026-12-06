<script setup lang="ts">
// features/strm/components/StrmGate.vue —— STRM 各子页共用的外壳（设计 6.3）
// 页头导航（MediaShell 里有 STRM 的二级分段）；原生后端不可用、STRM 不可用（features.strm）时整页说明原因。
import { computed, onMounted } from 'vue'
import EmptyState from '@/components/EmptyState.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { codeTitle } from '@/api/media/errors'
import MediaShell from '@/features/media/components/MediaShell.vue'
import NativeUnavailable from '@/features/tasks/components/NativeUnavailable.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'

const caps = useMediaCapabilities()
onMounted(() => void caps.load())

const feature = computed(() => caps.feature('strm'))
const reason = computed(() => {
  const code = feature.value.reason
  return code ? (codeTitle(code) ?? code) : '原生 STRM 暂时不可用。'
})
</script>

<template>
  <main class="m-page strm-page">
    <div class="m-page-inner">
      <MediaShell />
      <NativeUnavailable v-if="caps.status === 'unavailable'" name="STRM" />
      <LoadingCard v-else-if="!caps.available" message="正在检查原生媒体后端…" />
      <EmptyState
        v-else-if="!feature.available"
        data-test="feature-unavailable"
        icon="alert"
        title="STRM 暂时不可用"
        :description="reason"
      >
        <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="caps.refresh()">
          重新检查
        </button>
      </EmptyState>
      <slot v-else />
    </div>
  </main>
</template>
