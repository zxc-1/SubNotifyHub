// features/config/saveErrors.ts —— 把保存失败里的后端字段名换成页面上的叫法
// 后端拒绝某个字段时回 invalid config value: <group>.<field>（services/admin_config/usecases.py
// save_unified_config）；这里认出字段，交给 store 写成「「HDHive」里的「Cron 表达式」值无效」。

import type { ServiceId } from './api'
import { fieldIdFor } from './fieldRegistry'

// 和左侧服务列表（ServiceRail.vue SERVICES）上的名字一致，测试会对照
export const SERVICE_NAMES: Record<ServiceId, string> = {
  emby: 'Emby',
  tmdb: 'TMDB',
  webhook: 'Webhook',
  notifier: '通知器',
  telegram: 'Telegram Bot',
  cloud115: '115 网盘',
  rapid: 'Rapid 转存',
  cd2: 'CloudDrive2',
  forward: 'Forward / Rex 订阅桥',
  hdhive: 'HDHive',
}

// 只认整条报错就是一个字段名的写法；字段名后面还带原因的（如 HDHive 多账号）保留后端原文。
const INVALID_VALUE = /^invalid config value: ([a-z0-9_]+)\.([a-z0-9_]+)$/

/** 后端拒绝的是哪个字段（前端字段 id）；不是这类报错或前端不认识这个字段时返回 null */
export function invalidFieldOf(detail: string): string | null {
  const m = INVALID_VALUE.exec(detail.trim())
  return m ? fieldIdFor(m[1], m[2]) : null
}

export function fieldText(service: ServiceId | null, label: string): string {
  return service ? `「${SERVICE_NAMES[service]}」里的「${label}」` : `「${label}」`
}
