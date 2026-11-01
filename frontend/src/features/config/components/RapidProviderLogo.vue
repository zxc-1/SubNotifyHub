<script setup lang="ts">
// features/config/components/RapidProviderLogo.vue —— 来源品牌图标（纯装饰）
// 已知来源用打包的官方应用图标；图标加载失败或未知来源回退到字形 + 渐变。
// 可读名称由相邻文字提供，这里 aria-hidden。muted 用于未配置来源：灰度，悬停恢复（父级控制）。

import { computed, ref, watch } from 'vue'
import { sourceBrand } from '../rapidSourceMeta'

const props = withDefaults(
  defineProps<{ providerId: string; label: string; size?: number; muted?: boolean }>(),
  { size: 40, muted: false },
)

const brand = computed(() => sourceBrand(props.providerId, props.label))
const failed = ref(false)
watch(
  () => props.providerId,
  () => {
    failed.value = false
  },
)
const showLogo = computed(() => !!brand.value.logo && !failed.value)
const glyphScale = computed(() => {
  const n = Array.from(brand.value.glyph).length
  return n >= 3 ? 0.34 : n === 2 ? 0.4 : 0.46
})
</script>

<template>
  <span
    class="rapid-logo"
    :class="{ 'is-muted': muted, 'has-logo': showLogo }"
    :style="{
      '--logo-size': `${size}px`,
      '--logo-from': brand.from,
      '--logo-to': brand.to,
      '--logo-ink': brand.ink,
      '--logo-glyph': `${Math.round(size * glyphScale)}px`,
    }"
    aria-hidden="true"
  >
    <img
      v-if="showLogo"
      :src="brand.logo ?? undefined"
      alt=""
      draggable="false"
      decoding="async"
      @error="failed = true"
    />
    <template v-else>{{ brand.glyph }}</template>
  </span>
</template>

<style scoped>
.rapid-logo {
  position: relative;
  flex: 0 0 auto;
  width: var(--logo-size);
  height: var(--logo-size);
  display: inline-grid;
  place-items: center;
  border-radius: calc(var(--logo-size) * 0.26);
  background: linear-gradient(135deg, var(--logo-from), var(--logo-to));
  color: var(--logo-ink);
  font-size: var(--logo-glyph);
  font-weight: 800;
  letter-spacing: -0.02em;
  line-height: 1;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.28),
    0 6px 16px -6px color-mix(in srgb, var(--logo-from) 70%, transparent);
  overflow: hidden;
  user-select: none;
  transition:
    filter var(--motion) var(--easing),
    opacity var(--motion) var(--easing);
}
/* 字形回退的顶部高光：让纯色块有一点「图标」质感；官方图标不叠加任何效果。 */
.rapid-logo::after {
  content: '';
  position: absolute;
  inset: 0 0 50% 0;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.22), transparent);
  pointer-events: none;
}
.rapid-logo.has-logo {
  background: none;
  box-shadow:
    0 0 0 1px color-mix(in srgb, var(--text) 10%, transparent),
    0 6px 16px -6px color-mix(in srgb, var(--logo-from) 60%, transparent);
}
.rapid-logo.has-logo::after {
  content: none;
}
.rapid-logo img {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: cover;
}
.rapid-logo.is-muted {
  filter: grayscale(1);
  opacity: 0.5;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.18);
}
.rapid-logo.has-logo.is-muted {
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--text) 10%, transparent);
}
</style>
