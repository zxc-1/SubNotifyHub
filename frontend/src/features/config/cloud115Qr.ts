// features/config/cloud115Qr.ts —— 115 扫码状态 → 弹窗步骤与文案
// 后端 services/cloud115/usecases.py qrcode_poll：
//   0 等待扫码；1 已扫码、等手机确认；2 已确认（带 cookie 为成功，不带为失败）；-1 失效；-2 取消。

import { ApiError } from '@/api/errors'
import type { Cloud115QrPoll } from './api'

export type QrStep = 'waiting' | 'scanned' | 'done' | 'failed'

export interface QrView {
  step: QrStep
  terminal: boolean
  text: string
  cookie?: string
}

export const QR_WAITING_TEXT = '请使用 115 App 扫码（二维码有效期较短，请尽快完成）'

export function describeQrPayload(payload: Cloud115QrPoll): QrView {
  const status = Number(payload.status ?? 0)
  const detail = String(payload.detail ?? payload.message ?? '').trim()
  const cookie = String(payload.cookie ?? '').trim()

  if (status === 2 && cookie) {
    return { step: 'done', terminal: true, text: '已获取 Cookie，已填入表单，保存后生效', cookie }
  }
  if (status === 2) {
    return {
      step: 'failed',
      terminal: true,
      text: `扫码完成，但没有拿到 Cookie：${detail || '原因未知'}`,
    }
  }
  if (status === -1 || status === -2) {
    return { step: 'failed', terminal: true, text: detail || '二维码已过期或已取消' }
  }
  if (status === 1) {
    return { step: 'scanned', terminal: false, text: '已扫码，请在手机上确认登录' }
  }
  return { step: 'waiting', terminal: false, text: QR_WAITING_TEXT }
}

// 轮询出错时是否该停下：后端明确回绝（会话不存在或已过期等）就停；
// 网络、超时和 5xx 属于暂时故障，继续重试。
export function isTerminalQrPollError(err: unknown): boolean {
  return err instanceof ApiError && err.status < 500
}
