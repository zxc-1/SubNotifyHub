// features/config/components/native/useNativeGate.ts —— 配置页的原生卡片什么时候出现
// 只在原生媒体后端可用时出现（能力表 enabled=true）。后端没有原生接口（404）、关着、读不到时
// 配置页和现在完全一样（设计 4.5、第 9 节「前端可以先合进 main」）。能力表缓存 60 秒，各卡片共用。
import { computed, onMounted, type ComputedRef } from 'vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'

export function useNativeGate(): ComputedRef<boolean> {
  const caps = useMediaCapabilities()
  onMounted(() => void caps.load())
  return computed(() => caps.available)
}
