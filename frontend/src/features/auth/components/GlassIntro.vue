<script setup lang="ts">
import { ref, onMounted } from 'vue'

const show = ref(true)

onMounted(() => {
  setTimeout(() => {
    show.value = false
  }, 3500)
})
</script>

<template>
  <Transition name="intro-fade">
    <div v-if="show" class="glass-intro">
      <div class="intro-particles">
        <div
          v-for="i in 100"
          :key="i"
          class="intro-particle"
          :style="{
            left: (i % 10) * 10 + '%',
            top: Math.floor(i / 10) * 10 + '%',
            animationDelay: (i * 0.01) + 's'
          }"
        ></div>
      </div>
      <div class="intro-logo">
        <img src="/static/img/icon.png" alt="SubNotifyHub" width="120" height="120" />
        <div class="intro-glow"></div>
      </div>
      <div class="intro-wave"></div>
    </div>
  </Transition>
</template>

<style scoped>
.glass-intro {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: #0a0a0f;
  z-index: 9999;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}

.intro-particles {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
}

.intro-particle {
  position: absolute;
  width: 4px;
  height: 4px;
  background: #6366f1;
  border-radius: 50%;
  opacity: 0;
  animation: particle-converge 2s ease-out forwards;
}

@keyframes particle-converge {
  0% {
    transform: translate(0, 0) scale(0);
    opacity: 0;
  }
  50% {
    opacity: 1;
  }
  100% {
    transform: translate(calc(50vw - 50%), calc(50vh - 50%)) scale(0.5);
    opacity: 0;
  }
}

.intro-logo {
  position: relative;
  z-index: 10;
  animation: logo-appear 1s ease-out 2s backwards;
}

.intro-logo img {
  display: block;
  border-radius: 28px;
  box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.1),
              0 20px 60px rgba(99, 102, 241, 0.4);
}

@keyframes logo-appear {
  0% {
    transform: scale(0);
    opacity: 0;
  }
  50% {
    transform: scale(1.2);
  }
  100% {
    transform: scale(1);
    opacity: 1;
  }
}

.intro-glow {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 200px;
  height: 200px;
  background: radial-gradient(circle, rgba(99, 102, 241, 0.6) 0%, transparent 70%);
  border-radius: 50%;
  filter: blur(40px);
  animation: glow-pulse 2s ease-in-out 2s infinite;
}

@keyframes glow-pulse {
  0%, 100% {
    transform: translate(-50%, -50%) scale(1);
    opacity: 0.6;
  }
  50% {
    transform: translate(-50%, -50%) scale(1.3);
    opacity: 0.8;
  }
}

.intro-wave {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 100px;
  height: 100px;
  border: 2px solid rgba(99, 102, 241, 0.5);
  border-radius: 50%;
  animation: wave-expand 1.5s ease-out 2.5s forwards;
}

@keyframes wave-expand {
  0% {
    width: 100px;
    height: 100px;
    opacity: 1;
  }
  100% {
    width: 200vw;
    height: 200vw;
    opacity: 0;
  }
}

.intro-fade-leave-active {
  transition: opacity 0.5s ease;
}

.intro-fade-leave-to {
  opacity: 0;
}
</style>
