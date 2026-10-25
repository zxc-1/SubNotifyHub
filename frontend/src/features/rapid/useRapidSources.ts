import { computed, ref } from 'vue'
import { AbortError } from '@/api/errors'
import { useRapidApi } from './api'
import type { RapidSourceCapabilities } from './types'

export function useRapidSources() {
  const api = useRapidApi()
  const loading = ref(false)
  const result = ref<RapidSourceCapabilities | null>(null)
  const unreachable = ref(false)
  let controller: AbortController | null = null

  const providers = computed(() => result.value?.providers ?? [])
  const configuredCount = computed(() => providers.value.filter((r) => r.configured).length)
  const total = computed(() => providers.value.length)

  // 后发请求作废先发，避免旧来源状态覆盖刷新结果。
  async function run(
    fetcher: (signal: AbortSignal) => Promise<RapidSourceCapabilities>,
  ): Promise<void> {
    controller?.abort()
    const requestController = new AbortController()
    controller = requestController
    loading.value = true
    unreachable.value = false
    try {
      const nextResult = await fetcher(requestController.signal)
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

  // 读取来源配置状态，不执行账号健康探测。
  function load(refresh: boolean): Promise<void> {
    return run((signal) => api.capabilities.get(refresh, signal))
  }

  function dispose(): void {
    controller?.abort()
    controller = null
  }

  return { loading, result, unreachable, providers, configuredCount, total, load, dispose }
}
