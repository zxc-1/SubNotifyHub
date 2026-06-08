<script setup lang="ts">
// features/auth/spark/SparkField.vue —— 火花递归生长动画外壳
// 只管生命周期,绘制委托给 sparkEngine(可在测试中 mock):
//  - mode=intro:首次填满 emit 'filled'(供登录开场切场景)
//  - mode=background:无限递归放大,作全站背景
//  - prefers-reduced-motion:定格一帧,不进 RAF 循环
//  - visibilitychange:页面不可见时暂停 RAF,可见时恢复(重置时间基准防跳变)
//  - onBeforeUnmount:cancelAnimationFrame + 移除监听 + engine.destroy()

import { ref, onMounted, onBeforeUnmount } from 'vue'
import { createSparkEngine, type SparkEngine, type SparkAlign } from './sparkEngine'
import { LOGO_PATH, LOGO_VIEWBOX } from './logoPath'

type Mode = 'intro' | 'background'

const props = withDefaults(defineProps<{ mode?: Mode; align?: SparkAlign }>(), {
  mode: 'background',
  align: 'center',
})
const emit = defineEmits<{ (e: 'filled'): void }>()

const canvasRef = ref<HTMLCanvasElement | null>(null)
let engine: SparkEngine | null = null
let raf = 0
let paused = false
let filledEmitted = false

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function frame(time: number): void {
  if (!engine) return
  engine.step(time)
  if (props.mode === 'intro' && engine.filled && !filledEmitted) {
    filledEmitted = true
    emit('filled')
  }
  raf = window.requestAnimationFrame(frame)
}

function startLoop(): void {
  if (paused || raf) return
  raf = window.requestAnimationFrame(frame)
}

function stopLoop(): void {
  if (raf) {
    window.cancelAnimationFrame(raf)
    raf = 0
  }
}

function onVisibility(): void {
  if (document.hidden) {
    paused = true
    stopLoop()
  } else {
    paused = false
    // 恢复时让引擎在下一帧自然重建时间基准,避免 dt 跳变
    startLoop()
  }
}

function onResize(): void {
  engine?.resize()
}

onMounted(() => {
  const cv = canvasRef.value
  if (!cv) return
  engine = createSparkEngine(cv, { logoPath: LOGO_PATH, viewBox: LOGO_VIEWBOX, align: props.align })

  if (prefersReducedMotion()) {
    engine.renderStill(0)
    return
  }

  window.addEventListener('resize', onResize, { passive: true })
  document.addEventListener('visibilitychange', onVisibility)
  startLoop()
})

onBeforeUnmount(() => {
  stopLoop()
  window.removeEventListener('resize', onResize)
  document.removeEventListener('visibilitychange', onVisibility)
  engine?.destroy()
  engine = null
})
</script>

<template>
  <canvas ref="canvasRef" class="spark-field" aria-hidden="true" />
</template>

<style scoped>
.spark-field {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
}
</style>
