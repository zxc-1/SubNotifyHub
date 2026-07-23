// features/rapid/useOpenListCapability.ts —— OpenList 能力探测的可共享状态
// 从 RapidCapabilityStatus.vue 抽出：header 状态摘要与 body 能力网格共用同一份探测结果，
// 避免两处各请求一次。AbortController 竞态处理与原组件保持一致（后发请求作废先发）。

import { computed, ref } from 'vue'
import { AbortError } from '@/api/errors'
import { useRapidApi } from './api'
import type { RapidOpenListCapabilities } from './types'

export function useOpenListCapability() {
  const api = useRapidApi()
  const loading = ref(false)
  const result = ref<RapidOpenListCapabilities | null>(null)
  const unreachable = ref(false)
  let controller: AbortController | null = null

  const providers = computed(() => result.value?.providers ?? [])
  const readyCount = computed(() => providers.value.filter((r) => r.status === 'ready').length)
  const total = computed(() => providers.value.length)
  const isLegacy = computed(() => result.value?.mode === 'legacy_create_probe')

  async function load(refresh: boolean): Promise<void> {
    controller?.abort()
    const requestController = new AbortController()
    controller = requestController
    loading.value = true
    unreachable.value = false
    try {
      const nextResult = await api.capabilities.get(refresh, requestController.signal)
      if (controller === requestController) {
        result.value = nextResult
      }
    } catch (error) {
      if (controller === requestController && !(error instanceof AbortError)) {
        result.value = null
        unreachable.value = true
      }
    } finally {
      if (controller === requestController) {
        controller = null
        loading.value = false
      }
    }
  }

  function dispose(): void {
    controller?.abort()
    controller = null
  }

  return { loading, result, unreachable, providers, readyCount, total, isLegacy, load, dispose }
}
