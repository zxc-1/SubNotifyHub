<script setup lang="ts">
// features/subscriptions/components/ProgressRing.vue —— 订阅卡上的进度环（已保存 / 想要）
// 总集数未知（wanted 为 null）时画虚线圈写「?」，不画假的百分比；追齐了换成成功色。
import { computed } from 'vue'

const props = withDefaults(defineProps<{ ratio: number | null; size?: number }>(), { size: 40 })

const R = 16
const CIRCUMFERENCE = 2 * Math.PI * R

const percent = computed(() =>
  props.ratio === null ? null : Math.round(Math.min(1, Math.max(0, props.ratio)) * 100),
)
const offset = computed(() => CIRCUMFERENCE * (1 - (percent.value ?? 0) / 100))
const label = computed(() => (percent.value === null ? '总集数未知' : `进度 ${percent.value}%`))
</script>

<template>
  <span
    class="pr"
    :class="{ 'is-unknown': percent === null, 'is-done': percent === 100 }"
    role="img"
    :aria-label="label"
    :style="{ width: `${size}px`, height: `${size}px` }"
  >
    <svg viewBox="0 0 40 40" aria-hidden="true">
      <circle class="pr-track" cx="20" cy="20" :r="R" />
      <circle
        v-if="percent !== null"
        class="pr-bar"
        cx="20"
        cy="20"
        :r="R"
        :stroke-dasharray="CIRCUMFERENCE"
        :stroke-dashoffset="offset"
      />
    </svg>
    <span class="pr-text m-num" aria-hidden="true">{{
      percent === null ? '?' : `${percent}%`
    }}</span>
  </span>
</template>

<style scoped>
.pr {
  position: relative;
  display: inline-grid;
  place-items: center;
  flex-shrink: 0;
}
.pr svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  transform: rotate(-90deg);
}
.pr-track,
.pr-bar {
  fill: none;
  stroke-width: 3.5;
}
.pr-track {
  stroke: color-mix(in srgb, #fff 16%, transparent);
}
.pr.is-unknown .pr-track {
  stroke-dasharray: 3 4;
}
.pr-bar {
  stroke: var(--accent-2);
  stroke-linecap: round;
  filter: drop-shadow(0 0 4px color-mix(in srgb, var(--accent-2) 60%, transparent));
  transition: stroke-dashoffset 0.6s var(--easing);
}
.pr.is-done .pr-bar {
  stroke: var(--state-success);
  filter: drop-shadow(0 0 4px color-mix(in srgb, var(--state-success) 60%, transparent));
}
.pr-text {
  position: relative;
  font-size: 10.5px;
  font-weight: 700;
  color: #fff;
}
@media (prefers-reduced-motion: reduce) {
  .pr-bar {
    transition: none;
  }
}
</style>
