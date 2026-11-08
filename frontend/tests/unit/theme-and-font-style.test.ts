// 全局样式契约：主题切换过渡 / 字体栈。读源码里的 CSS 断言，不依赖浏览器渲染。
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = join(__dirname, '../../src')

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) return walk(p)
    return /\.(css|vue)$/.test(name) ? [p] : []
  })
}

const files = walk(SRC).map((p) => ({ path: relative(SRC, p), text: readFileSync(p, 'utf8') }))

describe('theme switch transition', () => {
  it('no stylesheet keeps a permanent light-theme transition on every element', () => {
    // :root[data-theme='light'] .legacy-page-x * 特异性 (0,3,0)，盖掉组件 scoped 的 transition
    const offenders = files
      .filter((f) => /:root\[data-theme='light'\]\s+\.legacy-page-[a-z-]+\s+\*\s*[,{]/.test(f.text))
      .map((f) => f.path)
    expect(offenders).toEqual([])
  })

  it('base.css scopes color transitions to the theme-switching window', () => {
    const base = files.find((f) => f.path === 'design/base.css')!.text
    expect(base).toMatch(/html\.theme-switching\s+\*/)
  })

  it('light body background is defined once, in shell.css', () => {
    // 页面 CSS 全局加载、不卸载，各写一份会互相覆盖、随访问顺序变化
    const owners = files
      .filter((f) => /:root\[data-theme='light'\]\s+body\s*\{/.test(f.text))
      .map((f) => f.path)
    expect(owners).toEqual(['styles/shell.css'])
  })
})

describe('font stack', () => {
  it('declares fonts through --font-sans instead of uninstalled Outfit / SF Pro Display', () => {
    const offenders = files
      .filter((f) => /'Outfit'|'SF Pro Display'/.test(f.text))
      .map((f) => f.path)
    expect(offenders).toEqual([])
    const tokens = files.find((f) => f.path === 'design/tokens.css')!.text
    expect(tokens).toMatch(/--font-sans:\s*system-ui/)
  })
})
