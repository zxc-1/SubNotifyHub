<script setup lang="ts">
// components/BrandLogo.vue —— 服务和客户端的品牌图标（纯装饰，aria-hidden）
// 有官方图标的一律用官方的，首页服务卡和配置页共用这一份，别再各画各的：
// - 有官方应用图标（App Store 图标，打包为本地资源，不外链）：直接显示。Forward、Rex 取自各自官网链到的 App Store 页面。
// - 官方标志是横版透明底的（MediaHelp，取自它自带 Web 界面的 /icon.png）：整张放在底板上，不按方块裁切。
// - 只有官方标志、没有应用图标（Android / Apple / HarmonyOS，取自 Simple Icons，CC0）：标志放在品牌色方块上。
// - 图标加载失败时退回字形 + 渐变方块，和 Rapid 来源图标的回退一致。
// variant="mark" 只画标志本身（Telegram Bot 头像用），没有标志时退回方块。

import { computed, ref, watch } from 'vue'
import logoEmby from '@/assets/brands/emby.png'
import logoTelegram from '@/assets/brands/telegram.png'
import logoCloud115 from '@/assets/brands/cloud115.png'
import logoClouddrive2 from '@/assets/brands/clouddrive2.png'
import logoAlipay from '@/assets/brands/alipay.png'
import logoWechat from '@/assets/brands/wechat.png'
import logoMediahelp from '@/assets/brands/mediahelp.png'
import logoForward from '@/assets/brands/forward.png'
import logoRex from '@/assets/brands/rex.png'

export type BrandName =
  | 'emby'
  | 'telegram'
  | 'cloud115'
  | 'clouddrive2'
  | 'alipay'
  | 'wechat'
  | 'android'
  | 'apple'
  | 'harmonyos'
  | 'mediahelp'
  | 'forward'
  | 'rex'

interface Brand {
  icon?: string
  // 图标不是铺满方块的应用图标时，整张放在这个底色上
  plate?: string
  // 官方标志的 SVG path（24×24），和它在方块上的配色
  mark?: { d: string; color: string; ink: string; bg: string }
  glyph: string
  from: string
  to: string
}

const BRANDS: Record<BrandName, Brand> = {
  emby: { icon: logoEmby, glyph: 'E', from: '#52b54b', to: '#3a8f35' },
  telegram: {
    icon: logoTelegram,
    mark: {
      d: 'M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.056 0zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z',
      color: '#26a5e4',
      ink: '#fff',
      bg: '#26a5e4',
    },
    glyph: 'T',
    from: '#37aee2',
    to: '#1e96c8',
  },
  cloud115: { icon: logoCloud115, glyph: '115', from: '#2a7de1', to: '#1d5fb8' },
  clouddrive2: { icon: logoClouddrive2, glyph: 'CD', from: '#3ea6e8', to: '#2179c2' },
  alipay: { icon: logoAlipay, glyph: '支', from: '#1677ff', to: '#0e5ad8' },
  wechat: { icon: logoWechat, glyph: '微', from: '#07c160', to: '#05a34f' },
  android: {
    mark: {
      d: 'M18.4395 5.5586c-.675 1.1664-1.352 2.3318-2.0274 3.498-.0366-.0155-.0742-.0286-.1113-.043-1.8249-.6957-3.484-.8-4.42-.787-1.8551.0185-3.3544.4643-4.2597.8203-.084-.1494-1.7526-3.021-2.0215-3.4864a1.1451 1.1451 0 0 0-.1406-.1914c-.3312-.364-.9054-.4859-1.379-.203-.475.282-.7136.9361-.3886 1.5019 1.9466 3.3696-.0966-.2158 1.9473 3.3593.0172.031-.4946.2642-1.3926 1.0177C2.8987 12.176.452 14.772 0 18.9902h24c-.119-1.1108-.3686-2.099-.7461-3.0683-.7438-1.9118-1.8435-3.2928-2.7402-4.1836a12.1048 12.1048 0 0 0-2.1309-1.6875c.6594-1.122 1.312-2.2559 1.9649-3.3848.2077-.3615.1886-.7956-.0079-1.1191a1.1001 1.1001 0 0 0-.8515-.5332c-.5225-.0536-.9392.3128-1.0488.5449zm-.0391 8.461c.3944.5926.324 1.3306-.1563 1.6503-.4799.3197-1.188.0985-1.582-.4941-.3944-.5927-.324-1.3307.1563-1.6504.4727-.315 1.1812-.1086 1.582.4941zM7.207 13.5273c.4803.3197.5506 1.0577.1563 1.6504-.394.5926-1.1038.8138-1.584.4941-.48-.3197-.5503-1.0577-.1563-1.6504.4008-.6021 1.1087-.8106 1.584-.4941z',
      color: '#3ddc84',
      ink: '#3ddc84',
      bg: '#0f1d17',
    },
    glyph: 'A',
    from: '#3ddc84',
    to: '#25a862',
  },
  apple: {
    mark: {
      d: 'M12.152 6.896c-.948 0-2.415-1.078-3.96-1.04-2.04.027-3.91 1.183-4.961 3.014-2.117 3.675-.546 9.103 1.519 12.09 1.013 1.454 2.208 3.09 3.792 3.039 1.52-.065 2.09-.987 3.935-.987 1.831 0 2.35.987 3.96.948 1.637-.026 2.676-1.48 3.676-2.948 1.156-1.688 1.636-3.325 1.662-3.415-.039-.013-3.182-1.221-3.22-4.857-.026-3.04 2.48-4.494 2.597-4.559-1.429-2.09-3.623-2.324-4.39-2.376-2-.156-3.675 1.09-4.61 1.09zM15.53 3.83c.843-1.012 1.4-2.427 1.245-3.83-1.207.052-2.662.805-3.532 1.818-.78.896-1.454 2.338-1.273 3.714 1.338.104 2.715-.688 3.559-1.701',
      color: '#a2aaad',
      ink: '#fff',
      bg: '#111113',
    },
    glyph: '',
    from: '#3a3a3c',
    to: '#1c1c1e',
  },
  harmonyos: {
    mark: {
      d: 'M1.861 0H3.59v3.548h3.861V0H9.19v8.883H7.458V5.136H3.59v3.746H1.858Zm8.248 8.883ZM13.854 0h1.706l2.809 4.7h.1L21.278 0h1.719v8.883h-1.719v-4.38l.1-1.489h-.1l-2.334 3.983h-1.039l-2.347-3.983h-.1l.1 1.489v4.38h-1.706Zm4.702 21.648a4.082 4.082 0 0 1-1.154-.161 3.417 3.417 0 0 1-1.01-.484 3.5 3.5 0 0 1-.8-.782 3.817 3.817 0 0 1-.538-1.092l1.666-.62a2.411 2.411 0 0 0 .643 1.116 1.683 1.683 0 0 0 1.207.434 2.173 2.173 0 0 0 .524-.062 1.749 1.749 0 0 0 .459-.2 1.02 1.02 0 0 0 .328-.335.88.88 0 0 0 .118-.459 1.052 1.052 0 0 0-.092-.447 1.031 1.031 0 0 0-.315-.373 2.538 2.538 0 0 0-.564-.335 8.135 8.135 0 0 0-.852-.335l-.577-.2a4.753 4.753 0 0 1-.774-.335 3.44 3.44 0 0 1-.7-.509 2.662 2.662 0 0 1-.525-.695 2.093 2.093 0 0 1-.2-.918 2.248 2.248 0 0 1 .21-.968 2.433 2.433 0 0 1 .616-.794 2.87 2.87 0 0 1 .957-.533 3.726 3.726 0 0 1 1.246-.2 3.57 3.57 0 0 1 1.22.186 2.783 2.783 0 0 1 .879.459 2.468 2.468 0 0 1 .59.608 2.9 2.9 0 0 1 .328.633l-1.56.62a1.55 1.55 0 0 0-.485-.67 1.387 1.387 0 0 0-.944-.3 1.655 1.655 0 0 0-.957.261.754.754 0 0 0-.38.658.843.843 0 0 0 .367.682 4.232 4.232 0 0 0 1.167.534l.59.186a6.271 6.271 0 0 1 1.023.434 2.948 2.948 0 0 1 .8.57 2.191 2.191 0 0 1 .511.769 2.44 2.44 0 0 1 .183.98 2.317 2.317 0 0 1-.3 1.2 2.559 2.559 0 0 1-.747.819 3.361 3.361 0 0 1-1.036.484 4.184 4.184 0 0 1-1.128.161Zm-13.028 0a4.441 4.441 0 0 1-3.23-1.34 4.757 4.757 0 0 1-.956-1.476 4.912 4.912 0 0 1-.339-1.824 4.813 4.813 0 0 1 .339-1.811 4.569 4.569 0 0 1 .956-1.477 4.38 4.38 0 0 1 1.427-.992 4.5 4.5 0 0 1 1.8-.36 4.417 4.417 0 0 1 1.79.36 4.343 4.343 0 0 1 1.44.992 4.418 4.418 0 0 1 .944 1.477 4.67 4.67 0 0 1 .351 1.811 4.765 4.765 0 0 1-.351 1.824 4.589 4.589 0 0 1-.944 1.476 4.495 4.495 0 0 1-3.23 1.34Zm0-1.588a2.822 2.822 0 0 0 1.125-.223 2.761 2.761 0 0 0 .92-.621 2.723 2.723 0 0 0 .617-.955 3.321 3.321 0 0 0 .23-1.253 3.227 3.227 0 0 0-.23-1.24 2.7 2.7 0 0 0-.617-.968 2.759 2.759 0 0 0-.92-.62 2.821 2.821 0 0 0-1.125-.223 2.856 2.856 0 0 0-2.057.844 2.946 2.946 0 0 0-.617.968 3.388 3.388 0 0 0-.218 1.24 3.488 3.488 0 0 0 .218 1.253 2.972 2.972 0 0 0 .617.955 2.856 2.856 0 0 0 2.057.843Zm4.972 1.389Zm-8.269 1.039h6.5V24h-6.5Z',
      color: '#cf0a2c',
      ink: '#fff',
      bg: '#cf0a2c',
    },
    glyph: 'H',
    from: '#e63b3b',
    to: '#b51f2e',
  },
  // 底色取 MediaHelp 自己界面的深色背景（它默认深色主题）
  mediahelp: {
    icon: logoMediahelp,
    plate: '#0d0d10',
    glyph: 'M',
    from: '#3969c8',
    to: '#d856c9',
  },
  forward: { icon: logoForward, glyph: 'F', from: '#3a3a3c', to: '#111113' },
  rex: { icon: logoRex, glyph: 'R', from: '#3a3a3c', to: '#1c1c1e' },
}

const props = withDefaults(
  defineProps<{ name: BrandName; size?: number; variant?: 'tile' | 'mark'; muted?: boolean }>(),
  { size: 40, variant: 'tile', muted: false },
)

const brand = computed(() => BRANDS[props.name])
const failed = ref(false)
watch(
  () => props.name,
  () => {
    failed.value = false
  },
)
const showIcon = computed(() => props.variant === 'tile' && !!brand.value.icon && !failed.value)
const isPlate = computed(() => showIcon.value && !!brand.value.plate)
const showMark = computed(() => !showIcon.value && !!brand.value.mark)
const bareMark = computed(() => props.variant === 'mark' && !!brand.value.mark)
const glyphSize = computed(() => {
  const n = Array.from(brand.value.glyph).length
  return Math.round(props.size * (n >= 3 ? 0.34 : n === 2 ? 0.4 : 0.46))
})
</script>

<template>
  <svg
    v-if="bareMark && brand.mark"
    class="brand-mark"
    :class="{ 'is-muted': muted }"
    :style="{ width: `${size}px`, height: `${size}px` }"
    viewBox="0 0 24 24"
    :fill="brand.mark.color"
    aria-hidden="true"
  >
    <path :d="brand.mark.d" />
  </svg>
  <span
    v-else
    class="brand-logo"
    :class="{ 'is-muted': muted, 'has-icon': showIcon, 'is-plate': isPlate, 'has-mark': showMark }"
    :style="{
      '--logo-size': `${size}px`,
      '--logo-from': brand.from,
      '--logo-to': brand.to,
      '--logo-bg': brand.mark?.bg ?? brand.plate,
      '--logo-glyph': `${glyphSize}px`,
    }"
    :data-brand="name"
    aria-hidden="true"
  >
    <img
      v-if="showIcon"
      :src="brand.icon"
      alt=""
      draggable="false"
      decoding="async"
      @error="failed = true"
    />
    <svg v-else-if="showMark && brand.mark" viewBox="0 0 24 24" :fill="brand.mark.ink">
      <path :d="brand.mark.d" />
    </svg>
    <template v-else>{{ brand.glyph }}</template>
  </span>
</template>

<style scoped>
/* 方块的圆角、描边和落影跟 Rapid 来源图标一致；官方图标本身不叠加任何效果 */
.brand-logo {
  position: relative;
  flex: 0 0 auto;
  width: var(--logo-size);
  height: var(--logo-size);
  display: inline-grid;
  place-items: center;
  border-radius: calc(var(--logo-size) * 0.26);
  background: linear-gradient(135deg, var(--logo-from), var(--logo-to));
  color: #fff;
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
    filter var(--motion-base, 0.2s) var(--easing, ease),
    opacity var(--motion-base, 0.2s) var(--easing, ease);
}
.brand-logo.has-icon,
.brand-logo.has-mark {
  box-shadow:
    0 0 0 1px color-mix(in srgb, var(--text, #fff) 10%, transparent),
    0 6px 16px -6px color-mix(in srgb, var(--logo-from) 60%, transparent);
}
.brand-logo.has-icon {
  background: none;
}
.brand-logo.has-mark {
  background: var(--logo-bg);
}
.brand-logo img {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: cover;
}
.brand-logo.is-plate {
  background: var(--logo-bg);
}
.brand-logo.is-plate img {
  width: 80%;
  height: 80%;
  object-fit: contain;
}
.brand-logo svg {
  width: 56%;
  height: 56%;
}
/* HarmonyOS 的官方标志是 H M / O S 四个字母，放大一点才认得出 */
.brand-logo[data-brand='harmonyos'] svg {
  width: 62%;
  height: 62%;
}
.brand-logo.is-muted,
.brand-mark.is-muted {
  filter: grayscale(1);
  opacity: 0.45;
}
.brand-logo.is-muted {
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--text, #fff) 10%, transparent);
}
.brand-mark {
  flex: 0 0 auto;
  display: block;
  transition:
    filter var(--motion-base, 0.2s) var(--easing, ease),
    opacity var(--motion-base, 0.2s) var(--easing, ease);
}
</style>
