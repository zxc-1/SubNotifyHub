<script setup lang="ts">
// features/tasks/DeliveriesPage.vue —— 任务中心·投递记录（设计 6.1）
// Emby 刷新和通知的回执，含订阅的管理通知；点「查看任务」在同一个详情抽屉里打开。
import { onMounted, ref } from 'vue'
import LoadingCard from '@/components/LoadingCard.vue'
import MediaShell from '@/features/media/components/MediaShell.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import DeliveryList from './components/DeliveryList.vue'
import JobDrawer from './components/JobDrawer.vue'
import NativeUnavailable from './components/NativeUnavailable.vue'
import './tasks.css'

const caps = useMediaCapabilities()
const selectedJob = ref<string | null>(null)
const now = ref(Date.now())

onMounted(() => void caps.load())
</script>

<template>
  <main class="m-page tc-page">
    <div class="m-page-inner">
      <MediaShell />
      <NativeUnavailable v-if="caps.status === 'unavailable'" />
      <LoadingCard v-else-if="!caps.available" message="正在检查原生媒体后端…" />
      <DeliveryList v-else :now="now" @open-job="(id) => (selectedJob = id)" />
    </div>
    <JobDrawer :job-id="selectedJob" :now="now" @close="selectedJob = null" />
  </main>
</template>
