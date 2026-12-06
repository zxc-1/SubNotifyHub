// features/config/components/native/nativeConfig.ts —— 配置页原生卡片共用的 /api/media/config
// 几张卡片（HDHive 的搜索方式和授权应用，P2c 的 Telegram 账号、资源搜索）都改全局配置的某一块，
// 共用一个版本号。页面里只读一份放这里：哪张卡片存了都换成新的版本号和取值，别的卡片
// 交的时候就用新版本，不会因为同一页的另一张卡片刚存过就 409。
import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import { useMediaSystemApi } from '@/api/media/system'
import type { ConfigView } from '@/types/media'

export const useNativeConfig = defineStore('nativeMediaConfig', () => {
  const system = useMediaSystemApi()
  const view = shallowRef<ConfigView | null>(null)
  const loading = ref(false)
  const error = shallowRef<unknown>(null)
  let inflight: Promise<void> | null = null

  const revision = computed(() => view.value?.revision ?? 0)
  const values = computed(() => view.value?.values ?? null)
  const secretStatus = computed(() => view.value?.secret_status ?? {})

  /** 重新读；同时有几张卡片要读时只发一次 */
  function load(): Promise<void> {
    if (inflight) return inflight
    loading.value = true
    error.value = null
    inflight = system
      .config()
      .then((next) => {
        view.value = next
      })
      .catch((err) => {
        error.value = err
      })
      .finally(() => {
        loading.value = false
        inflight = null
      })
    return inflight
  }

  /** 写成以后后端回的新配置：版本号只往前走 */
  function adopt(next: ConfigView): void {
    if (!view.value || next.revision >= view.value.revision) view.value = next
  }

  return { view, revision, values, secretStatus, loading, error, load, adopt }
})
