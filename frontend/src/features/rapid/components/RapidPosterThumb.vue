<script setup lang="ts">
// features/rapid/components/RapidPosterThumb.vue —— 秒传任务海报缩略图
// 有 poster_url：懒加载出图，加载失败自动降级；无 poster_url：accent 渐变占位卡
// （影视用胶片/电视图标，非视频文件用扩展名角标）。尺寸由父级容器约束（2:3）。

import { computed, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import type { RapidMediaInfo } from '../types'

const props = defineProps<{
  media?: RapidMediaInfo | null
  /** 占位角标用：从文件名提取扩展名 */
  fileName: string
}>()

const failed = ref(false)
// 同一张卡在虚拟列表里会被复用渲染不同任务，海报换了要重置失败态。
watch(
  () => props.media?.poster_url,
  () => {
    failed.value = false
  },
)

const posterUrl = computed(() => (failed.value ? null : props.media?.poster_url || null))
const kind = computed(() => props.media?.kind || 'file')
const ext = computed(() => {
  const name = props.fileName || ''
  const idx = name.lastIndexOf('.')
  if (idx <= 0 || idx === name.length - 1) return ''
  return name.slice(idx + 1).toUpperCase().slice(0, 5)
})
</script>

<template>
  <div class="rapid-poster" :class="{ 'has-image': !!posterUrl }">
    <img
      v-if="posterUrl"
      :src="posterUrl"
      :alt="media?.title || fileName"
      loading="lazy"
      referrerpolicy="no-referrer"
      @error="failed = true"
    />
    <div v-else class="rapid-poster-placeholder">
      <Icon :name="kind === 'tv' ? 'tv' : 'film'" :size="22" :stroke-width="1.6" />
      <span v-if="ext" class="rapid-poster-ext">{{ ext }}</span>
    </div>
  </div>
</template>
