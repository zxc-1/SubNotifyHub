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

const visible = computed(() =>
  (props.items ?? []).filter((x) => x && x.cover).slice(0, props.count),
)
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
      <a v-if="item.url" :href="item.url" target="_blank" rel="noopener noreferrer" tabindex="-1">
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

<style scoped>
/* 海报条私有样式（原 hotlist.css subCard 段 Poster strip 迁入，去 .legacy-page-hotlist 前缀）。
   .sub-card-posters / .sub-card-poster(+ img / :hover / .is-empty / ::after) / .sub-card-poster-empty
   均在本组件模板内，scoped data-v 可命中；全局 token（--accent/--accent-2/--radius-sm/--faint/--easing）继承正常。
   img 既可直挂 .sub-card-poster 也可经 <a> 包裹，descendant 选择器两者皆中。 */
.sub-card-posters {
  display: flex;
  gap: 6px;
  overflow: hidden;
}
.sub-card-poster {
  flex: 1;
  aspect-ratio: 2/3;
  border-radius: var(--radius-sm);
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 8%, transparent), color-mix(in srgb, var(--accent-2) 4%, transparent));
  overflow: hidden;
  position: relative;
}
.sub-card-poster img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  transition: transform 220ms var(--easing);
}
.sub-card-poster:hover img {
  transform: scale(1.04);
}
.sub-card-poster.is-empty {
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 5%, transparent), color-mix(in srgb, var(--accent-2) 3%, transparent));
}
.sub-card-poster.is-empty::after {
  content: '—';
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--faint);
  font-size: var(--fs-sm);
}
.sub-card-poster-empty {
  aspect-ratio: 2/3;
  border-radius: var(--radius-sm);
  background: linear-gradient(135deg, rgba(255, 255, 255, 0.04), rgba(255, 255, 255, 0.02));
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--faint);
  font-size: var(--fs-xs);
}
</style>
