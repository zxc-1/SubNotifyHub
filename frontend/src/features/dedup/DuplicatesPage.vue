<script setup lang="ts">
// features/dedup/DuplicatesPage.vue —— 去重检测主页（重复清理 tab）
// 旧版蓝本：templates/pages/admin_dedup.html #page-duplicates + static/admin_dedup/src/pages/duplicates.js

import { onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import LoadingCard from '@/components/LoadingCard.vue'
import ErrorCard from '@/components/ErrorCard.vue'

import MediaHero from './components/MediaHero.vue'
import DedupTabSeg from './components/DedupTabSeg.vue'
import ProgressDock from './components/ProgressDock.vue'
import FilterBar from './components/FilterBar.vue'
import GroupGrid from './components/GroupGrid.vue'
import GroupDrawer from './components/GroupDrawer.vue'
import { useDedupStore } from './store'

import '@/styles/shared-base.css'
import './dedup.css'

const store = useDedupStore()
const { groups } = storeToRefs(store)

onMounted(() => {
  void store.loadGroups()
  void store.refreshActiveScan()
})
onBeforeUnmount(() => {
  store.stopScanPolling()
})
</script>

<template>
  <div class="legacy-page legacy-page-dedup">
    <MediaHero />
    <DedupTabSeg />

    <main class="dedup-page">
      <div class="dedup-inner">
        <section id="page-duplicates" class="dedup-tab-panel" role="tabpanel">
          <FilterBar />

          <ErrorCard
            v-if="groups.error"
            :message="groups.error"
            :retry="() => store.loadGroups()"
          />
          <LoadingCard
            v-else-if="groups.loading && !groups.items.length"
            message="加载重复组…"
          />
          <GroupGrid v-else />
        </section>
      </div>
    </main>

    <ProgressDock />
    <GroupDrawer />
  </div>
</template>
