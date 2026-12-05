// features/subscriptions/useAccountLabels.ts —— 订阅页里网盘账号的显示名（「存到」、账号筛选、清理分组）
// 页面挂上时读一次 cloud-accounts 拿账号名，写法同目录选择器（网盘 · 账号名）。
// 读不到不挡页面：先用 capabilities 里的绑定（bindingLabel 的退路），读到了自动换成名字。
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { bindingLabel, useMediaDirectoriesApi } from '@/api/media/directories'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import type { CloudAccountView } from '@/types/media'

export function useAccountLabels(): (bindingId: string) => string {
  const dirs = useMediaDirectoriesApi()
  const caps = useMediaCapabilities()
  const accounts = ref<CloudAccountView[]>([])
  const controller = new AbortController()

  onMounted(() => {
    dirs.cloudAccounts(controller.signal).then(
      (list) => {
        accounts.value = list
      },
      // 账号名只用来显示；没读到时显示网盘和绑定尾号，页面其他部分照常用
      () => undefined,
    )
  })
  onBeforeUnmount(() => controller.abort('closed'))

  return (bindingId) => bindingLabel(bindingId, accounts.value, caps.data?.target_bindings ?? [])
}
