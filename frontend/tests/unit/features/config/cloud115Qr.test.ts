// 115 扫码状态 → 弹窗步骤与文案（后端 qrcode_poll：0 等待、1 已扫码待确认、2 完成、-1/-2 失效）。
import { describe, expect, it } from 'vitest'
import { ApiError, NetworkError, TimeoutError } from '@/api/errors'
import { describeQrPayload, isTerminalQrPollError } from '@/features/config/cloud115Qr'

describe('describeQrPayload', () => {
  it('status 0 is waiting for a scan', () => {
    expect(describeQrPayload({ status: 0 })).toMatchObject({ step: 'waiting', terminal: false })
  })

  it('status 1 asks the user to confirm on the phone', () => {
    const view = describeQrPayload({ status: 1 })
    expect(view).toMatchObject({ step: 'scanned', terminal: false })
    expect(view.text).toContain('请在手机上确认')
  })

  it('status 2 with a cookie is done and carries the cookie', () => {
    expect(describeQrPayload({ status: 2, cookie: 'UID=1' })).toMatchObject({
      step: 'done',
      terminal: true,
      cookie: 'UID=1',
    })
  })

  it('status 2 without a cookie fails with the real reason', () => {
    const view = describeQrPayload({ status: 2, detail: 'cookie 获取失败：timeout' })
    expect(view).toMatchObject({ step: 'failed', terminal: true })
    expect(view.text).toContain('cookie 获取失败：timeout')
  })

  it('status -1 / -2 fail and keep the backend detail', () => {
    expect(describeQrPayload({ status: -1, detail: '二维码已失效，请重新生成' })).toMatchObject({
      step: 'failed',
      terminal: true,
      text: expect.stringContaining('二维码已失效'),
    })
    expect(describeQrPayload({ status: -2 })).toMatchObject({ step: 'failed', terminal: true })
  })
})

describe('isTerminalQrPollError', () => {
  it('stops polling on a definite business failure', () => {
    expect(isTerminalQrPollError(new ApiError('二维码会话不存在或已过期', 400, 'HTTP_ERROR'))).toBe(
      true,
    )
  })

  it('keeps retrying on transient failures', () => {
    expect(isTerminalQrPollError(new NetworkError())).toBe(false)
    expect(isTerminalQrPollError(new TimeoutError())).toBe(false)
    expect(isTerminalQrPollError(new ApiError('Bad Gateway', 502))).toBe(false)
  })
})
