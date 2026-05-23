// composables/useSync.ts —— 全局同步状态门面（薄包装 app store）

import { storeToRefs } from 'pinia'
import { useAppStore } from '@/stores/app'

export function useSync() {
  const store = useAppStore()
  const { lastSyncTs } = storeToRefs(store)
  return {
    lastSyncTs,
    markSynced: store.markSynced,
    triggerRefresh: store.triggerRefresh,
    onRefresh: store.onRefresh,
  }
}
