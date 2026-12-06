// features/media/cron.ts —— 定时的预设（CronField 的下拉）和列表上的说法
// 只认这几个预设，别的原样写表达式；下次运行时间以后端给的为准，前端不自己解析 cron。

export const CRON_PRESETS: ReadonlyArray<{ value: string; label: string }> = [
  { value: '0 * * * *', label: '每小时' },
  { value: '0 */6 * * *', label: '每 6 小时' },
  { value: '0 */12 * * *', label: '每 12 小时' },
  { value: '0 3 * * *', label: '每天 3:00' },
  { value: '0 20 * * *', label: '每天 20:00' },
]

export function cronText(cron: string): string {
  return CRON_PRESETS.find((p) => p.value === cron)?.label ?? `cron ${cron}`
}
