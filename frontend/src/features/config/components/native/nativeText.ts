// features/config/components/native/nativeText.ts —— 原生卡片里「原因码」的说法
// 视图里的 reason 字段（搜索来源、HDHive 授权、Telegram 会话）是错误码，不是给人看的话：
// 先查这里，再查错误表（api/media/errors.ts），都没有就原样显示。文案对照后端
// domain/media_workflows/error_messages.py，按界面的语境改短。
import { codeTitle } from '@/api/media/errors'

const REASONS: Record<string, string> = {
  SEARCH_AUTH_REQUIRED: '搜索来源要先登录或授权',
  SEARCH_PROTOCOL_UNVERIFIED: '这个站的官方接口还没核实（当前版本没登记可用的接口地址）',
  SEARCH_SDK_REQUIRED: '要先绑定官方 SDK',
  SEARCH_NOT_CONFIGURED: '还没配置',
  CREDENTIAL_UNAVAILABLE: '缺少可用的凭据',
  RE0_APPLICATION_CHANGED: 'HDHive 应用配置变了，要重新授权',
  RE0_EXCHANGE_OUTCOME_UNKNOWN: '上次授权没确认结果，要重新授权',
  RE0_REFRESH_OUTCOME_UNKNOWN: '授权刷新没确认结果，要重新授权',
  MEDIA_RUNTIME_UNAVAILABLE: '原生媒体后端还没就绪',
}

export function reasonText(code: string | null | undefined): string | null {
  if (!code) return null
  return REASONS[code] ?? codeTitle(code) ?? code
}

/** 拼出来的句子里，汉字和英文、数字挨着时补一个空格（「用的 115 账号」）；标点两边不动 */
export function spaceCjk(text: string): string {
  return text
    .replace(/(\p{Script=Han})([A-Za-z0-9])/gu, '$1 $2')
    .replace(/([A-Za-z0-9])(\p{Script=Han})/gu, '$1 $2')
}
