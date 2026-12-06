<script setup lang="ts">
// features/strm/components/StrmGate.vue —— STRM 各子页共用的外壳（设计 6.3）
// 页头导航（MediaShell 里有 STRM 的二级分段）；原生后端不可用、STRM 不可用（features.strm）时整页说明原因。
// soft（设置页用）：STRM 不可用时只在上面提示原因，内容照常显示（改设置不依赖 STRM 能不能跑）。
import { computed, onMounted } from 'vue'
import EmptyState from '@/components/EmptyState.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { codeTitle } from '@/api/media/errors'
import MediaShell from '@/features/media/components/MediaShell.vue'
import NativeUnavailable from '@/features/tasks/components/NativeUnavailable.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'

const props = withDefaults(defineProps<{ soft?: boolean }>(), { soft: false })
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
      <template v-else-if="props.soft">
        <p
          v-if="!feature.available"
          class="strm-gate-warn m-card"
          role="status"
          data-test="feature-warning"
        >
          STRM 暂时不可用：{{ reason }}。设置照样能改。
          <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="caps.refresh()">
            重新检查
          </button>
        </p>
        <slot />
      </template>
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

<style scoped>
.strm-gate-warn {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  margin: 16px 0 0;
  padding: 10px 14px;
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
</style>
