<script setup lang="ts">
// features/rapid/components/RapidPosterThumb.vue —— 秒传任务海报缩略图
// 有 poster_url：懒加载出图，加载失败自动降级；无 poster_url：类型图标占位
// （影视用胶片/电视图标，非视频文件下面写扩展名）。尺寸由使用方约束（2:3）。
// 默认插槽放海报上的角标（最近完成的集号），跟着海报圆角裁切、一起去色。

import { computed, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import type { RapidMediaInfo } from '../types'

const props = defineProps<{
  media?: RapidMediaInfo | null
  /** 占位角标用：从文件名提取扩展名 */
  fileName: string
}>()

const failed = ref(false)
// 同一个组件实例换了任务（列表按 key 复用、详情抽屉换任务）时海报也会换，要重置失败态。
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
  <!-- span 而不是 div：最近完成的海报格整格是一个按钮，按钮里只能放行内内容 -->
  <span class="rapid-poster" :class="{ 'has-image': !!posterUrl }">
    <img
      v-if="posterUrl"
      :src="posterUrl"
      :alt="media?.title || fileName"
      loading="lazy"
      referrerpolicy="no-referrer"
      @error="failed = true"
    />
    <span v-else class="rapid-poster-placeholder">
      <Icon :name="kind === 'tv' ? 'tv' : 'film'" :size="22" :stroke-width="1.6" />
      <span v-if="ext" class="rapid-poster-ext">{{ ext }}</span>
    </span>
    <slot />
  </span>
</template>
