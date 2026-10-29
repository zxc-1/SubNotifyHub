import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { useSourceLogin } from '@/features/config/useSourceLogin'

const startLogin = vi.hoisted(() => vi.fn())
const pollLogin = vi.hoisted(() => vi.fn())
const cancelLogin = vi.hoisted(() => vi.fn())
vi.mock('@/features/rapid/api', () => ({
  useRapidApi: () => ({ login: { start: startLogin, poll: pollLogin, cancel: cancelLogin } }),
}))

const view = (status: string, extra: Record<string, unknown> = {}) => ({
  session_id: 'sid-1',
  provider_id: 'aliyun',
  method: 'qr',
  status,
  message: null,
  expires_at: '2026-01-01T00:02:00+00:00',
  configured: status === 'authorized',
  ...extra,
})

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-01-01T00:00:00Z'))
  for (const fn of [startLogin, pollLogin, cancelLogin]) fn.mockReset()
  startLogin.mockResolvedValue(view('pending', { qr_image: 'data:image/svg+xml;base64,AAA' }))
  cancelLogin.mockResolvedValue({ cancelled: true })
})
afterEach(() => {
  vi.useRealTimers()
})

describe('useSourceLogin', () => {
  it('start 取二维码，按间隔轮询并透出已扫码状态与倒计时', async () => {
    pollLogin.mockResolvedValue(view('scanned', { message: '已扫码，请在手机上确认' }))
    const login = useSourceLogin({ onAuthorized: vi.fn() })
    await login.start('aliyun', 'qr')
    expect(startLogin).toHaveBeenCalledWith('aliyun', 'qr')
    expect(login.qrImage.value).toBe('data:image/svg+xml;base64,AAA')
    expect(login.status.value).toBe('pending')
    expect(login.secondsLeft.value).toBe(120)

    await vi.advanceTimersByTimeAsync(2000)
    expect(pollLogin).toHaveBeenCalledWith('sid-1', expect.anything())
    expect(login.status.value).toBe('scanned')
    expect(login.message.value).toBe('已扫码，请在手机上确认')
    expect(login.secondsLeft.value).toBe(118)
    login.dispose()
  })

  it('授权成功回调一次并停止轮询，二维码从内存清掉', async () => {
    const onAuthorized = vi.fn()
    pollLogin.mockResolvedValue(view('authorized'))
    const login = useSourceLogin({ onAuthorized })
    await login.start('aliyun', 'qr')
    await vi.advanceTimersByTimeAsync(2000)
    expect(onAuthorized).toHaveBeenCalledTimes(1)
    expect(login.status.value).toBe('authorized')
    expect(login.qrImage.value).toBe('')
    await vi.advanceTimersByTimeAsync(10000)
    expect(pollLogin).toHaveBeenCalledTimes(1)
    expect(cancelLogin).not.toHaveBeenCalled()
  })

  it('过期/失败停在终态；重新开始会先取消旧会话', async () => {
    pollLogin.mockResolvedValue(view('expired', { message: '二维码已过期，请重新获取' }))
    const login = useSourceLogin({ onAuthorized: vi.fn() })
    await login.start('aliyun', 'qr')
    await vi.advanceTimersByTimeAsync(2000)
    expect(login.status.value).toBe('expired')
    await vi.advanceTimersByTimeAsync(10000)
    expect(pollLogin).toHaveBeenCalledTimes(1)

    startLogin.mockResolvedValue(view('pending', { session_id: 'sid-2', qr_image: 'data:x' }))
    await login.start('aliyun', 'qr')
    expect(login.status.value).toBe('pending')
    expect(login.qrImage.value).toBe('data:x')
    login.dispose()
    expect(cancelLogin).toHaveBeenLastCalledWith('sid-2')
  })

  it('dispose 取消服务端会话，之后到达的响应被丢弃', async () => {
    let resolvePoll!: (v: unknown) => void
    pollLogin.mockReturnValue(new Promise((r) => (resolvePoll = r)))
    const onAuthorized = vi.fn()
    const login = useSourceLogin({ onAuthorized })
    await login.start('aliyun', 'qr')
    await vi.advanceTimersByTimeAsync(2000)
    login.dispose()
    expect(cancelLogin).toHaveBeenCalledWith('sid-1')
    resolvePoll(view('authorized'))
    await flushPromises()
    expect(onAuthorized).not.toHaveBeenCalled()
    expect(login.status.value).toBe('idle')
  })

  it('取码失败给出通用错误，不回显后端细节；连续轮询失败转失败态', async () => {
    startLogin.mockRejectedValueOnce(new Error('upstream token=abc'))
    const login = useSourceLogin({ onAuthorized: vi.fn() })
    await login.start('aliyun', 'qr')
    expect(login.status.value).toBe('failed')
    expect(login.message.value).toBe('获取二维码失败，请稍后重试')

    pollLogin.mockRejectedValue(new Error('network down'))
    await login.start('aliyun', 'qr')
    await vi.advanceTimersByTimeAsync(2000 * 3 + 100)
    expect(login.status.value).toBe('failed')
    expect(login.message.value).toBe('与服务器的连接中断，请重新获取二维码')
    login.dispose()
  })
})
