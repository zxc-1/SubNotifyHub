<script setup lang="ts">
// features/config/components/SwitchTrack.vue —— 开关的轨道和滑块（纯展示）
// 语义（role="switch"、aria-checked、点击）由外层按钮负责：FieldSwitch 和通知器的渠道行共用。

interface Props {
  on: boolean
  tone?: 'default' | 'warn'
}
withDefaults(defineProps<Props>(), { tone: 'default' })
</script>

<template>
  <span class="switch-track" :class="{ on, warn: tone === 'warn' }" aria-hidden="true">
    <span class="switch-knob" />
  </span>
</template>

<style scoped>
.switch-track {
  position: relative;
  flex: 0 0 36px;
  width: 36px;
  height: 20px;
  border-radius: 999px;
  background: var(--border-strong);
  transition: background-color var(--motion-fast) var(--easing);
}
.switch-knob {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.3);
  transition: transform var(--motion-fast) var(--easing);
}
.switch-track.on {
  background: var(--accent);
}
.switch-track.on.warn {
  background: var(--state-warning);
}
.switch-track.on .switch-knob {
  transform: translateX(16px);
}
</style>
