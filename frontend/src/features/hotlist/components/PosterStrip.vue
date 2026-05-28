<script setup lang="ts">
// components/PosterStrip.vue —— 订阅卡顶部 3 张缩略海报
// 旧版 DOM: .sub-card-posters > .sub-card-poster (img) / .sub-card-poster-empty
import { computed } from 'vue'
import type { SnapshotItem } from '../api'

interface Props {
  items?: SnapshotItem[]
  count?: number
}

const props = withDefaults(defineProps<Props>(), { count: 3, items: () => [] })

const visible = computed(() => (props.items ?? []).filter((x) => x && x.cover).slice(0, props.count))
const placeholders = computed(() => Math.max(0, props.count - visible.value.length))

function onImgError(e: Event): void {
  const img = e.target as HTMLImageElement
  const wrap = img.closest('.sub-card-poster')
  if (wrap) wrap.classList.add('is-empty')
  img.style.display = 'none'
}
</script>

<template>
  <div v-if="visible.length" class="sub-card-posters">
    <div v-for="(item, idx) in visible" :key="`p-${idx}`" class="sub-card-poster">
      <a
        v-if="item.url"
        :href="item.url"
        target="_blank"
        rel="noopener noreferrer"
        tabindex="-1"
      >
        <img
          :src="item.cover"
          alt=""
          referrerpolicy="no-referrer"
          loading="lazy"
          @error="onImgError"
        />
      </a>
      <img
        v-else
        :src="item.cover"
        alt=""
        referrerpolicy="no-referrer"
        loading="lazy"
        @error="onImgError"
      />
    </div>
    <div v-for="i in placeholders" :key="`ph-${i}`" class="sub-card-poster-empty">—</div>
  </div>
</template>
