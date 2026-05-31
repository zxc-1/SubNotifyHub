<script setup lang="ts">
// features/auth/components/AuthLayout.vue —— 认证页共享布局
// 提供：海报墙背景 + 粒子效果 + 渐变遮罩 + 居中容器

import { ref, onMounted } from 'vue'
import PosterWall from './PosterWall.vue'

// 生成随机粒子位置
interface Particle {
  id: number
  left: string
  top: string
  delay: string
  duration: string
  size: string
}

const particles = ref<Particle[]>([])

onMounted(() => {
  // 生成 12 个随机粒子
  particles.value = Array.from({ length: 12 }, (_, i) => ({
    id: i,
    left: `${Math.random() * 100}%`,
    top: `${Math.random() * 100}%`,
    delay: `${Math.random() * 8}s`,
    duration: `${8 + Math.random() * 4}s`,
    size: `${3 + Math.random() * 3}px`,
  }))
})
</script>

<template>
  <div class="auth-layout">
    <!-- 海报墙背景 -->
    <PosterWall />

    <!-- 渐变遮罩 -->
    <div class="auth-overlay"></div>

    <!-- 浮动粒子 -->
    <div class="auth-particles">
      <div
        v-for="p in particles"
        :key="p.id"
        class="auth-particle"
        :style="{
          left: p.left,
          top: p.top,
          animationDelay: p.delay,
          animationDuration: p.duration,
          width: p.size,
          height: p.size,
        }"
      ></div>
    </div>

    <!-- 内容插槽 -->
    <div class="auth-content">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.auth-layout {
  position: relative;
  min-height: 100dvh;
  overflow: hidden;
}

.auth-overlay {
  position: fixed;
  inset: 0;
  z-index: 1;
  background: radial-gradient(
      circle at 50% 50%,
      transparent 0%,
      var(--bg) 70%
    ),
    linear-gradient(
      180deg,
      var(--bg) 0%,
      transparent 30%,
      transparent 70%,
      var(--bg) 100%
    );
  pointer-events: none;
}

.auth-particles {
  position: fixed;
  inset: 0;
  z-index: 2;
  pointer-events: none;
}

.auth-particle {
  position: absolute;
  background: var(--accent);
  border-radius: 50%;
  opacity: 0.4;
  box-shadow: 0 0 20px var(--accent-glow);
  animation: particle-float 8s ease-in-out infinite;
}

@keyframes particle-float {
  0%,
  100% {
    transform: translate(0, 0);
    opacity: 0.2;
  }
  50% {
    transform: translate(30px, -50px);
    opacity: 0.6;
  }
}

.auth-content {
  position: relative;
  z-index: 10;
  min-height: 100dvh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}

@media (max-width: 640px) {
  .auth-content {
    padding: 20px;
  }
}
</style>
