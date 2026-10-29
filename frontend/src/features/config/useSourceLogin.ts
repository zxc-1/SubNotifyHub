// features/config/useSourceLogin.ts —— 来源扫码登录会话（取码 → 轮询 → 授权回调）
// 凭据由服务端直接写入，这里只持有会话 id、二维码图与状态；终态停止轮询，
// 授权成功后立即清掉二维码。代际计数丢弃过期请求/定时器，dispose 时取消服务端会话。

import { computed, ref } from 'vue'
import { AbortError, ApiError } from '@/api/errors'
import { useRapidApi } from '@/features/rapid/api'
import type { RapidLoginSessionView, RapidLoginStatus } from '@/features/rapid/types'

export type LoginUiStatus = 'idle' | 'starting' | RapidLoginStatus

const POLL_MS = 2000
const MAX_POLL_FAILURES = 3
const TERMINAL = new Set<LoginUiStatus>(['authorized', 'expired', 'failed', 'cancelled'])

export function useSourceLogin(options: { onAuthorized: () => void }) {
  const api = useRapidApi()
  const status = ref<LoginUiStatus>('idle')
  const message = ref<string | null>(null)
  const qrImage = ref('')
  const expiresAt = ref<number | null>(null)
  const now = ref(Date.now())

  let generation = 0
  let sessionId: string | null = null
  let pollTimer: ReturnType<typeof setTimeout> | null = null
  let tickTimer: ReturnType<typeof setInterval> | null = null
  let controller: AbortController | null = null
  let failures = 0

  const secondsLeft = computed(() =>
    expiresAt.value == null ? 0 : Math.max(0, Math.round((expiresAt.value - now.value) / 1000)),
  )

  function clearTimers(): void {
    if (pollTimer != null) clearTimeout(pollTimer)
    if (tickTimer != null) clearInterval(tickTimer)
    pollTimer = tickTimer = null
    controller?.abort()
    controller = null
  }

  function apply(view: RapidLoginSessionView): void {
    status.value = view.status
    message.value = view.message
    expiresAt.value = Date.parse(view.expires_at)
    if (view.status === 'authorized') qrImage.value = ''
    if (TERMINAL.has(view.status)) clearTimers()
  }

  function fail(text: string): void {
    clearTimers()
    status.value = 'failed'
    message.value = text
  }

  function schedule(gen: number): void {
    pollTimer = setTimeout(() => void pollOnce(gen), POLL_MS)
  }

  async function pollOnce(gen: number): Promise<void> {
    if (gen !== generation || !sessionId) return
    controller = new AbortController()
    try {
      const view = await api.login.poll(sessionId, controller.signal)
      if (gen !== generation) return
      failures = 0
      apply(view)
      if (view.status === 'authorized') options.onAuthorized()
      else if (!TERMINAL.has(view.status)) schedule(gen)
    } catch (error) {
      if (gen !== generation || error instanceof AbortError) return
      if (error instanceof ApiError && error.code === 'LOGIN_SESSION_NOT_FOUND') {
        fail('二维码已失效，请重新获取')
        status.value = 'expired'
        return
      }
      failures += 1
      if (failures >= MAX_POLL_FAILURES) fail('与服务器的连接中断，请重新获取二维码')
      else schedule(gen)
    }
  }

  async function start(providerId: string, method: 'qr'): Promise<void> {
    stop()
    const gen = generation
    status.value = 'starting'
    try {
      const view = await api.login.start(providerId, method)
      if (gen !== generation) {
        void api.login.cancel(view.session_id).catch(() => undefined)
        return
      }
      sessionId = view.session_id
      qrImage.value = view.qr_image ?? ''
      failures = 0
      now.value = Date.now()
      apply(view)
      tickTimer = setInterval(() => (now.value = Date.now()), 1000)
      schedule(gen)
    } catch {
      if (gen === generation) fail('获取二维码失败，请稍后重试')
    }
  }

  // 停止并重置；未结束的服务端会话一并取消（失败只是让它自然过期，不影响界面）。
  function stop(): void {
    generation += 1
    clearTimers()
    if (sessionId && !TERMINAL.has(status.value)) {
      void api.login.cancel(sessionId).catch(() => undefined)
    }
    sessionId = null
    status.value = 'idle'
    message.value = null
    qrImage.value = ''
    expiresAt.value = null
    failures = 0
  }

  // 调用方负责在卸载时 stop()（与 useRapidSources 的 dispose 约定一致）。
  return { status, message, qrImage, secondsLeft, start, stop, dispose: stop }
}
