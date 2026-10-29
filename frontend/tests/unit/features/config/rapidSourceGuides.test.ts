import { describe, expect, it } from 'vitest'
import { guideSegments, isConsoleCommand, manualGuide } from '@/features/config/rapidSourceGuides'

const SOURCES: Record<string, string> = {
  quark: 'quark.cn',
  uc: 'uc.cn',
  baidu: 'baidu.com',
  pan123: '123pan.com',
  cloud189: '189.cn',
  thunder: 'xunlei.com',
  pikpak: 'mypikpak.com',
  aliyun: 'alipan.com',
  guangya: 'guangyapan.com',
}

describe('manualGuide', () => {
  it.each(Object.entries(SOURCES))('%s 有指向官方网页版的获取步骤', (providerId, domain) => {
    const guide = manualGuide(providerId)
    expect(guide).not.toBeNull()
    const site = new URL(guide!.site)
    expect(site.protocol).toBe('https:')
    expect(site.hostname === domain || site.hostname.endsWith(`.${domain}`)).toBe(true)
    expect(guide!.steps.length).toBeGreaterThanOrEqual(3)
    for (const step of guide!.steps) expect(step.trim()).not.toBe('')
  })

  it('未知来源没有说明，交给通用提示', () => {
    expect(manualGuide('unknown')).toBeNull()
  })

  it('Cookie 来源写明必须包含的登录字段，便于自查拿到的不是游客 Cookie', () => {
    expect(manualGuide('quark')!.check).toContain('__pus')
    expect(manualGuide('uc')!.check).toContain('__pus')
    expect(manualGuide('baidu')!.check).toMatch(/BDUSS[\s\S]*STOKEN/)
    expect(manualGuide('cloud189')!.check).toContain('COOKIE_LOGIN_USER')
  })

  it('迅雷 / PikPak 说明为什么只能手动填写，验证材料要和令牌来自同一次网页登录', () => {
    for (const id of ['thunder', 'pikpak']) {
      const guide = manualGuide(id)!
      expect(guide.note).toMatch(/扫码/)
      expect(guide.steps.join('\n')).toContain('captcha/init')
      expect(guide.steps.join('\n')).toContain('`captcha_sign`')
    }
  })

  it('控制台步骤给出可直接复制的完整命令', () => {
    const command = (id: string) =>
      guideSegments(manualGuide(id)!.steps.join('\n')).find(
        (s) => s.code && s.text.startsWith('copy('),
      )
    expect(command('aliyun')?.text).toContain('refresh_token')
    expect(command('pikpak')?.text).toContain("startsWith('credentials_')")
    expect(command('thunder')?.text).toContain("startsWith('credentials_')")
  })
})

describe('isConsoleCommand', () => {
  it('只有 copy(...) 控制台命令才给复制按钮', () => {
    expect(isConsoleCommand("copy(JSON.parse(localStorage.getItem('token')).refresh_token)")).toBe(
      true,
    )
    expect(isConsoleCommand('F12')).toBe(false)
    expect(isConsoleCommand('allow pasting')).toBe(false)
  })
})

describe('guideSegments', () => {
  it('把反引号内容切成代码片段，其余保持文本', () => {
    expect(guideSegments('复制 `Cookie` 的值，确认含 `__pus`。')).toEqual([
      { text: '复制 ', code: false },
      { text: 'Cookie', code: true },
      { text: ' 的值，确认含 ', code: false },
      { text: '__pus', code: true },
      { text: '。', code: false },
    ])
  })

  it('没有配对的反引号按原文输出', () => {
    expect(guideSegments('孤立 ` 反引号')).toEqual([{ text: '孤立 ` 反引号', code: false }])
    expect(guideSegments('')).toEqual([])
  })
})
