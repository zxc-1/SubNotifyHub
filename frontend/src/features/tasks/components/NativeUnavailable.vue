<script setup lang="ts">
// features/tasks/components/NativeUnavailable.vue —— 原生媒体后端不可用时，整页说明原因（不报错）
// 原因码来自能力表（stores/mediaCapabilities.ts）；「重新检查」强制重读 /capabilities。
// name 是页面名（任务中心、订阅……），写进标题和升级提示。
import { computed } from 'vue'
import EmptyState from '@/components/EmptyState.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'

const props = withDefaults(defineProps<{ name?: string }>(), { name: '任务中心' })
const caps = useMediaCapabilities()

const REASONS: Record<string, (name: string) => string> = {
  NOT_DEPLOYED: (name) => `当前后端版本没有原生媒体接口，升级后才能用${name}。`,
  MEDIA_WORKFLOWS_DISABLED: () => '原生媒体后端没有启用，订阅和任务仍由 MediaHelp 管理。',
  NETWORK: () => '连不上后端，检查网络后再试。',
  NO_API_CLIENT: () => '页面没有拿到接口客户端，刷新页面再试。',
}

const description = computed(() => {
  const reason = caps.reason
  if (!reason) return '原生媒体后端暂时不可用。'
  return REASONS[reason]?.(props.name) ?? `原生媒体后端暂时不可用（${reason}）。`
})
</script>

<template>
  <EmptyState
    class="tc-unavailable"
    icon="alert"
    :title="`${name}暂时不可用`"
    :description="description"
  >
    <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="caps.refresh()">
      重新检查
    </button>
  </EmptyState>
</template>
