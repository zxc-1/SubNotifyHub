// features/config/mediahelpTest.ts —— 配置页「测试 MediaHelp」结果的展示规则
// 后端（services/mediahelp/usecases.py）每种没成都回固定 code 和一句说清原因、建议的中文；
// 响应信封把 code 放在 error.details.payload.code。页面按 code 选状态和短标题，那句话原样显示。

import { ApiError } from '@/api/errors'
import type { ServiceState } from './api'

const CODE_PREFIX = 'MEDIAHELP_'

// 没填设置、被限流：补上设置或等一会儿就好，算「注意」；其余都算「失败」。
const WARN_CODES = new Set(['MEDIAHELP_NOT_CONFIGURED', 'MEDIAHELP_RATE_LIMITED'])

// 状态胶囊的短标题；拓扑图上的 MediaHelp 节点会去掉开头的「MediaHelp 」。
const HEADLINES = new Map<string, string>([
  ['MEDIAHELP_LOGIN_FAILED', 'MediaHelp 登录失败'],
  ['MEDIAHELP_TOKEN_REJECTED', 'MediaHelp Token 失效'],
  ['MEDIAHELP_UNREACHABLE', 'MediaHelp 连不上'],
  ['MEDIAHELP_RATE_LIMITED', 'MediaHelp 在限流'],
  ['MEDIAHELP_NOT_CONFIGURED', 'MediaHelp 未配置'],
  ['MEDIAHELP_TOKEN_STORE_FAILED', '本地写 Token 失败'],
  ['MEDIAHELP_UNEXPECTED_RESPONSE', 'MediaHelp 响应不对'],
  ['MEDIAHELP_UNEXPECTED_ERROR', 'MediaHelp 测试出错'],
])

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null
}

function mediahelpCode(value: unknown): string | undefined {
  return typeof value === 'string' && value.startsWith(CODE_PREFIX) ? value : undefined
}

/** 测试请求抛出的错误里 MediaHelp 的 code；网络异常、超时这类没到后端结论的错误没有。 */
export function mediahelpFailureCode(err: unknown): string | undefined {
  if (!(err instanceof ApiError)) return undefined
  const payload = isRecord(err.details) ? err.details.payload : undefined
  return mediahelpCode(err.code) ?? (isRecord(payload) ? mediahelpCode(payload.code) : undefined)
}

/** 测试没成时记下的状态：code 决定「注意」还是「失败」，后端那句话原样当 message。 */
export function mediahelpFailureState(err: unknown): ServiceState {
  const code = mediahelpFailureCode(err)
  const message = (err instanceof Error && err.message) || '未知错误'
  if (!code) return { status: 'err', message }
  return { status: WARN_CODES.has(code) ? 'warn' : 'err', message, facts: { code } }
}

function savedCode(state: ServiceState): string | undefined {
  return mediahelpCode(state.facts?.code)
}

/** 状态胶囊上的短标题。 */
export function mediahelpHeadline(state: ServiceState): string {
  if (state.status === 'ok') return 'MediaHelp 已连接'
  if (state.status === 'loading') return 'MediaHelp 检测中…'
  if (state.status !== 'warn' && state.status !== 'err') return 'MediaHelp 未测试'
  const code = savedCode(state)
  const known = code ? HEADLINES.get(code) : undefined
  if (known) return known
  return state.status === 'warn' ? 'MediaHelp 需要注意' : 'MediaHelp 测试失败'
}

/** 没成时的结果条和提示文字：带 code 时后端那句话已经说清原因和建议，原样显示。 */
export function mediahelpFailureText(state: ServiceState): string {
  const message = state.message || '未知错误'
  return savedCode(state) ? message : `MediaHelp 测试没完成：${message}`
}
