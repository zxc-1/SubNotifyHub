<script setup lang="ts">
// features/crawler/components/tasks/BentoTile.vue —— 便当格 tile 外壳
// 暗色玻璃 + 渐变发丝边（上亮下暗）+ 顶部内高光 + 一团与内容同主题的角落色晕（--bt-glow）。
// 头部：图标 + 中文名（h3）+ 英文小标；hideHead 时只保留视觉隐藏的 h3（读屏仍可按标题跳转）。

import Icon from '@/components/Icon.vue'

withDefaults(
  defineProps<{
    variant: 'live' | 'ingest' | 'alert' | 'ok' | 'volume' | 'rhythm' | 'library'
    name: string
    en?: string
    icon?: string
    hideHead?: boolean
  }>(),
  { en: '', icon: '', hideHead: false },
)
</script>

<template>
  <article class="bt-tile" :class="`is-${variant}`">
    <h3 v-if="hideHead" class="sr-only">{{ name }}</h3>
    <header v-else class="bt-head">
      <span v-if="icon" class="bt-ico" aria-hidden="true"><Icon :name="icon" :size="15" /></span>
      <div class="bt-titles">
        <h3 class="bt-name">{{ name }}</h3>
        <div v-if="en" class="bt-en">{{ en }}</div>
      </div>
      <div v-if="$slots.tools" class="bt-tools"><slot name="tools" /></div>
    </header>
    <slot />
  </article>
</template>

<style scoped>
.bt-tile {
  --bt-glow: rgba(255, 255, 255, 0.06);
  --bt-ico: #fff;
  position: relative;
  overflow: hidden;
  min-width: 0;
  display: flex;
  flex-direction: column;
  padding: 20px 22px;
  border-radius: 22px;
  border: 1px solid transparent;
  background:
    radial-gradient(380px 220px at 0% 0%, var(--bt-glow), transparent 72%) padding-box,
    linear-gradient(180deg, rgba(28, 29, 36, 0.9), rgba(15, 16, 21, 0.92)) padding-box,
    linear-gradient(180deg, rgba(255, 255, 255, 0.16), rgba(255, 255, 255, 0.04) 50%, rgba(255, 255, 255, 0.07)) border-box;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.06),
    0 30px 70px -40px rgba(0, 0, 0, 0.85);
}
:root[data-theme='light'] .bt-tile {
  background:
    radial-gradient(380px 220px at 0% 0%, var(--bt-glow), transparent 72%) padding-box,
    linear-gradient(180deg, #fff, #fafbfd) padding-box,
    linear-gradient(180deg, rgba(15, 23, 42, 0.12), rgba(15, 23, 42, 0.05)) border-box;
  box-shadow:
    inset 0 1px 0 #fff,
    0 24px 50px -34px rgba(15, 23, 42, 0.35);
}
.bt-tile.is-live {
  --bt-glow: rgba(52, 211, 153, 0.16);
}
.bt-tile.is-ingest {
  --bt-glow: rgba(45, 212, 191, 0.14);
  --bt-ico: #2dd4bf;
}
.bt-tile.is-alert {
  --bt-glow: rgba(244, 63, 94, 0.2);
  --bt-ico: #fb7185;
}
.bt-tile.is-ok {
  --bt-glow: rgba(52, 211, 153, 0.14);
  --bt-ico: #34d399;
}
.bt-tile.is-volume {
  --bt-glow: color-mix(in srgb, var(--accent) 16%, transparent);
  --bt-ico: var(--accent-2);
}
.bt-tile.is-rhythm {
  --bt-glow: rgba(251, 191, 36, 0.13);
  --bt-ico: #fbbf24;
}
.bt-tile.is-library {
  --bt-glow: rgba(139, 92, 246, 0.16);
  --bt-ico: #a78bfa;
}
.bt-head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.bt-ico {
  width: 30px;
  height: 30px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 9px;
  color: var(--bt-ico);
  background: color-mix(in srgb, var(--bt-ico) 16%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--bt-ico) 30%, transparent);
}
.bt-titles {
  min-width: 0;
}
.bt-name {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
}
.bt-en {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.14em;
  color: var(--text-faint);
}
.bt-tools {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}
</style>
