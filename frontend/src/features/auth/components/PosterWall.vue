<script setup lang="ts">
// features/auth/components/PosterWall.vue —— 海报墙背景组件
// 复用 Dashboard 的海报数据源，添加模糊和视差动画

import { ref, onMounted } from 'vue'

const posterUrls = ref<string[]>([])
const fallbackPosterUrls = Array.from({ length: 8 }, () => '/static/img/poster_placeholder.svg')

onMounted(async () => {
  try {
    // 从后端获取海报墙数据
    const response = await fetch('/admin/api/dashboard/home')
    const json = await response.json()
    const urls = json.success && Array.isArray(json.data?.poster_wall_urls)
      ? json.data.poster_wall_urls.filter((url: unknown) => typeof url === 'string' && url)
      : []
    if (urls.length) {
      posterUrls.value = urls
    } else {
      posterUrls.value = fallbackPosterUrls
    }
  } catch (err) {
    console.warn('Failed to load poster wall:', err)
    posterUrls.value = fallbackPosterUrls
  }
})
</script>

<template>
  <div class="auth-poster-bg">
    <div class="auth-poster-wall">
      <img
        v-for="(url, i) in posterUrls"
        :key="i"
        :src="url"
        alt=""
        loading="lazy"
        decoding="async"
        referrerpolicy="no-referrer"
        class="auth-poster-img"
      />
    </div>
  </div>
</template>

<style scoped>
.auth-poster-bg {
  position: fixed;
  inset: 0;
  z-index: 0;
  overflow: hidden;
}

.auth-poster-wall {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  width: 100%;
  height: 100%;
  padding: 16px;
  filter: blur(8px);
  opacity: 0.3;
  animation: poster-drift 60s ease-in-out infinite;
}

@keyframes poster-drift {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-20px);
  }
}

.auth-poster-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: 8px;
}

/* 亮色主题调整 */
:root[data-theme='light'] .auth-poster-wall {
  filter: blur(8px) brightness(1.2);
  opacity: 0.15;
}

/* 响应式 */
@media (max-width: 640px) {
  .auth-poster-wall {
    grid-template-columns: repeat(2, 1fr);
    gap: 12px;
  }
}

@media (min-width: 641px) and (max-width: 1024px) {
  .auth-poster-wall {
    grid-template-columns: repeat(3, 1fr);
  }
}

/* 减少动画 */
@media (prefers-reduced-motion: reduce) {
  .auth-poster-wall {
    animation: none;
  }
}
</style>
