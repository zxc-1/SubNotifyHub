// 保存后「建议重启」的提示：后端返回 restart_required_keys（环境变量名），这里换成用户看得懂的名字，
// 并分开两种情况：只在启动时读的，不重启就不生效；签到调度的，下一轮排期自己会用上，重启只是让它马上生效。
import { describe, expect, it } from 'vitest'
import { describeRestartKeys } from '@/features/config/restartNotice'

describe('describeRestartKeys', () => {
  it('启动时才读的项：写明重启后生效', () => {
    expect(describeRestartKeys(['HDHIVE_CHECKIN_ENABLED', 'CLOUD115_HEALTHCHECK_ENABLED'])).toEqual(
      {
        text: '重启服务后生效：HDHive 自动签到开关、115 后台健康检查',
        needsRestart: true,
      },
    )
  })

  it('签到调度的项：写明从下一轮排期开始生效，同一项的两端只列一次', () => {
    expect(
      describeRestartKeys([
        'HDHIVE_CHECKIN_RANDOM_WINDOW_START',
        'HDHIVE_CHECKIN_RANDOM_WINDOW_END',
      ]),
    ).toEqual({
      text: '从下一轮排期开始生效（重启服务可立即生效）：HDHive 签到时间窗口',
      needsRestart: false,
    })
  })

  it('两种都有时分开写', () => {
    expect(describeRestartKeys(['HDHIVE_CHECKIN_CRON', 'HDHIVE_CHECKIN_ENABLED'])).toEqual({
      text: '重启服务后生效：HDHive 自动签到开关；从下一轮排期开始生效（重启服务可立即生效）：HDHive 签到 Cron',
      needsRestart: true,
    })
  })

  it('MediaHelp 账号和密码：合成一项「登录账号」，要重启', () => {
    // 401 后自动重新登录用的是启动时读进来的账号密码，保存配置不会同步过去（services/runtime 只同步 token 和地址）
    for (const keys of [
      ['MEDIAHELP_LOGIN_USERNAME', 'MEDIAHELP_LOGIN_PASSWORD'],
      ['MEDIAHELP_LOGIN_PASSWORD'],
    ]) {
      expect(describeRestartKeys(keys)).toEqual({
        text: '重启服务后生效：MediaHelp 登录账号',
        needsRestart: true,
      })
    }
  })

  it('不认识的键原样列出，按要重启处理', () => {
    expect(describeRestartKeys(['SOME_NEW_KEY'])).toEqual({
      text: '重启服务后生效：SOME_NEW_KEY',
      needsRestart: true,
    })
  })

  it('没有需要提示的项时返回 null', () => {
    expect(describeRestartKeys([])).toBeNull()
  })
})
