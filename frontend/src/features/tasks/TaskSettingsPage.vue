<script setup lang="ts">
// features/tasks/TaskSettingsPage.vue —— 任务中心·设置：worker 数、重试、超时、115 请求节奏（PATCH /config）
// 各工作流自己的策略不放这里（订阅默认值在订阅·设置，整理和命名在整理·设置，见设计 6.6）。
import { onMounted } from 'vue'
import LoadingCard from '@/components/LoadingCard.vue'
import MediaShell from '@/features/media/components/MediaShell.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import NativeUnavailable from './components/NativeUnavailable.vue'
import TaskSettingsForm from './components/TaskSettingsForm.vue'
import './tasks.css'

const caps = useMediaCapabilities()
onMounted(() => void caps.load())
</script>

<template>
  <main class="m-page tc-page">
    <div class="m-page-inner">
      <MediaShell />
      <NativeUnavailable v-if="caps.status === 'unavailable'" />
      <LoadingCard v-else-if="!caps.available" message="正在检查原生媒体后端…" />
      <TaskSettingsForm v-else />
    </div>
  </main>
</template>
