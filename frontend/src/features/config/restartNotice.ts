// features/config/restartNotice.ts —— 保存后「建议重启」提示的文案
// 后端按 services/admin_config/field_registry.py 的 restart_required 返回环境变量名，分两种：
//   只在启动时读的（服务 start 时读一次，或运行时缓存了旧值），不重启就不生效；
//   签到调度的，planner 按旧计划睡到下一个时间点才重读（core/services/hdhive_checkin_planner.py），
//   下一轮排期自己会用上，重启只是让它马上生效。
// 这里换成页面上的叫法。没登记的键原样显示、按要重启处理，宁可难看也不藏起来。

const RESTART_KEY_LABELS: Record<string, string> = {
  CLOUD115_HEALTHCHECK_ENABLED: '115 后台健康检查',
  MEDIAHELP_LOGIN_USERNAME: 'MediaHelp 登录账号',
  MEDIAHELP_LOGIN_PASSWORD: 'MediaHelp 登录账号',
  HDHIVE_CHECKIN_ENABLED: 'HDHive 自动签到开关',
  HDHIVE_CHECKIN_SCHEDULE_MODE: 'HDHive 签到调度方式',
  HDHIVE_CHECKIN_RANDOM_WINDOW_START: 'HDHive 签到时间窗口',
  HDHIVE_CHECKIN_RANDOM_WINDOW_END: 'HDHive 签到时间窗口',
  HDHIVE_CHECKIN_CRON: 'HDHive 签到 Cron',
}

const NEXT_ROUND_KEYS = new Set([
  'HDHIVE_CHECKIN_SCHEDULE_MODE',
  'HDHIVE_CHECKIN_RANDOM_WINDOW_START',
  'HDHIVE_CHECKIN_RANDOM_WINDOW_END',
  'HDHIVE_CHECKIN_CRON',
])

export interface RestartNotice {
  text: string
  // false：都会在下一轮排期自己生效，不重启也行
  needsRestart: boolean
}

function addLabel(labels: string[], key: string): void {
  const label = RESTART_KEY_LABELS[key] ?? key
  if (!labels.includes(label)) labels.push(label)
}

export function describeRestartKeys(keys: readonly string[]): RestartNotice | null {
  const onRestart: string[] = []
  const nextRound: string[] = []
  for (const key of keys) addLabel(NEXT_ROUND_KEYS.has(key) ? nextRound : onRestart, key)
  const parts: string[] = []
  if (onRestart.length) parts.push(`重启服务后生效：${onRestart.join('、')}`)
  if (nextRound.length)
    parts.push(`从下一轮排期开始生效（重启服务可立即生效）：${nextRound.join('、')}`)
  if (!parts.length) return null
  return { text: parts.join('；'), needsRestart: onRestart.length > 0 }
}
