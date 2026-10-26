<script setup lang="ts">
// features/config/components/RapidSourceQrLogin.vue —— 来源 App 扫码登录面板
// 挂载即取码，状态由 useSourceLogin 轮询驱动；凭据由服务端直接写入，
// 授权成功后只向上 emit authorized（由抽屉提示并刷新来源状态）。卸载即取消会话。

import { computed, onBeforeUnmount, onMounted } from 'vue'
import Icon from '@/components/Icon.vue'
import { useSourceLogin } from '../useSourceLogin'

const props = defineProps<{ providerId: string; name: string; label: string }>()
const emit = defineEmits<{ authorized: [] }>()

const login = useSourceLogin({ onAuthorized: () => emit('authorized') })
const { status, message, qrImage, secondsLeft } = login

onMounted(() => void login.start(props.providerId, 'qr'))
onBeforeUnmount(() => login.stop())

// 「阿里云盘 App 扫码」→「阿里云盘 App」，用于步骤里的「打开 …」。
const app = computed(() => props.label.replace(/\s*扫码$/, '').trim() || props.name)
const countdown = computed(() => {
  const s = secondsLeft.value
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
})
const showOverlay = computed(() =>
  ['scanned', 'expired', 'failed', 'cancelled'].includes(status.value),
)
const live = computed(() => status.value === 'pending' || status.value === 'scanned')
const statusText = computed(() => {
  switch (status.value) {
    case 'starting':
      return '正在获取二维码…'
    case 'pending':
      return message.value || '等待扫码…'
    case 'scanned':
      return message.value || '已扫码，请在手机上确认登录'
    case 'expired':
      return message.value || '二维码已过期，请重新获取'
    case 'cancelled':
      return '已取消，可重新获取二维码'
    case 'authorized':
      return '登录成功，凭据已保存'
    default:
      return ''
  }
})

function refresh(): void {
  void login.start(props.providerId, 'qr')
}
</script>

<template>
  <section class="rapid-qr" :data-status="status">
    <div class="rapid-qr-stage">
      <div class="rapid-qr-card">
        <span
          v-if="!qrImage"
          class="rapid-qr-skeleton"
          :class="{ 'is-static': status !== 'starting' }"
          aria-hidden="true"
        />
        <img v-else class="rapid-qr-image" :src="qrImage" :alt="`${name} 登录二维码`" />
        <div v-if="showOverlay" class="rapid-qr-overlay">
          <template v-if="status === 'scanned'">
            <span class="rapid-qr-ok" aria-hidden="true">
              <Icon name="check" :size="22" :stroke-width="3" />
            </span>
            <strong>已扫码</strong>
            <span>请在手机上确认登录</span>
          </template>
          <button
            v-else
            type="button"
            class="rapid-qr-refresh"
            data-action="qr-refresh"
            @click="refresh"
          >
            <Icon name="refresh" :size="20" />
            重新获取二维码
          </button>
        </div>
      </div>
      <span v-if="live" class="rapid-qr-countdown">{{ countdown }} 后过期</span>
    </div>

    <ol class="rapid-qr-steps" role="list">
      <li>
        打开 <strong>{{ app }}</strong>
      </li>
      <li>使用「扫一扫」扫描上方二维码</li>
      <li>在手机上确认登录，凭据会自动加密保存</li>
    </ol>

    <p v-if="status === 'failed'" class="rapid-qr-msg is-error" role="alert">{{ message }}</p>
    <!-- 已扫码时覆盖层已写明，状态行只留给读屏播报，避免同一句话出现两次。 -->
    <p
      v-else
      class="rapid-qr-msg"
      :class="{ 'sr-only': status === 'scanned' }"
      role="status"
      aria-live="polite"
    >
      {{ statusText }}
    </p>
  </section>
</template>

<style scoped>
.rapid-qr {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 18px;
  padding: 6px 0 2px;
}
.rapid-qr-stage {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}
/* 二维码必须白底才扫得出，卡片在深浅主题下都固定白色。 */
.rapid-qr-card {
  position: relative;
  width: 212px;
  height: 212px;
  padding: 12px;
  border-radius: 18px;
  background: #fff;
  overflow: hidden;
  box-shadow:
    0 0 0 1px color-mix(in srgb, var(--text) 8%, transparent),
    0 14px 34px -14px rgba(0, 0, 0, 0.5);
}
.rapid-qr-image {
  display: block;
  width: 100%;
  height: 100%;
  image-rendering: pixelated;
}
.rapid-qr-skeleton {
  position: absolute;
  inset: 12px;
  border-radius: 8px;
  background: linear-gradient(100deg, #eceef3 20%, #f7f8fa 50%, #eceef3 80%) 0 0 / 200% 100%;
  animation: rapid-qr-shimmer 1.2s linear infinite;
}
.rapid-qr-skeleton.is-static {
  animation: none;
}
@keyframes rapid-qr-shimmer {
  to {
    background-position: -200% 0;
  }
}
.rapid-qr-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
  font-size: 13px;
  color: #1f2937;
  background: rgba(255, 255, 255, 0.93);
}
.rapid-qr-overlay strong {
  font-size: 15px;
  color: #111827;
}
.rapid-qr-ok {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  margin-bottom: 2px;
  border-radius: 50%;
  color: #fff;
  background: #10b981;
  box-shadow: 0 6px 16px -4px rgba(16, 185, 129, 0.6);
}
.rapid-qr-refresh {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 14px 18px;
  border-radius: 12px;
  font-size: 13px;
  font-weight: 600;
  color: #111827;
  transition: background-color var(--motion-fast) var(--easing);
}
.rapid-qr-refresh:hover {
  background: rgba(17, 24, 39, 0.06);
}
.rapid-qr-refresh:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-qr-countdown {
  font-size: var(--fs-sm);
  font-variant-numeric: tabular-nums;
  color: var(--text-faint);
}
.rapid-qr-steps {
  list-style: none;
  counter-reset: step;
  display: grid;
  gap: 9px;
  width: 100%;
  max-width: 340px;
}
.rapid-qr-steps li {
  counter-increment: step;
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.rapid-qr-steps li::before {
  content: counter(step);
  flex: 0 0 22px;
  height: 22px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  font-size: 11px;
  font-weight: 700;
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.rapid-qr-steps strong {
  font-weight: 600;
  color: var(--text-strong);
}
.rapid-qr-msg {
  min-height: 20px;
  font-size: var(--fs-sm);
  text-align: center;
  color: var(--muted);
}
.rapid-qr-msg.is-error {
  color: var(--state-error);
}
</style>
