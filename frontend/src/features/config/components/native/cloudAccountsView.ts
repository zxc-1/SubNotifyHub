// features/config/components/native/cloudAccountsView.ts —— 网盘账号卡片的显示规则（设计 6.6「115 网盘」）
// 后端：application/usecases/media_workflows/cloud_accounts.py。账号只存名字、启用、默认目录和身份，
// 凭据只认这个网盘唯一的来源：115 是集成设置里的 CLOUD115_COOKIE，夸克、UC、天翼是秒传凭据库。
import { providerLabel } from '@/api/media/directories'
import type { CloudAccountUsageItem, CloudAccountView, CloudProvider } from '@/types/media'

export type Tone = 'ok' | 'warn' | 'err' | 'idle'

/** 绑定的四种状态（services/media_workflows/sql 里 mw_bindings 的 CHECK） */
const STATES: Record<string, { label: string; tone: Tone }> = {
  verified: { label: '已核对', tone: 'ok' },
  unavailable: { label: '凭据不可用', tone: 'err' },
  identity_changed: { label: '登录的不是这个账号', tone: 'warn' },
  retired: { label: '已停用', tone: 'idle' },
}

export function accountState(account: CloudAccountView): { label: string; tone: Tone } {
  if (!account.enabled) return STATES.retired
  return STATES[account.state] ?? { label: account.state, tone: 'idle' }
}

/** 用途的种类（cloud_accounts.py 的 usage） */
const USAGE: Record<string, string> = {
  subscription: '订阅',
  strm_profile: 'STRM 生成配置',
  automation: '自动任务',
  share_playback: '分享播放',
}
const USAGE_SHOWN = 3

export function usageText(items: readonly CloudAccountUsageItem[]): string {
  if (items.length === 0) return ''
  const shown = items
    .slice(0, USAGE_SHOWN)
    .map((item) => `${USAGE[item.kind] ?? item.kind}「${item.name || item.id}」`)
    .join('、')
  return items.length > USAGE_SHOWN ? `${shown}等 ${items.length} 项` : shown
}

/** 添加、核对时用哪份凭据 */
export function credentialHint(provider: CloudProvider): string {
  return provider === 'pan115' ? '上面的 115 Cookie' : `秒传里配的${providerLabel(provider)}凭据`
}
